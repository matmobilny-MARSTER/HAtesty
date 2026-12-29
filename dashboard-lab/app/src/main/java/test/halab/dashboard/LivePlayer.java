package test.halab.dashboard;

import android.content.Context;
import android.graphics.SurfaceTexture;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.Surface;
import android.view.TextureView;
import java.nio.ByteBuffer;
import java.util.Locale;

/** Lab-only player. One worker owns all native/codec resources; never two consumers. */
final class LivePlayer implements TextureView.SurfaceTextureListener {
    interface Finished { void done(LivePlayer p); }
    final TextureView view;
    private final Handler ui=new Handler();
    private final String url,cpuUrl,token,test;
    private final Finished finished;
    private final long opened=SystemClock.elapsedRealtime();
    private volatile boolean stop,started;
    private volatile long closing,phaseStart,phaseLast,phaseFirst;
    private volatile int phaseFrames;
    private volatile boolean armed;
    private long first,last; private int frames;
    private volatile String codecName="unknown",mode="none";
    private volatile boolean direct;
    private boolean clean=true;
    private static native long openRtsp(String url);
    private static native int readRtspInto(long ctx,ByteBuffer buffer);
    private static native byte[] configRtsp(long ctx);
    private static native long ptsRtsp(long ctx);
    private static native int widthRtsp(long ctx);
    private static native int heightRtsp(long ctx);
    private static native void closeRtsp(long ctx);
    private static native long openCpu(String url,Surface surface);
    private static native int stepCpu(long ctx);
    private static native void closeCpu(long ctx);

