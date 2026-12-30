#include <jni.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <libavformat/avformat.h>
#include <libavcodec/bsf.h>
#include <libavutil/time.h>
#include <libavutil/cpu.h>
#include <libavcodec/avcodec.h>
#include <libswscale/swscale.h>
#include <android/native_window_jni.h>
#include <android/log.h>
typedef struct { AVFormatContext *fmt; AVBSFContext *bsf; AVPacket *pkt; int video; int64_t deadline, pts; } Input;
static int interrupt(void *p){Input *x=p;return av_gettime_relative()>x->deadline;}
static void destroy(Input *x){if(!x)return;av_packet_free(&x->pkt);av_bsf_free(&x->bsf);avformat_close_input(&x->fmt);free(x);}
#define FN(n) Java_test_halab_dashboard_LivePlayer_##n
JNIEXPORT jlong JNICALL FN(openRtsp)(JNIEnv *e,jclass c,jstring js){
    Input *x=calloc(1,sizeof *x); if(!x)return 0;
    x->deadline=av_gettime_relative()+8000000;x->fmt=avformat_alloc_context();
    if(!x->fmt){destroy(x);return 0;}
    x->fmt->interrupt_callback=(AVIOInterruptCB){interrupt,x};
    AVDictionary *opts=NULL;av_dict_set(&opts,"rtsp_transport","tcp",0);av_dict_set(&opts,"timeout","3000000",0);
    const char *u=(*e)->GetStringUTFChars(e,js,NULL);
    if(!u){av_dict_free(&opts);destroy(x);return 0;}
    int rc=avformat_open_input(&x->fmt,u,NULL,&opts);(*e)->ReleaseStringUTFChars(e,js,u);av_dict_free(&opts);
    if(rc<0){destroy(x);return 0;}
    x->video=av_find_best_stream(x->fmt,AVMEDIA_TYPE_VIDEO,-1,-1,NULL,0);
    if(x->video<0 || x->fmt->streams[x->video]->codecpar->codec_id!=AV_CODEC_ID_H264){destroy(x);return 0;}
    const AVBitStreamFilter *filter=av_bsf_get_by_name("h264_mp4toannexb");
    if(!filter || av_bsf_alloc(filter,&x->bsf)<0){destroy(x);return 0;}
    AVStream *s=x->fmt->streams[x->video];
    if(avcodec_parameters_copy(x->bsf->par_in,s->codecpar)<0){destroy(x);return 0;}
    x->bsf->time_base_in=s->time_base;
    if(av_bsf_init(x->bsf)<0){destroy(x);return 0;}
    x->pkt=av_packet_alloc();if(!x->pkt){destroy(x);return 0;}return (jlong)(intptr_t)x;
}
static jbyteArray bytes(JNIEnv *e,const uint8_t *p,int n){if(n<=0||n>4194304)return NULL;jbyteArray a=(*e)->NewByteArray(e,n);if(a)(*e)->SetByteArrayRegion(e,a,0,n,(const jbyte*)p);return a;}
JNIEXPORT jbyteArray JNICALL FN(configRtsp)(JNIEnv *e,jclass c,jlong p){Input *x=(Input*)(intptr_t)p;return bytes(e,x->bsf->par_out->extradata,x->bsf->par_out->extradata_size);}
JNIEXPORT jlong JNICALL FN(ptsRtsp)(JNIEnv *e,jclass c,jlong p){return ((Input*)(intptr_t)p)->pts;}
/* Keep baseline jbyteArray path and direct-buffer candidate comparable.
   The packet is owned by Input until consumed; no pointer escapes JNI. */
static int next_packet(Input *x){
    x->deadline=av_gettime_relative()+3000000;
    while(1){
        int rc=av_bsf_receive_packet(x->bsf,x->pkt);
        if(rc==0){
            if(x->pkt->pts!=AV_NOPTS_VALUE)x->pts=av_rescale_q(x->pkt->pts,x->bsf->time_base_out,AV_TIME_BASE_Q);
            else x->pts+=66667;
            return 0;
        }
        if(rc!=AVERROR(EAGAIN))return rc;
        rc=av_read_frame(x->fmt,x->pkt);if(rc<0)return rc;
        if(x->pkt->stream_index!=x->video){av_packet_unref(x->pkt);continue;}
        rc=av_bsf_send_packet(x->bsf,x->pkt);av_packet_unref(x->pkt);if(rc<0)return rc;
    }
}
JNIEXPORT jbyteArray JNICALL FN(readRtsp)(JNIEnv *e,jclass c,jlong p){
    Input *x=(Input*)(intptr_t)p;if(next_packet(x)<0)return NULL;
    jbyteArray a=bytes(e,x->pkt->data,x->pkt->size);av_packet_unref(x->pkt);return a;
}
JNIEXPORT jint JNICALL FN(readRtspInto)(JNIEnv *e,jclass c,jlong p,jobject buffer){
    Input *x=(Input*)(intptr_t)p;
    uint8_t *dst=(*e)->GetDirectBufferAddress(e,buffer);
    jlong cap=(*e)->GetDirectBufferCapacity(e,buffer);
    if(!dst||cap<=0)return -3;
    if(next_packet(x)<0)return -1;
    int size=x->pkt->size;
    if(size<=0||size>cap){__android_log_print(ANDROID_LOG_ERROR,"MATLIVE","PACKET_CAPACITY size=%d capacity=%lld",size,(long long)cap);av_packet_unref(x->pkt);return -2;}
    memcpy(dst,x->pkt->data,size);
    av_packet_unref(x->pkt);return size;
}
JNIEXPORT jint JNICALL FN(widthRtsp)(JNIEnv *e,jclass c,jlong p){Input *x=(Input*)(intptr_t)p;return x->fmt->streams[x->video]->codecpar->width;}
JNIEXPORT jint JNICALL FN(heightRtsp)(JNIEnv *e,jclass c,jlong p){Input *x=(Input*)(intptr_t)p;return x->fmt->streams[x->video]->codecpar->height;}
JNIEXPORT void JNICALL FN(closeRtsp)(JNIEnv *e,jclass c,jlong p){Input *x=(Input*)(intptr_t)p;x->deadline=av_gettime_relative()+1000000;destroy(x);}



