package test.halab.dashboard;

import android.content.Context;
import android.content.ComponentName;
import android.content.Intent;
import android.content.ServiceConnection;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Message;
import android.os.Messenger;
import android.os.RemoteException;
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
import android.view.SurfaceView;
import android.view.SurfaceHolder;
import android.widget.FrameLayout;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.nio.ByteBuffer;
import java.util.Locale;

/** Lab-only player. One worker owns all native/codec resources; never two consumers. */
final class LivePlayer  {
    interface Finished { void done(LivePlayer p); }
    final FrameLayout view;
    private volatile Phase active;
    private final Handler ui=new Handler();
    private final String url,cpuUrl,token,test;
    private final int fixtureWidth,fixtureHeight;
    private final boolean hardwareSurface,isolated;
    private volatile boolean remoteDied;
    private final Finished finished;
    private final long opened=SystemClock.elapsedRealtime();
    private volatile boolean stop,started;
    private volatile long closing,phaseStart,phaseLast,phaseFirst,cleanupStart;
    private volatile int phaseFrames;
    private volatile boolean armed;
    private long first,last; private int frames;
    private volatile String codecName="unknown",mode="none";
    private volatile boolean direct;
    private volatile boolean clean=true;
    static native long openRtsp(String url);
    static native int readRtspInto(long ctx,ByteBuffer buffer);
    static native byte[] configRtsp(long ctx);
    static native long ptsRtsp(long ctx);
    static native int widthRtsp(long ctx);
    static native int heightRtsp(long ctx);
    static native void closeRtsp(long ctx);
    static native long openCpu(String url,Surface surface);
    static native int stepCpu(long ctx);
    static native void closeCpu(long ctx);