    LivePlayer(Context context,String url,String cpuUrl,String token,String test,Finished finished){
        this.url=url;this.cpuUrl=cpuUrl;this.token=token;this.test=test==null?"normal":test;this.finished=finished;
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
        if(stop||!armed)return;
        long now=SystemClock.elapsedRealtime();frames++;last=now;
        if(first==0){first=now;Log.i("MATLIVE","FIRST "+token+" startup_ms="+(first-opened)+" codec="+codecName);}
        phaseLast=now;
        if(++phaseFrames==1){phaseFirst=now;Log.i("MATLIVE","PRESENT "+token+" mode="+mode+" codec="+codecName+" phase_ms="+(now-phaseStart));}
    }
    // KitKat cannot certify hardware acceleration through public API; prefer known
    // Rockchip OMX names. A vendor name is evidence to inspect, not proof of VPU.
    private String rockchipCodec(){
        for(int i=0;i<MediaCodecList.getCodecCount();i++){
            MediaCodecInfo info=MediaCodecList.getCodecInfoAt(i);
            String n=info.getName().toLowerCase(Locale.US);
            if(info.isEncoder()||!(n.startsWith("omx.rk.")||n.startsWith("omx.rockchip.")))continue;
            for(String type:info.getSupportedTypes())if("video/avc".equalsIgnoreCase(type))return info.getName();
        }
        return null;
    }
    private boolean proxyMediaCodec(){return "mediacodec".equals(test)||"fault_hw".equals(test)||"recover".equals(test)||"fault_cpu".equals(test);}
    private void begin(String m,String codec){
        armed=false;mode=m;codecName=codec;phaseFrames=0;phaseFirst=0;phaseStart=SystemClock.elapsedRealtime();phaseLast=phaseStart;
        Log.i("MATLIVE","MODE "+token+" mode="+m+" codec="+codec);
    }
    private void phaseEnd(String m){
        double fps=phaseFirst>0&&phaseLast>phaseFirst?(phaseFrames-1)*1000.0/(phaseLast-phaseFirst):0;
        Log.i("MATLIVE","PHASE_END "+token+" mode="+m+" frames="+phaseFrames+" fps="+fps);
    }
    private void watchdog(){
        if(SystemClock.elapsedRealtime()-phaseLast>8000)throw new IllegalStateException("presentation_timeout");
    }
    private void media(Surface surface,boolean firstAttempt) throws Exception {
        long ctx=0;MediaCodec codec=null;boolean codecStarted=false;
        try{
            String name=rockchipCodec();
            if(name==null&&!proxyMediaCodec())throw new IllegalStateException("no_rockchip_candidate");
            if(stop)return;
            ctx=openRtsp(url);if(ctx==0)throw new IllegalStateException("rtsp_open");
            if(stop)return;
            int w=widthRtsp(ctx),h=heightRtsp(ctx);if(w<=0||h<=0){w=640;h=360;}
            MediaFormat f=MediaFormat.createVideoFormat("video/avc",w,h);
            byte[] csd=configRtsp(ctx);if(csd!=null&&csd.length>0)f.setByteBuffer("csd-0",ByteBuffer.wrap(csd));
            codec=name!=null?MediaCodec.createByCodecName(name):MediaCodec.createDecoderByType("video/avc");
            begin("MEDIACODEC",codec.getName());
            codec.configure(f,surface,null,0);codec.start();codecStarted=true;
            ByteBuffer[] inputs=codec.getInputBuffers();MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
            while(!stop){
                if(firstAttempt&&phaseFrames>=3&&("fault_hw".equals(test)||"recover".equals(test)||"fault_cpu".equals(test)))throw new IllegalStateException("injected_mediacodec_fault");
                watchdog();
                int index=codec.dequeueInputBuffer(10000);
                if(index>=0){
                    ByteBuffer buf=inputs[index];buf.clear();
                    if(!buf.isDirect())throw new IllegalStateException("direct_buffer");
                    int len=readRtspInto(ctx,buf);
                    if(len<=0){if(stop)break;throw new IllegalStateException("packet_read_"+len);}
                    direct=true;
                    codec.queueInputBuffer(index,0,len,Math.max(0,ptsRtsp(ctx)),0);
                }
                int out=codec.dequeueOutputBuffer(info,10000);
                if(out>=0){boolean render=info.size>0;if(render)armed=true;codec.releaseOutputBuffer(out,render);}
            }
        }finally{
            armed=false;
            if(codec!=null){
                phaseEnd("MEDIACODEC");
                try{if(codecStarted)codec.stop();}catch(Exception e){clean=false;Log.e("MATLIVE","stop",e);}
                try{codec.release();}catch(Exception e){clean=false;Log.e("MATLIVE","release",e);}
            }
            if(ctx!=0)try{closeRtsp(ctx);}catch(Exception e){clean=false;Log.e("MATLIVE","RTSP close",e);}
            Log.i("MATLIVE","RELEASE "+token+" mode=MEDIACODEC clean="+clean);
        }
    }
    // Returns true only for the single, bounded upgrade attempt. No mode cycling.
    private boolean cpu(Surface surface,boolean mayRetry) {
        long ctx=0;
        try{
            begin("CPU","FFmpeg.h264.cpu");
            ctx=openCpu(cpuUrl,surface);if(ctx==0)throw new IllegalStateException("cpu_open");
            armed=true;boolean posted=false;
            while(!stop){
                watchdog();
                int rc=stepCpu(ctx);if(rc<0){if(stop)break;throw new IllegalStateException("cpu_step_"+rc);}
                if(rc>0&&!posted){posted=true;Log.i("MATLIVE","CPU_POSTED "+token);}
                if(phaseFrames>=3&&"fault_cpu".equals(test))throw new IllegalStateException("injected_cpu_fault");
                if(mayRetry&&phaseFrames>=3&&SystemClock.elapsedRealtime()-phaseStart>=("recover".equals(test)?3500:30000))return true;
            }
            return false;
        }finally{
            armed=false;
            phaseEnd("CPU");
            if(ctx!=0)try{closeCpu(ctx);}catch(Exception e){clean=false;Log.e("MATLIVE","CPU close",e);}
            Log.i("MATLIVE","RELEASE "+token+" mode=CPU clean="+clean);
        }
    }
    private void transition(String from,String to,Throwable why){
        Log.i("MATLIVE","SWITCH "+token+" from="+from+" to="+to+" reason="+(why==null?"retry":why.getMessage()));
    }
    private void decode(Surface surface){
        String reason="closed";
        try{
            System.loadLibrary("halabdemux");
            if(!stop){
                boolean fallback="cpu".equals(test);
                if(!fallback){
                    try{media(surface,true);}catch(Exception e){
                        if(!stop){transition("MEDIACODEC","CPU",e);fallback=true;}
                    }
                }
                if(fallback&&!stop){
                    if(!clean)throw new IllegalStateException("unsafe_previous_release");
                    boolean retry=cpu(surface,"recover".equals(test)||("normal".equals(test)&&rockchipCodec()!=null));
                    if(retry&&!stop){
                        if(!clean)throw new IllegalStateException("unsafe_previous_release");
                        transition("CPU","MEDIACODEC",null);
                        try{media(surface,false);}catch(Exception e){
                            if(!stop){
                                transition("MEDIACODEC","CPU",e);
                                if(!clean)throw new IllegalStateException("unsafe_previous_release");
                                cpu(surface,false);
                            }
                        }
                    }
                }
            }
        }catch(Throwable e){reason=stop?"closed":"decode_error";Log.e("MATLIVE","ERROR "+token,e);}
        finally{armed=false;surface.release();complete(reason,clean);}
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