/* Independent software H.264 decoder. One worker owns Input, codec and window.
 * Reopening RTSP on a mode transition ensures fresh parameter sets/keyframes. */
typedef struct {
    Input *input; AVCodecContext *decoder; AVFrame *frame;
    struct SwsContext *scale; ANativeWindow *window; int w,h,pending;
} Cpu;
static void cpu_destroy(Cpu *x){
    if(!x)return;
    sws_freeContext(x->scale);av_frame_free(&x->frame);
    avcodec_free_context(&x->decoder);
    /* Release the decoder and RTSP producer before handing its own BufferQueue
       back to Java. The next phase never reuses this native window. */
    if(x->input){x->input->deadline=av_gettime_relative()+1000000;destroy(x->input);x->input=NULL;}
    if(x->window){ANativeWindow_release(x->window);x->window=NULL;}
    free(x);
}
JNIEXPORT jlong JNICALL FN(openCpu)(JNIEnv *e,jclass c,jstring url,jobject surface){
    Cpu *x=calloc(1,sizeof *x);if(!x)return 0;
    x->input=(Input*)(intptr_t)FN(openRtsp)(e,c,url);
    if(!x->input)goto fail;
    const AVCodec *dec=avcodec_find_decoder(AV_CODEC_ID_H264);
    if(!dec)goto fail;
    x->decoder=avcodec_alloc_context3(dec);x->frame=av_frame_alloc();
    x->window=ANativeWindow_fromSurface(e,surface);
    if(!x->decoder||!x->frame||!x->window)goto fail;
    if(avcodec_parameters_to_context(x->decoder,x->input->bsf->par_out)<0)goto fail;
    x->decoder->thread_count=2;x->decoder->thread_type=FF_THREAD_SLICE;
    if(avcodec_open2(x->decoder,dec,NULL)<0)goto fail;
#if defined(__arm__)
    __android_log_print(ANDROID_LOG_INFO,"MATLIVE","CPU_RUNTIME armv7 neon=%d",(av_get_cpu_flags() & AV_CPU_FLAG_NEON)!=0);
#else
    __android_log_print(ANDROID_LOG_INFO,"MATLIVE","CPU_RUNTIME x86 proxy; ARM NEON NOT_TESTED");
#endif
    return (jlong)(intptr_t)x;
fail:__android_log_print(ANDROID_LOG_ERROR,"MATLIVE","native CPU open failed");cpu_destroy(x);return 0;
}
static int cpu_render(Cpu *x){
    AVFrame *f=x->frame;
    if(f->width<1||f->height<1||f->width>1920||f->height>1080)return -5;
    if(x->w!=f->width||x->h!=f->height){
        if(ANativeWindow_setBuffersGeometry(x->window,f->width,f->height,WINDOW_FORMAT_RGBA_8888)<0)return -6;
        x->w=f->width;x->h=f->height;
    }
    x->scale=sws_getCachedContext(x->scale,f->width,f->height,f->format,
        f->width,f->height,AV_PIX_FMT_RGBA,SWS_FAST_BILINEAR,NULL,NULL,NULL);
    if(!x->scale)return -7;
    ANativeWindow_Buffer b;
    if(ANativeWindow_lock(x->window,&b,NULL)<0)return -8;
    int result=-9;
    if(b.bits&&b.width>=f->width&&b.height>=f->height&&b.stride>=f->width&&b.format==WINDOW_FORMAT_RGBA_8888){
        uint8_t *dst[4]={(uint8_t*)b.bits,NULL,NULL,NULL};int stride[4]={b.stride*4,0,0,0};
        result=sws_scale(x->scale,(const uint8_t * const*)f->data,f->linesize,0,f->height,dst,stride)==f->height?1:-9;
    }
    if(ANativeWindow_unlockAndPost(x->window)<0)return -10;
    return result;
}
/* At most one packet read and one frame posted per call. Keep an EAGAIN
 * packet until accepted; do not silently discard it or leak references. */
JNIEXPORT jint JNICALL FN(stepCpu)(JNIEnv *e,jclass c,jlong p){
    Cpu *x=(Cpu*)(intptr_t)p;if(!x)return -1;
    int rc=avcodec_receive_frame(x->decoder,x->frame);
    if(rc==0){int result=cpu_render(x);av_frame_unref(x->frame);if(result<0)__android_log_print(ANDROID_LOG_ERROR,"MATLIVE","native CPU render error %d",result);return result;}
    if(rc!=AVERROR(EAGAIN))return -2;
    if(!x->pending){
        if(next_packet(x->input)<0)return -3;
        x->pending=1;
    }
    rc=avcodec_send_packet(x->decoder,x->input->pkt);
    if(rc==AVERROR(EAGAIN))return 0;
    av_packet_unref(x->input->pkt);x->pending=0;
    return rc<0?-4:0;
}
JNIEXPORT void JNICALL FN(closeCpu)(JNIEnv *e,jclass c,jlong p){cpu_destroy((Cpu*)(intptr_t)p);}
