#include <jni.h>
#include <stdlib.h>
#include <libavformat/avformat.h>
#include <libavcodec/bsf.h>
#include <libavutil/time.h>
#include <stdint.h>
typedef struct {AVFormatContext *fmt; AVBSFContext *bsf; AVPacket *pkt; int video; int64_t deadline;} Lab;
static int interrupt(void *p){Lab *x=p;return x->deadline && av_gettime_relative()>x->deadline;}
static void cleanup(Lab*x){if(!x)return;av_packet_free(&x->pkt);av_bsf_free(&x->bsf);avformat_close_input(&x->fmt);free(x);}
#define JNI_FN(n) Java_test_halab_physical_Engine_##n
JNIEXPORT jlong JNICALL JNI_FN(open)(JNIEnv*e,jclass c,jstring url){
 Lab*x=calloc(1,sizeof(*x));if(!x)return 0; x->fmt=avformat_alloc_context();if(!x->fmt){cleanup(x);return 0;}
 x->fmt->interrupt_callback.callback=interrupt;x->fmt->interrupt_callback.opaque=x;
 x->deadline=av_gettime_relative()+5000000;AVDictionary *options=NULL;av_dict_set(&options,"rtsp_transport","tcp",0);av_dict_set(&options,"timeout","4500000",0);
 const char*u=(*e)->GetStringUTFChars(e,url,NULL);int r=avformat_open_input(&x->fmt,u,NULL,&options);(*e)->ReleaseStringUTFChars(e,url,u);av_dict_free(&options);
 if(r<0)goto fail; if(avformat_find_stream_info(x->fmt,NULL)<0)goto fail;
 x->video=av_find_best_stream(x->fmt,AVMEDIA_TYPE_VIDEO,-1,-1,NULL,0);if(x->video<0)goto fail;
 AVCodecParameters *par=x->fmt->streams[x->video]->codecpar;if(par->codec_id!=AV_CODEC_ID_H264||!par->width||!par->height)goto fail;
 if(av_bsf_alloc(av_bsf_get_by_name("h264_mp4toannexb"),&x->bsf)<0)goto fail;
 if(avcodec_parameters_copy(x->bsf->par_in,par)<0)goto fail;x->bsf->time_base_in=x->fmt->streams[x->video]->time_base;if(av_bsf_init(x->bsf)<0)goto fail;
 x->pkt=av_packet_alloc();if(!x->pkt)goto fail;return (jlong)(intptr_t)x;
 fail:cleanup(x);return 0;
}
JNIEXPORT jintArray JNICALL JNI_FN(dimensions)(JNIEnv*e,jclass c,jlong p){Lab*x=(Lab*)(intptr_t)p;jint wh[2]={x->bsf->par_out->width,x->bsf->par_out->height};jintArray a=(*e)->NewIntArray(e,2);(*e)->SetIntArrayRegion(e,a,0,2,wh);return a;}
static jbyteArray bytes(JNIEnv*e,const uint8_t*d,int size){if(size<=0||size>16000000)return NULL;jbyteArray a=(*e)->NewByteArray(e,size);if(a)(*e)->SetByteArrayRegion(e,a,0,size,(const jbyte*)d);return a;}
JNIEXPORT jbyteArray JNICALL JNI_FN(extra)(JNIEnv*e,jclass c,jlong p){Lab*x=(Lab*)(intptr_t)p;return bytes(e,x->bsf->par_out->extradata,x->bsf->par_out->extradata_size);}
JNIEXPORT jbyteArray JNICALL JNI_FN(next)(JNIEnv*e,jclass c,jlong p){
 Lab*x=(Lab*)(intptr_t)p;x->deadline=av_gettime_relative()+4500000;
 while(!interrupt(x)){
  int r=av_bsf_receive_packet(x->bsf,x->pkt);if(r==0){jbyteArray a=bytes(e,x->pkt->data,x->pkt->size);av_packet_unref(x->pkt);return a;}if(r!=AVERROR(EAGAIN))return NULL;
  if(av_read_frame(x->fmt,x->pkt)<0)return NULL;if(x->pkt->stream_index!=x->video){av_packet_unref(x->pkt);continue;}r=av_bsf_send_packet(x->bsf,x->pkt);av_packet_unref(x->pkt);if(r<0)return NULL;
 }return NULL;
}
JNIEXPORT void JNICALL JNI_FN(free)(JNIEnv*e,jclass c,jlong p){cleanup((Lab*)(intptr_t)p);}