    LivePlayer(Context context,String url,String cpuUrl,String token,String test,int fixtureWidth,int fixtureHeight,boolean hardwareSurface,boolean isolated,Finished finished){
        this.url=url;this.cpuUrl=cpuUrl;this.token=token;this.test=test==null?"normal":test;this.finished=finished;
        this.fixtureWidth=fixtureWidth;this.fixtureHeight=fixtureHeight;this.hardwareSurface=hardwareSurface||isolated;this.isolated=isolated;
        view=new FrameLayout(context);
    }
    void start(){
        if(started||stop)return;
        started=true;new Thread(this::decode,"mat-live-decode").start();
    }
    void requestStop(){
        if(closing==0)closing=SystemClock.elapsedRealtime();
        stop=true;
        Log.i("MATLIVE","STOP "+token);
        if(!started){started=true;complete("surface_unavailable",false);}
    }
    /** Each producer gets its own fresh BufferQueue. The UI owns view/texture
     * attachment, the worker owns decoder/RTSP; retire only after both close. */
    private final class Phase implements TextureView.SurfaceTextureListener, SurfaceHolder.Callback {
        final CountDownLatch ready=new CountDownLatch(1);
        TextureView texture; SurfaceView surfaceView; Surface surface; SurfaceTexture detached;
        boolean retiring;
        @Override public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int h){
            if(retiring||stop||active!=this){ready.countDown();return;}
            surface=new Surface(t);ready.countDown();
        }
        @Override public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h){}
        @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture t){
            if(retiring)return true;
            detached=t;requestStop();ready.countDown();return false;
        }
        @Override public void surfaceCreated(SurfaceHolder holder){
            if(!retiring&&!stop&&active==this)surface=holder.getSurface();
            ready.countDown();
        }
        @Override public void surfaceChanged(SurfaceHolder holder,int format,int w,int h){}
        @Override public void surfaceDestroyed(SurfaceHolder holder){
            if(!retiring&&active==this){requestStop();ready.countDown();}
        }
        @Override public void onSurfaceTextureUpdated(SurfaceTexture t){recordFrame();}
        void recordFrame(){
            if(active!=this||stop||!armed||retiring)return;
            long now=SystemClock.elapsedRealtime();frames++;last=now;
            if(first==0){first=now;Log.i("MATLIVE","FIRST "+token+" startup_ms="+(first-opened)+" codec="+codecName);}
            phaseLast=now;
            if(++phaseFrames==1){phaseFirst=now;Log.i("MATLIVE","PRESENT "+token+" mode="+mode+" codec="+codecName+" phase_ms="+(now-phaseStart));}
        }
    }
    private Surface acquire(Phase p) throws Exception {
        active=p;
        ui.post(()->{
            if(stop||active!=p){p.ready.countDown();return;}
            if(hardwareSurface&&"MEDIACODEC".equals(mode)){
                p.surfaceView=new SurfaceView(view.getContext());
                p.surfaceView.getHolder().addCallback(p);
                view.addView(p.surfaceView,new FrameLayout.LayoutParams(-1,-1));
                Log.i("MATLIVE","PRESENT_SOURCE "+token+" output_submission_proxy");
            }else{
                p.texture=new TextureView(view.getContext());
                p.texture.setSurfaceTextureListener(p);
                view.addView(p.texture,new FrameLayout.LayoutParams(-1,-1));
                Log.i("MATLIVE","PRESENT_SOURCE "+token+" texture_update_proxy");
            }
        });
        long until=SystemClock.elapsedRealtime()+5000;
        while(!stop&&SystemClock.elapsedRealtime()<until){
            if(p.ready.await(100,TimeUnit.MILLISECONDS)){
                if(p.surface!=null&&!stop){Log.i("MATLIVE","SURFACE_READY "+token+" mode="+mode);return p.surface;}
                break;
            }
        }
        if(stop)return null;
        throw new IllegalStateException("surface_acquire_timeout");
    }
    private void retire(Phase p){
        armed=false;
        if(active!=p)return;
        final CountDownLatch done=new CountDownLatch(1);
        ui.post(()->{
            try{
                p.retiring=true;
                if(p.surface!=null){if(p.surfaceView==null)p.surface.release();p.surface=null;}
                if(p.surfaceView!=null){p.surfaceView.getHolder().removeCallback(p);view.removeView(p.surfaceView);p.surfaceView=null;}
                if(p.texture!=null){view.removeView(p.texture);p.texture=null;}
                if(p.detached!=null){p.detached.release();p.detached=null;}
                if(active==p)active=null;
                Log.i("MATLIVE","SURFACE_RETIRED "+token+" mode="+mode);
            }catch(RuntimeException e){clean=false;Log.e("MATLIVE","surface_retire",e);}
            finally{done.countDown();}
        });
        try{if(!done.await(5,TimeUnit.SECONDS)){clean=false;Log.e("MATLIVE","surface_retire_timeout");}}
        catch(InterruptedException e){Thread.currentThread().interrupt();clean=false;}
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
    private void isolatedMedia(boolean firstAttempt) throws Exception {
        final Phase phase=new Phase();
        final Context context=view.getContext().getApplicationContext();
        final CountDownLatch completed=new CountDownLatch(1);
        final CountDownLatch unbound=new CountDownLatch(1);
        final Messenger[] remote={null};
        final boolean[] bound={false},result={false},released={false},died={false};
        final String[] error={"isolated_timeout"};
        String name=rockchipCodec();
        if(name==null){
            if(!proxyMediaCodec())throw new IllegalStateException("no_rockchip_candidate");
            MediaCodec probe=MediaCodec.createDecoderByType("video/avc");
            try{name=probe.getName();}finally{probe.release();}
        }
        begin("MEDIACODEC",name);
        final String decoder=name;
        final Messenger client=new Messenger(new Handler(ui.getLooper()){
            @Override public void handleMessage(Message msg){
                if(completed.getCount()==0)return;
                if(msg.what==CodecWorkerService.FRAME){
                    armed=true;direct=true;phase.recordFrame();
                }else if(msg.what==CodecWorkerService.DONE){
                    Bundle b=msg.getData();result[0]=b.getBoolean("ok");released[0]=b.getBoolean("clean");
                    error[0]=b.getString("error");completed.countDown();
                }
            }
        });
        ServiceConnection connection=new ServiceConnection(){
            @Override public void onServiceConnected(ComponentName n,IBinder binder){
                if(completed.getCount()==0)return;
                remote[0]=new Messenger(binder);
                if(stop){result[0]=true;released[0]=true;completed.countDown();return;}
                Message m=Message.obtain(null,CodecWorkerService.START);m.replyTo=client;
                Bundle b=new Bundle();b.putParcelable("surface",phase.surface);b.putString("url",url);
                b.putString("token",token);b.putString("codec",decoder);b.putInt("width",fixtureWidth);b.putInt("height",fixtureHeight);
                b.putBoolean("inject_process",firstAttempt&&"fault_process".equals(test));
                b.putBoolean("inject",firstAttempt&&("fault_hw".equals(test)||"recover".equals(test)||"fault_cpu".equals(test)));
                m.setData(b);
                try{remote[0].send(m);}catch(RemoteException e){died[0]=true;completed.countDown();}
            }
            @Override public void onServiceDisconnected(ComponentName n){died[0]=true;completed.countDown();}
        };
        try{
            if(acquire(phase)==null)return;
            ui.post(()->{
                try{bound[0]=context.bindService(new Intent(context,CodecWorkerService.class),connection,Context.BIND_AUTO_CREATE);
                    if(!bound[0])completed.countDown();}
                catch(RuntimeException e){completed.countDown();}
            });
            boolean sentStop=false;long stopAt=0;
            while(!completed.await(100,TimeUnit.MILLISECONDS)){
                if(stop&&!sentStop){sentStop=true;stopAt=SystemClock.elapsedRealtime();ui.post(()->{
                    if(remote[0]!=null)try{remote[0].send(Message.obtain(null,CodecWorkerService.STOP));}catch(RemoteException e){died[0]=true;completed.countDown();}
                });}
                if((sentStop&&SystemClock.elapsedRealtime()-stopAt>8000)||(!sentStop&&SystemClock.elapsedRealtime()-phaseLast>12000)){
                    clean=false;throw new IllegalStateException("isolated_worker_timeout");
                }
            }
            if(died[0]){remoteDied=true;clean=false;Log.e("MATLIVE","ISOLATED_PROCESS_DIED "+token);throw new IllegalStateException("isolated_process_died");}
            if(!released[0])clean=false;
            if(!result[0])throw new IllegalStateException(error[0]);
        }finally{
            cleanupStart=SystemClock.elapsedRealtime();armed=false;
            phaseEnd("MEDIACODEC");
            // Do not start a second producer until the isolated service is unbound.
            completed.countDown();
            ui.post(()->{try{if(bound[0])context.unbindService(connection);}catch(RuntimeException e){clean=false;}finally{unbound.countDown();}});
            if(!unbound.await(5,TimeUnit.SECONDS))clean=false;
            retire(phase);
            Log.i("MATLIVE","RELEASE "+token+" mode=MEDIACODEC clean="+clean);
        }
    }
    private void media(boolean firstAttempt) throws Exception {
        if(isolated){isolatedMedia(firstAttempt);return;}

        long ctx=0;MediaCodec codec=null;boolean codecStarted=false;Phase phase=new Phase();
        try{
            String name=rockchipCodec();
            if(name==null&&!proxyMediaCodec())throw new IllegalStateException("no_rockchip_candidate");
            if(stop)return;
            ctx=openRtsp(url);if(ctx==0)throw new IllegalStateException("rtsp_open");
            if(stop)return;
            int w=widthRtsp(ctx),h=heightRtsp(ctx);
            // On physical hardware, never configure OMX on guessed geometry.
            if(w<=0||h<=0)throw new IllegalStateException("unknown_stream_dimensions");
            if(w>1920||h>1080)throw new IllegalStateException("unqualified_stream_dimensions");
            if(fixtureWidth>0&&fixtureHeight>0&&(w!=fixtureWidth||h!=fixtureHeight))
                throw new IllegalStateException("fixture_dimensions_mismatch_"+w+"x"+h);
            int requested=w*h<=640*360?262144:w*h<=1280*720?524288:1048576;
            MediaFormat f=MediaFormat.createVideoFormat("video/avc",w,h);
            f.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,requested);
            Log.i("MATLIVE","INPUT_SIZE "+token+" width="+w+" height="+h+" requested="+requested);
            byte[] csd=configRtsp(ctx);if(csd!=null&&csd.length>0)f.setByteBuffer("csd-0",ByteBuffer.wrap(csd));
            codec=name!=null?MediaCodec.createByCodecName(name):MediaCodec.createDecoderByType("video/avc");
            begin("MEDIACODEC",codec.getName());
            Surface surface=acquire(phase);if(surface==null)return;
            codec.configure(f,surface,null,0);codec.start();codecStarted=true;
            ByteBuffer[] inputs=codec.getInputBuffers();MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
            boolean capacityLogged=false;
            while(!stop){
                if(firstAttempt&&phaseFrames>=3&&("fault_hw".equals(test)||"recover".equals(test)||"fault_cpu".equals(test)))throw new IllegalStateException("injected_mediacodec_fault");
                watchdog();
                int index=codec.dequeueInputBuffer(10000);
                if(index>=0){
                    ByteBuffer buf=inputs[index];buf.clear();
                    if(!buf.isDirect())throw new IllegalStateException("direct_buffer");
                    if(!capacityLogged){Log.i("MATLIVE","INPUT_CAPACITY "+token+" actual="+buf.capacity());capacityLogged=true;}
                    int len=readRtspInto(ctx,buf);
                    if(len<=0){if(stop)break;throw new IllegalStateException(len==-4?"stream_change_before_submit":"packet_read_"+len+" capacity="+buf.capacity());}
                    direct=true;
                    codec.queueInputBuffer(index,0,len,Math.max(0,ptsRtsp(ctx)),0);
                }
                int out=codec.dequeueOutputBuffer(info,10000);
                if(out>=0){boolean render=info.size>0;codec.releaseOutputBuffer(out,render);if(render){armed=true;if(hardwareSurface)ui.post(phase::recordFrame);}}
                else if(out==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED){
                    MediaFormat output=codec.getOutputFormat();
                    int ow=output.getInteger(MediaFormat.KEY_WIDTH),oh=output.getInteger(MediaFormat.KEY_HEIGHT);
                    if(output.containsKey("crop-left")&&output.containsKey("crop-right"))ow=output.getInteger("crop-right")-output.getInteger("crop-left")+1;
                    if(output.containsKey("crop-top")&&output.containsKey("crop-bottom"))oh=output.getInteger("crop-bottom")-output.getInteger("crop-top")+1;
                    Log.i("MATLIVE","OUTPUT_SIZE "+token+" width="+ow+" height="+oh);
                    if(ow!=w||oh!=h)throw new IllegalStateException("output_geometry_mismatch");
                }
            }
        }finally{
            cleanupStart=SystemClock.elapsedRealtime();
            armed=false;
            if(codec!=null){
                phaseEnd("MEDIACODEC");
                try{Log.i("MATLIVE","CODEC_STOP_BEGIN "+token);if(codecStarted)codec.stop();Log.i("MATLIVE","CODEC_STOP_END "+token); }catch(Exception e){clean=false;Log.e("MATLIVE","stop",e);}
                try{Log.i("MATLIVE","CODEC_RELEASE_BEGIN "+token);codec.release();Log.i("MATLIVE","CODEC_RELEASE_END "+token); }catch(Exception e){clean=false;Log.e("MATLIVE","release",e);}
            }
            if(ctx!=0)try{Log.i("MATLIVE","RTSP_CLOSE_BEGIN "+token);closeRtsp(ctx);Log.i("MATLIVE","RTSP_CLOSE_END "+token); }catch(Exception e){clean=false;Log.e("MATLIVE","RTSP close",e);}
            retire(phase);
            Log.i("MATLIVE","RELEASE "+token+" mode=MEDIACODEC clean="+clean);
        }
    }
    // Returns true only for the single, bounded upgrade attempt. No mode cycling.
    private boolean cpu(boolean mayRetry) throws Exception {
        long ctx=0;Phase phase=new Phase();
        try{
            begin("CPU","FFmpeg.h264.cpu");
            Surface surface=acquire(phase);if(surface==null)return false;
            ctx=openCpu(cpuUrl,surface);if(ctx==0)throw new IllegalStateException("cpu_open");
            boolean posted=false;
            while(!stop){
                watchdog();
                int rc=stepCpu(ctx);if(rc<0){if(stop)break;throw new IllegalStateException("cpu_step_"+rc);}
                if(rc>0&&!posted){posted=true;Log.i("MATLIVE","CPU_POSTED "+token);armed=true;}
                if(phaseFrames>=3&&"fault_cpu".equals(test))throw new IllegalStateException("injected_cpu_fault");
                if(mayRetry&&phaseFrames>=3&&phaseFirst>0&&SystemClock.elapsedRealtime()-phaseFirst>=("recover".equals(test)?3500:30000))return true;
            }
            return false;
        }finally{
            cleanupStart=SystemClock.elapsedRealtime();
            armed=false;
            phaseEnd("CPU");
            if(ctx!=0)try{Log.i("MATLIVE","CPU_CLOSE_BEGIN "+token);closeCpu(ctx);Log.i("MATLIVE","CPU_CLOSE_END "+token); }catch(Exception e){clean=false;Log.e("MATLIVE","CPU close",e);}
            retire(phase);
            Log.i("MATLIVE","RELEASE "+token+" mode=CPU clean="+clean);
        }
    }
    private void transition(String from,String to,Throwable why){
        Log.i("MATLIVE","SWITCH "+token+" from="+from+" to="+to+" reason="+(why==null?"retry":why.getClass().getSimpleName()+":"+String.valueOf(why.getMessage()).replace('\n',' ')));
        if(why!=null)Log.e("MATLIVE","SWITCH_CAUSE "+token,why);
    }
    private void decode(){
        String reason="closed";
        try{
            System.loadLibrary("halabdemux");
            if(!stop){
                boolean fallback="cpu".equals(test);
                if(!fallback){
                    try{media(true);}catch(Exception e){
                        if(!stop){transition("MEDIACODEC","CPU",e);fallback=true;}
                    }
                }
                if(fallback&&!stop){
                    if(!clean&&!remoteDied)throw new IllegalStateException("unsafe_previous_release");
                    boolean retry=cpu(!remoteDied&&("recover".equals(test)||("normal".equals(test)&&rockchipCodec()!=null)));
                    if(retry&&!stop){
                        if(!clean)throw new IllegalStateException("unsafe_previous_release");
                        transition("CPU","MEDIACODEC",null);
                        try{media(false);}catch(Exception e){
                            if(!stop){
                                transition("MEDIACODEC","CPU",e);
                                if(!clean)throw new IllegalStateException("unsafe_previous_release");
                                cpu(false);
                            }
                        }
                    }
                }
            }
        }catch(Throwable e){reason=stop?"closed":"decode_error";Log.e("MATLIVE","ERROR "+token,e);}
        finally{armed=false;complete(reason,clean);}
    }
    private void complete(final String reason,final boolean clean){
        ui.post(()->{
            long now=SystemClock.elapsedRealtime();
            double fps=first>0&&last>first?(frames-1)*1000.0/(last-first):0;
            Log.i("MATLIVE","END "+token+" reason="+reason+" fps="+fps+" frames="+frames+
                " release_ms="+(closing>0?now-closing:cleanupStart>0?now-cleanupStart:-1)+" clean="+clean+" direct="+direct+" codec="+codecName);
            finished.done(this);
        });
    }
}

