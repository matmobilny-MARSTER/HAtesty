package test.halab.engines;
import android.app.Activity;
import android.os.Bundle;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.graphics.SurfaceTexture;
import android.view.TextureView;
import android.view.Surface;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.media.MediaExtractor;
import java.nio.ByteBuffer;
public class Panel extends Activity {
    private final Handler h=new Handler();
    private volatile boolean stop, ended;
    private long started, first, measureStart;
    private int frames, base;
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
        TextureView tv=new TextureView(this);
        tv.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
            public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int h0){
                surface=new Surface(t);
                try {
                    if("vlc".equals(mode)){engine=new Engine(Panel.this,surface,url);name="libvlc-hw-requested";}
                    else {worker=new Thread(()->decode(),"halab-decoder");worker.start();}
                } catch(Throwable e){done("open_error");Log.e("HALABENG","open",e);}
            }
            public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h0){}
            public boolean onSurfaceTextureDestroyed(SurfaceTexture t){return true;}
            public void onSurfaceTextureUpdated(SurfaceTexture t){
                if(ended)return;frames++;
                if(first==0){first=SystemClock.elapsedRealtime();h.postDelayed(()->{base=frames;measureStart=SystemClock.elapsedRealtime();h.postDelayed(()->done("played"),4000);},1000);}
            }
        });
        setContentView(tv);
        h.postDelayed(()->{if(first==0)done("first_frame_timeout");},10000);
    }
    private void decode(){
        MediaCodec codec=null;MediaExtractor extractor=null;long ctx=0;
        try{
            MediaFormat fmt;
            boolean direct="ffmpeg_direct".equals(mode);
            if("ffmpeg".equals(mode)||direct){
                System.loadLibrary("halabdemux");
                ctx=openRtsp(url);if(ctx==0)throw new IllegalStateException("RTSP open failed");
                int width=direct?widthRtsp(ctx):640,height=direct?heightRtsp(ctx):360;
                if(width<=0||height<=0){width=640;height=360;Log.i("HALABENG","STAGE "+token+" dimensions_from_lab_profile");}
                fmt=MediaFormat.createVideoFormat("video/avc",width,height);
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
            while(!stop){
                int index=eos?-1:codec.dequeueInputBuffer(10000);
                if(index>=0&&!eos){
                    ByteBuffer buf=input[index];buf.clear();int len;long pts;
                    if(ctx!=0){
                        if(!inputPathLogged){Log.i("HALABENG","INPUT_PATH "+token+" "+(direct&&buf.isDirect()?"direct":"array"));inputPathLogged=true;}
                        if(direct&&buf.isDirect()){
                            len=readRtspInto(ctx,buf);
                            if(len==-2||len==-3)throw new IllegalStateException("direct input buffer failed "+len);
                        }else {byte[] data=readRtsp(ctx);len=data==null?-1:data.length;if(len>=0){if(len>buf.remaining())throw new IllegalStateException("input packet exceeds codec buffer");buf.put(data);}}
                        pts=ptsRtsp(ctx);
                    }
                    else {len=extractor.readSampleData(buf,0);pts=extractor.getSampleTime();if(len>=0)extractor.advance();}
                    if(len<0){eos=true;eosAt=SystemClock.elapsedRealtime();codec.queueInputBuffer(index,0,0,0,MediaCodec.BUFFER_FLAG_END_OF_STREAM);}
                    else codec.queueInputBuffer(index,0,len,Math.max(0,pts),0);
                }
                int out=codec.dequeueOutputBuffer(info,10000);
                if(out==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED){
                    MediaFormat output=codec.getOutputFormat();
                    int w=output.getInteger(MediaFormat.KEY_WIDTH),h=output.getInteger(MediaFormat.KEY_HEIGHT);
                    if(output.containsKey("crop-left")&&output.containsKey("crop-right"))w=output.getInteger("crop-right")-output.getInteger("crop-left")+1;
                    if(output.containsKey("crop-top")&&output.containsKey("crop-bottom"))h=output.getInteger("crop-bottom")-output.getInteger("crop-top")+1;
                    Log.i("HALABENG","OUTPUT_FORMAT "+token+" "+w+"x"+h);
                }
                if(out>=0){codec.releaseOutputBuffer(out,info.size>0);if((info.flags&MediaCodec.BUFFER_FLAG_END_OF_STREAM)!=0)break;}
                if(eos&&out<0&&(!direct||SystemClock.elapsedRealtime()-eosAt>500))break;
            }
        }catch(Throwable e){Log.e("HALABENG","decode",e);h.post(()->done("decode_error"));}
        finally{
            if(codec!=null){try{codec.stop();}catch(Exception ignored){}try{codec.release();}catch(Exception ignored){}}
            if(extractor!=null)extractor.release();if(ctx!=0)closeRtsp(ctx);
        }
    }
    private void done(String reason){
        if(ended)return;ended=true;long end=SystemClock.elapsedRealtime();stop=true;
        double fps=measureStart==0?0:(frames-base)*1000.0/Math.max(1,end-measureStart);
        boolean vlcReleased=true;
        try{if(engine!=null){engine.close();engine=null;}}catch(Throwable e){vlcReleased=false;Log.e("HALABENG","vlc release",e);}
        final boolean initial=vlcReleased;
        new Thread(()->{
            boolean released=initial;
            try{if(worker!=null){worker.join(4000);released=initial&&!worker.isAlive();}}catch(Throwable e){released=false;Log.e("HALABENG","release",e);}
            final boolean ok=released;
            h.post(()->{
                if(surface!=null){surface.release();surface=null;}
                Log.i("HALABENG","RESULT "+token+" "+reason+" startup_ms="+(first==0?-1:first-started)+" fps="+fps+" frames="+frames+" release_ms="+(SystemClock.elapsedRealtime()-end)+" released="+ok+" codec="+name.replace(' ','_'));
                finish();
            });
        },"halab-release").start();
    }
    @Override public void onDestroy(){stop=true;h.removeCallbacksAndMessages(null);super.onDestroy();}
}

