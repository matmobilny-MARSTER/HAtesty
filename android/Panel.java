package test.halab.panel;
import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.webkit.*;
import android.net.Uri;
import android.os.Handler;
import android.os.SystemClock;
import android.widget.VideoView;
import android.media.MediaPlayer;
import android.graphics.SurfaceTexture;
import android.view.TextureView;
import android.view.Surface;
public class Panel extends Activity {
    private WebView web;
    private MediaPlayer rtsp; private Surface rtspSurface;
    private long rtspStart, firstFrame, windowStart; private int frames, windowFrames;
    private boolean ended;
    private void finishRtsp(String reason){
        if(ended)return;ended=true;long t=SystemClock.elapsedRealtime();
        double fps=windowStart>0?(frames-windowFrames)*1000.0/Math.max(1,t-windowStart):0;
        if(rtsp!=null){try{rtsp.stop();}catch(Exception ignored){} rtsp.release();rtsp=null;}
        if(rtspSurface!=null){rtspSurface.release();rtspSurface=null;}
        Log.i("HALAB","LAB_RTSP_RESULT "+reason+" startup_ms="+(firstFrame==0?-1:firstFrame-rtspStart)+" fps="+fps+" frames="+frames+" release_ms="+(SystemClock.elapsedRealtime()-t));
        finish();
    }
    private void startRtsp(final String url){
        rtspStart=SystemClock.elapsedRealtime();
        TextureView tv=new TextureView(this);
        tv.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
            public void onSurfaceTextureAvailable(SurfaceTexture tex,int w,int h){
                try{
                    rtspSurface=new Surface(tex);rtsp=new MediaPlayer();rtsp.setSurface(rtspSurface);
                    rtsp.setOnErrorListener((mp,what,extra)->{finishRtsp("error_"+what+"_"+extra);return true;});
                    rtsp.setOnPreparedListener(mp->mp.start());rtsp.setDataSource(url);rtsp.prepareAsync();
                }catch(Exception e){finishRtsp("exception");}
            }
            public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int h){}
            public boolean onSurfaceTextureDestroyed(SurfaceTexture t){return true;}
            public void onSurfaceTextureUpdated(SurfaceTexture t){
                if(ended||rtsp==null)return;
                frames++;
                if(firstFrame==0){firstFrame=SystemClock.elapsedRealtime();handler.postDelayed(()->{windowFrames=frames;windowStart=SystemClock.elapsedRealtime();handler.postDelayed(()->finishRtsp("played"),4000);},1000);}
            }
        });
        setContentView(tv);handler.postDelayed(()->{if(firstFrame==0)finishRtsp("timeout");},10000);
    }

    private VideoView nativeVideo;
    private final Handler handler=new Handler();
    private boolean nativeStarted=false;
    private void runNative(){
        if(nativeStarted || isFinishing())return;
        nativeStarted=true;
        web.stopLoading();
        web.loadUrl("about:blank");
        web.onPause();
        nativeVideo=new VideoView(this);
        setContentView(nativeVideo);
        final long started=SystemClock.elapsedRealtime();
        nativeVideo.setOnErrorListener((mp,what,extra)->{Log.i("HALAB","LAB_NATIVE_ERROR "+what+" "+extra);releaseNative();return true;});
        nativeVideo.setOnPreparedListener(mp->{Log.i("HALAB","LAB_NATIVE_PREPARED_MS "+(SystemClock.elapsedRealtime()-started));nativeVideo.start();});
        nativeVideo.setOnInfoListener((mp,what,extra)->{if(what==MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START)Log.i("HALAB","LAB_NATIVE_FIRST_FRAME_MS "+(SystemClock.elapsedRealtime()-started));return false;});
        nativeVideo.setVideoURI(Uri.parse("http://10.0.2.2:8765/sample.mp4"));
        handler.postDelayed(new Runnable(){public void run(){
            if(nativeVideo==null)return;
            int pos=nativeVideo.getCurrentPosition();
            if(pos>=2000){Log.i("HALAB","LAB_NATIVE_PASS position_ms="+pos);releaseNative();}
            else if(SystemClock.elapsedRealtime()-started<18000)handler.postDelayed(this,500);
            else{Log.i("HALAB","LAB_NATIVE_TIMEOUT position_ms="+pos);releaseNative();}
        }},500);
    }
    private void releaseNative(){
        if(nativeVideo==null)return;
        final long started=SystemClock.elapsedRealtime();
        nativeVideo.stopPlayback();nativeVideo=null;
        setContentView(web);
        web.onResume();
        Log.i("HALAB","LAB_NATIVE_RELEASE_MS "+(SystemClock.elapsedRealtime()-started));
    }
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        String url=getIntent().getStringExtra("native_rtsp");
        if(url!=null&&url.startsWith("rtsp://10.0.2.2:")){startRtsp(url);return;}
        web=new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onConsoleMessage(ConsoleMessage m){
                Log.i("HALAB",m.message()); if(m.message().equals("LAB_RELEASE_DOM 0") || m.message().startsWith("LAB_H264_ERROR")) handler.postDelayed(()->runNative(),1000); return true;
            }
        });
        setContentView(web);
        web.loadUrl("http://10.0.2.2:8765/");
        handler.postDelayed(()->runNative(),30000);
    }
    @Override protected void onDestroy(){ handler.removeCallbacksAndMessages(null);if(rtsp!=null){rtsp.release();rtsp=null;}if(rtspSurface!=null){rtspSurface.release();rtspSurface=null;}if(nativeVideo!=null)nativeVideo.stopPlayback();if(web!=null){web.stopLoading();web.destroy();} super.onDestroy(); }
}