package test.halab.physical;
import android.content.Context;import android.media.*;import android.view.*;import java.nio.ByteBuffer;
class Engine{
 interface Callback{void error(String e);void info(String k,String v);}
 static {System.loadLibrary("avutil");System.loadLibrary("avcodec");System.loadLibrary("avformat");System.loadLibrary("matdemux");}
 static native long open(String url);
 static native int[] dimensions(long p);
 static native byte[] extra(long p);
 static native byte[] next(long p);
 static native void free(long p);
 volatile boolean running;Thread worker;Surface surface;
 Engine(Context c){}
 void start(final String url,TextureView t,final Callback cb){
  surface=new Surface(t.getSurfaceTexture());running=true;
  worker=new Thread(()->{
   long demux=0;MediaCodec codec=null;
   try{
    demux=open(url);if(demux==0)throw new IllegalStateException("rtsp_open");
    int[] wh=dimensions(demux);MediaFormat fmt=MediaFormat.createVideoFormat("video/avc",wh[0],wh[1]);
    byte[] csd=extra(demux);if(csd!=null&&csd.length>0)fmt.setByteBuffer("csd-0",ByteBuffer.wrap(csd));
    // Explicit vendor decoder selection: no silent Google/software fallback.
    String chosen=null;
    for(int i=0;i<MediaCodecList.getCodecCount();i++){MediaCodecInfo x=MediaCodecList.getCodecInfoAt(i);if(x.isEncoder())continue;String n=x.getName();boolean vendor=n.toLowerCase(java.util.Locale.US).contains("rockchip")||n.toLowerCase(java.util.Locale.US).contains("rkvpu");for(String typ:x.getSupportedTypes())if(vendor&&typ.equalsIgnoreCase("video/avc")){chosen=n;break;}if(chosen!=null)break;}
    if(chosen==null)throw new IllegalStateException("no_Rockchip_decoder");
    codec=MediaCodec.createByCodecName(chosen);cb.info("selected_decoder",codec.getName());codec.configure(fmt,surface,null,0);codec.start();
    ByteBuffer[] inputs=codec.getInputBuffers();MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();long pts=0;byte[] pending=null;
    while(running){
     if(pending==null)pending=next(demux);if(pending==null)throw new IllegalStateException("rtsp_read");
     int in=codec.dequeueInputBuffer(10000);if(in>=0){ByteBuffer b=inputs[in];b.clear();if(pending.length>b.remaining())throw new IllegalStateException("access_unit_too_large");b.put(pending);codec.queueInputBuffer(in,0,pending.length,pts++,0);pending=null;}
     for(int k=0;k<8;k++){int out=codec.dequeueOutputBuffer(info,0);if(out>=0)codec.releaseOutputBuffer(out,true);else if(out==MediaCodec.INFO_TRY_AGAIN_LATER)break;}
    }
   }catch(Throwable e){if(running)cb.error(e.toString());}
   finally{if(codec!=null){try{codec.stop();}catch(Exception ignored){}try{codec.release();}catch(Exception ignored){}}if(demux!=0)free(demux);}
  },"mat-ffmpeg-decoder");worker.start();
 }
 boolean stop(){running=false;if(worker!=null){try{worker.join(6500);}catch(InterruptedException e){Thread.currentThread().interrupt();}if(worker.isAlive())return false;worker=null;}if(surface!=null){surface.release();surface=null;}return true;}
}
