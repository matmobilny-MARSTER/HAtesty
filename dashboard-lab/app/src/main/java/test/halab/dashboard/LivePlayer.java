package test.halab.dashboard;

import android.content.Context;
import android.graphics.SurfaceTexture;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.Surface;
import android.view.TextureView;
import java.nio.ByteBuffer;

/** Synthetic lab player. Decoder and RTSP resources are owned only by its worker. */
final class LivePlayer implements TextureView.SurfaceTextureListener {
    interface Finished { void done(LivePlayer p); }
    final TextureView view;
    private final Handler ui=new Handler();
    private final String url,token;
    private final Finished finished;
    private final long opened=SystemClock.elapsedRealtime();
    private volatile boolean stop,started;
    private volatile long closing;
    private long first,last; private int frames;
    private volatile String codecName="unknown";
    private volatile boolean direct;
    private static native long openRtsp(String url);
    private static native int readRtspInto(long ctx,ByteBuffer buffer);
    private static native byte[] configRtsp(long ctx);
    private static native long ptsRtsp(long ctx);
    private static native int widthRtsp(long ctx);
    private static native int heightRtsp(long ctx);
    private static native void closeRtsp(long ctx);

    LivePlayer(Context context,String url,String token,Finished finished){
        this.url=url;this.token=token;this.finished=finished;
        view=new TextureView(context);view.setSurfaceTextureListener(this);
        ui.postDelayed(()->{if(!started&&!stop)requestStop();},8000);
    }
    void requestStop(){
        if(closing==0)closing=SystemClock.elapsedRealtime();
        stop=true;
        if(!started){started=true;complete("surface_unavailable",false);}
    }
    @Override public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int h){
        if(started||stop)return;started=true;
        final Surface surface=new Surface(t);
        new Thread(()->decode(surface),"mat-live-decode").start();
    }
    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h){}
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture t){requestStop();return true;}
    @Override public void onSurfaceTextureUpdated(SurfaceTexture t){
        if(stop)return;
        long now=SystemClock.elapsedRealtime();frames++;
        last=now;
        if(first==0){first=now;Log.i("MATLIVE","FIRST "+token+" startup_ms="+(first-opened)+" codec="+codecName);}
    }
    private void decode(Surface surface){
        long ctx=0;MediaCodec codec=null;String reason="closed";boolean clean=true,codecStarted=false;
        try{
            System.loadLibrary("halabdemux");
            if(stop)return;
            ctx=openRtsp(url);if(ctx==0)throw new IllegalStateException("RTSP open failed");
            if(stop)return;
            int w=widthRtsp(ctx),h=heightRtsp(ctx);if(w<=0||h<=0){w=640;h=360;}
            MediaFormat f=MediaFormat.createVideoFormat("video/avc",w,h);
            byte[] csd=configRtsp(ctx);if(csd!=null&&csd.length>0)f.setByteBuffer("csd-0",ByteBuffer.wrap(csd));
            codec=MediaCodec.createDecoderByType("video/avc");codecName=codec.getName();
            codec.configure(f,surface,null,0);codec.start();codecStarted=true;
            ByteBuffer[] inputs=codec.getInputBuffers();MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
            while(!stop){
                int index=codec.dequeueInputBuffer(10000);
                if(index>=0){
                    ByteBuffer buf=inputs[index];buf.clear();
                    if(!buf.isDirect())throw new IllegalStateException("direct buffer unavailable");
                    int len=readRtspInto(ctx,buf);
                    if(len<=0){if(stop)break;throw new IllegalStateException("packet read "+len);}
                    direct=true;
                    codec.queueInputBuffer(index,0,len,Math.max(0,ptsRtsp(ctx)),0);
                }
                int out=codec.dequeueOutputBuffer(info,10000);
                if(out>=0)codec.releaseOutputBuffer(out,info.size>0);
            }
        }catch(Throwable e){reason=stop?"closed":"decode_error";Log.e("MATLIVE","ERROR "+token,e);}
        finally{
            if(codec!=null){
                try{if(codecStarted)codec.stop();}catch(Throwable e){clean=false;Log.e("MATLIVE","stop",e);}
                try{codec.release();}catch(Throwable e){clean=false;Log.e("MATLIVE","release",e);}
            }
            if(ctx!=0)try{closeRtsp(ctx);}catch(Throwable e){clean=false;Log.e("MATLIVE","RTSP close",e);}
            surface.release();complete(reason,clean);
        }
    }
    private void complete(final String reason,final boolean clean){
        ui.post(()->{
            long now=SystemClock.elapsedRealtime();
            double fps=first>0&&last>first?(frames-1)*1000.0/(last-first):0;
            Log.i("MATLIVE","END "+token+" reason="+reason+" fps="+fps+" frames="+frames+
                " release_ms="+(closing==0?-1:now-closing)+" clean="+clean+" direct="+direct+" codec="+codecName);
            finished.done(this);
        });
    }
}
