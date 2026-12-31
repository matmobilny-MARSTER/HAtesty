package test.halab.engines;
import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.graphics.SurfaceTexture;
import android.view.TextureView;
import android.view.Surface;
import android.view.SurfaceView;
import android.view.SurfaceHolder;
import java.util.concurrent.atomic.AtomicInteger;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.media.MediaExtractor;
import java.nio.ByteBuffer;
public class Panel extends Activity {
    private final Handler h=new Handler();
    private volatile boolean stop, ended;
    private long started, first, measureStart;
    private int frames, base, submittedBase;
    private final AtomicInteger submitted=new AtomicInteger();
    private boolean comparison, ownsSurface;
    private long fixtureHoldMs=4000;
    private long windowStartNs;
    private String mode, url, token; private volatile String name="unknown";
    private Surface surface; private Engine engine; private Thread worker;
    private static native long openRtsp(String url);
    private static native byte[] readRtsp(long ctx);
    private static native int readRtspInto(long ctx,ByteBuffer buffer);
    private static native int widthRtsp(long ctx);
    private static native int heightRtsp(long ctx);
    private static native byte[] configRtsp(long ctx);
    private static native long ptsRtsp(long ctx);
    private static native void closeRtsp(long ctx);
    @Override public void onCreate(Bundle b){
        super.onCreate(b);
        mode=getIntent().getStringExtra("mode");url=getIntent().getStringExtra("url");token=getIntent().getStringExtra("token");
        started=SystemClock.elapsedRealtime();
        comparison=getIntent().getBooleanExtra("compare_surface",false);
        int requestedHold=getIntent().getIntExtra("fixture_hold_seconds",4);
        if(requestedHold<3||requestedHold>3600){finish();return;}
        fixtureHoldMs=1000L*requestedHold;
        if("ffmpeg_surface".equals(mode)){
            SurfaceView sv=new SurfaceView(this);
            sv.getHolder().addCallback(new SurfaceHolder.Callback(){
                public void surfaceCreated(SurfaceHolder holder){startDecoder(holder.getSurface(),false);}
                public void surfaceChanged(SurfaceHolder holder,int format,int width,int height){}
                public void surfaceDestroyed(SurfaceHolder holder){if(!ended)done("surface_destroyed");}
            });
            setContentView(sv);
        }else{
        TextureView tv=new TextureView(this);
        tv.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
            public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int h0){
                startDecoder(new Surface(t),true);
            }
            public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h0){}
            public boolean onSurfaceTextureDestroyed(SurfaceTexture t){if(comparison&&!ended)done("surface_destroyed");return true;}
            public void onSurfaceTextureUpdated(SurfaceTexture t){
                if(ended)return;frames++;
                if(!comparison&&first==0){first=SystemClock.elapsedRealtime();h.postDelayed(()->{base=frames;measureStart=SystemClock.elapsedRealtime();h.postDelayed(()->done("played"),fixtureHoldMs);},1000);}
            }
        });
        setContentView(tv);
        }
        h.postDelayed(()->{if(first==0)done("first_frame_timeout");},10000);
    }
    private void startDecoder(Surface target,boolean owned){
        if(ended||worker!=null||engine!=null){if(owned)target.release();return;}
        surface=target;ownsSurface=owned;
        try {
            if("vlc".equals(mode)){engine=new Engine(this,surface,url);name="libvlc-hw-requested";}
            else {worker=new Thread(()->decode(),"halab-decoder");worker.start();}
        }catch(Throwable e){done("open_error");Log.e("HALABENG","open",e);}
    }
    // Same decoder-output metric for both renderers, not a display presentation count.
    private void recordOutput(){
        if(!comparison||stop)return;
        if(submitted.incrementAndGet()==1){
            final long arrival=SystemClock.elapsedRealtime();
            h.post(()->{
                if(ended)return;
                first=arrival;
                h.postDelayed(()->{
                    if(ended)return;
                    base=frames;submittedBase=submitted.get();
                    windowStartNs=System.nanoTime();measureStart=SystemClock.elapsedRealtime();
                    Log.i("HALABENG","WINDOW_START "+token+" "+windowStartNs);
                    h.postDelayed(()->done("played"),fixtureHoldMs);
                },1000);
            });
        }
    }
    private void decode(){
        MediaCodec codec=null;MediaExtractor extractor=null;long ctx=0;
        try{
            MediaFormat fmt;
            boolean sized="ffmpeg_sized".equals(mode)||"ffmpeg_pump".equals(mode)||"ffmpeg_surface".equals(mode);
            boolean pump="ffmpeg_pump".equals(mode);
            boolean direct="ffmpeg_direct".equals(mode)||sized;
            if("ffmpeg".equals(mode)||direct){
                System.loadLibrary("halabdemux");
                ctx=openRtsp(url);if(ctx==0)throw new IllegalStateException("RTSP open failed");
                int width=direct?widthRtsp(ctx):640,height=direct?heightRtsp(ctx):360;
                if(width<=0||height<=0){
                    // Known synthetic source metadata only; never infer production camera dimensions from this.
                    width=sized?getIntent().getIntExtra("fixture_width",0):640;
                    height=sized?getIntent().getIntExtra("fixture_height",0):360;
                    if(width<=0||height<=0||width>1920||height>1080)throw new IllegalStateException("unknown fixture dimensions");
                    Log.i("HALABENG","STAGE "+token+" dimensions_from_lab_profile");
                }
                fmt=MediaFormat.createVideoFormat("video/avc",width,height);
                if(sized){
                    int bytes=width*height<=640*360?262144:width*height<=1280*720?524288:1048576;
                    fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,bytes);
                    Log.i("HALABENG","STAGE "+token+" input_size_request "+width+"x"+height+" "+bytes);
                }
                byte[] csd=configRtsp(ctx);
                if(csd!=null && csd.length>0)fmt.setByteBuffer("csd-0",ByteBuffer.wrap(csd));
            }else{
                extractor=new MediaExtractor();Log.i("HALABENG","STAGE "+token+" extractor_set_data_source_begin");extractor.setDataSource(url);Log.i("HALABENG","STAGE "+token+" extractor_set_data_source_end tracks="+extractor.getTrackCount());
                fmt=null;
                for(int i=0;i<extractor.getTrackCount();i++){MediaFormat f=extractor.getTrackFormat(i);if("video/avc".equals(f.getString("mime"))){extractor.selectTrack(i);fmt=f;break;}}
                if(fmt==null)throw new IllegalStateException("H264 track missing");
            }
            Log.i("HALABENG","STAGE "+token+" codec_create");codec=MediaCodec.createDecoderByType("video/avc");name=codec.getName();
            codec.configure(fmt,surface,null,0);codec.start();Log.i("HALABENG","STAGE "+token+" codec_started "+name);
            ByteBuffer[] input=codec.getInputBuffers(); MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
            boolean eos=false;long eosAt=0;boolean inputPathLogged=false;
            if(pump)Log.i("HALABENG","STAGE "+token+" bounded_output_pump");
            while(!stop){
                // Drain ready output before potentially blocking on a network packet.
                if(pump&&drain(codec,info,0,8))break;
                int index=eos?-1:codec.dequeueInputBuffer(pump?2000:10000);
                if(index>=0&&!eos){
                    ByteBuffer buf=input[index];buf.clear();int len;long pts;
                    if(ctx!=0){
                        if(!inputPathLogged){Log.i("HALABENG","INPUT_PATH "+token+" "+(direct&&buf.isDirect()?"direct":"array"));Log.i("HALABENG","STAGE "+token+" input_capacity "+buf.capacity());inputPathLogged=true;}
                        if(direct&&buf.isDirect()){
                            len=readRtspInto(ctx,buf);
                            if(len==-2||len==-3)throw new IllegalStateException("direct input buffer failed "+len+" capacity="+buf.capacity());
                        }else {byte[] data=readRtsp(ctx);len=data==null?-1:data.length;if(len>=0){if(len>buf.remaining())throw new IllegalStateException("input packet exceeds codec buffer");buf.put(data);}}
                        pts=ptsRtsp(ctx);
                    }
                    else {len=extractor.readSampleData(buf,0);pts=extractor.getSampleTime();if(len>=0)extractor.advance();}
                    if(len<0){eos=true;eosAt=SystemClock.elapsedRealtime();codec.queueInputBuffer(index,0,0,0,MediaCodec.BUFFER_FLAG_END_OF_STREAM);}
                    else codec.queueInputBuffer(index,0,len,Math.max(0,pts),0);
                }
                if(pump){
                    if(drain(codec,info,2000,8))break;
                    if(eos&&SystemClock.elapsedRealtime()-eosAt>500)break;
                }else{
                    int out=codec.dequeueOutputBuffer(info,10000);
                    if(out==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED){
                        MediaFormat output=codec.getOutputFormat();
                        int w=output.getInteger(MediaFormat.KEY_WIDTH),h=output.getInteger(MediaFormat.KEY_HEIGHT);
                        if(output.containsKey("crop-left")&&output.containsKey("crop-right"))w=output.getInteger("crop-right")-output.getInteger("crop-left")+1;
                        if(output.containsKey("crop-top")&&output.containsKey("crop-bottom"))h=output.getInteger("crop-bottom")-output.getInteger("crop-top")+1;
                        Log.i("HALABENG","OUTPUT_FORMAT "+token+" "+w+"x"+h);
                    }
                    if(out>=0){boolean render=info.size>0;codec.releaseOutputBuffer(out,render);if(render)recordOutput();if((info.flags&MediaCodec.BUFFER_FLAG_END_OF_STREAM)!=0)break;}
                    if(eos&&out<0&&(!direct||SystemClock.elapsedRealtime()-eosAt>500))break;
                }
            }
        }catch(Throwable e){Log.e("HALABENG","decode",e);Log.i("HALABENG","DETAIL "+token+" "+e.getClass().getSimpleName()+": "+e.getMessage());h.post(()->done("decode_error"));}
        finally{
            if(codec!=null){try{codec.stop();}catch(Exception ignored){}try{codec.release();}catch(Exception ignored){}}
            if(extractor!=null)extractor.release();if(ctx!=0)closeRtsp(ctx);
        }
    }
    // Only the worker touches MediaCodec. Bounded burst; no intentional frame dropping.
    private boolean drain(MediaCodec codec,MediaCodec.BufferInfo info,long waitUs,int budget){
        for(int i=0;i<budget&&!stop;i++){
            int out=codec.dequeueOutputBuffer(info,i==0?waitUs:0);
            if(out==MediaCodec.INFO_TRY_AGAIN_LATER)return false;
            if(out==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED){
                MediaFormat f=codec.getOutputFormat();
                int w=f.getInteger(MediaFormat.KEY_WIDTH),h=f.getInteger(MediaFormat.KEY_HEIGHT);
                if(f.containsKey("crop-left")&&f.containsKey("crop-right"))w=f.getInteger("crop-right")-f.getInteger("crop-left")+1;
                if(f.containsKey("crop-top")&&f.containsKey("crop-bottom"))h=f.getInteger("crop-bottom")-f.getInteger("crop-top")+1;
                Log.i("HALABENG","OUTPUT_FORMAT "+token+" "+w+"x"+h);
            }else if(out>=0){
                boolean render=info.size>0;codec.releaseOutputBuffer(out,render);if(render)recordOutput();
                if((info.flags&MediaCodec.BUFFER_FLAG_END_OF_STREAM)!=0)return true;
            }
        }
        return false;
    }
    private void done(String reason){
        if(ended)return;ended=true;long end=SystemClock.elapsedRealtime();stop=true;
        int count=comparison?submitted.get():frames;
        double fps=measureStart==0?0:(count-(comparison?submittedBase:base))*1000.0/Math.max(1,end-measureStart);
        if(comparison&&windowStartNs!=0){
            double textureFps=(frames-base)*1000.0/Math.max(1,end-measureStart);
            Log.i("HALABENG","WINDOW_END "+token+" "+windowStartNs+" "+System.nanoTime()+" "+textureFps);
        }
        boolean vlcReleased=true;
        try{if(engine!=null){engine.close();engine=null;}}catch(Throwable e){vlcReleased=false;Log.e("HALABENG","vlc release",e);}
        final boolean initial=vlcReleased;
        new Thread(()->{
            boolean released=initial;
            try{if(worker!=null){worker.join(4000);released=initial&&!worker.isAlive();}}catch(Throwable e){released=false;Log.e("HALABENG","release",e);}
            final boolean ok=released;
            h.post(()->{
                if(surface!=null){if(ownsSurface)surface.release();surface=null;}
                Log.i("HALABENG","RESULT "+token+" "+reason+" startup_ms="+(first==0?-1:first-started)+" fps="+fps+" frames="+count+" release_ms="+(SystemClock.elapsedRealtime()-end)+" released="+ok+" codec="+name.replace(' ','_'));
                finish();
            });
        },"halab-release").start();
    }
    @Override public void onDestroy(){stop=true;h.removeCallbacksAndMessages(null);super.onDestroy();}
}

