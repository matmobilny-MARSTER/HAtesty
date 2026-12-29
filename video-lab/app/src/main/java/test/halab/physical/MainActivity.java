package test.halab.physical;
import android.app.Activity;
import android.os.*;
import android.graphics.*;
import android.view.*;
import android.widget.*;
import android.util.Log;
import java.net.*;
import java.io.*;
import java.util.concurrent.*;
import org.json.JSONObject;

public class MainActivity extends Activity {
 static final String TAG="MATVID";
 final Handler h=new Handler();
 final ExecutorService photos=Executors.newSingleThreadExecutor();
 LinearLayout grid; FrameLayout root; TextureView texture; Engine engine;
 String host,rtsp; int cycles,cycle=0,frames=0,windowFrames=0,measureMs,expectedFps;
 long start,first,window,closing; volatile boolean live=false,stopped=false; boolean finishing=false,gridReady=false; volatile int generation=0,rounds=0;
 ImageView[] tiles=new ImageView[5];
 void event(String kind,Object... kv){
  try{JSONObject j=new JSONObject();j.put("event",kind);j.put("cycle",cycle);j.put("elapsed_ms",SystemClock.elapsedRealtime());for(int i=0;i<kv.length;i+=2)j.put((String)kv[i],kv[i+1]);Log.i(TAG,j.toString());}catch(Exception e){Log.e(TAG,"json",e);}
 }
 @Override public void onCreate(Bundle b){super.onCreate(b);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
  host=getIntent().getStringExtra("http");rtsp=getIntent().getStringExtra("rtsp");cycles=getIntent().getIntExtra("cycles",100);
  measureMs=getIntent().getIntExtra("measure_ms",5000);expectedFps=getIntent().getIntExtra("fps",15);
  if(host==null||rtsp==null||!host.startsWith("http://")||!rtsp.startsWith("rtsp://")||cycles<1||cycles>100||measureMs<3000||measureMs>3600000){event("invalid_arguments");finish();return;}
  root=new FrameLayout(this);grid=new LinearLayout(this);grid.setOrientation(LinearLayout.VERTICAL);
  for(int row=0;row<2;row++){LinearLayout line=new LinearLayout(this);grid.addView(line,new LinearLayout.LayoutParams(-1,0,1));for(int i=row*3;i<Math.min(5,row*3+3);i++){tiles[i]=new ImageView(this);tiles[i].setScaleType(ImageView.ScaleType.FIT_CENTER);line.addView(tiles[i],new LinearLayout.LayoutParams(0,-1,1));}}
  root.addView(grid);setContentView(root);event("start","engine",BuildConfig.FLAVOR,"cycles",cycles,"fps_target",expectedFps,"measurement_kind","texture_updates_proxy");
  h.post(refresh);h.postDelayed(new Runnable(){public void run(){if(!gridReady&&!stopped){event("fatal","reason","initial_jpeg_timeout");finish();}}},45000);
 }
 final Runnable refresh=new Runnable(){public void run(){
  if(stopped)return;h.postDelayed(this,15000);if(live||finishing)return;
  final int g=generation;photos.submit(new Runnable(){public void run(){final Bitmap[] bs=new Bitmap[5];int n=0;
   for(int i=0;i<5;i++){if(stopped||g!=generation)break;HttpURLConnection c=null;try{c=(HttpURLConnection)new URL(host+"/cam"+(i+1)+".jpg?at="+System.currentTimeMillis()).openConnection();c.setConnectTimeout(2500);c.setReadTimeout(2500);try(InputStream in=c.getInputStream()){bs[i]=BitmapFactory.decodeStream(in);}if(bs[i]!=null)n++;}catch(Exception ignored){}finally{if(c!=null)c.disconnect();}}
   final int count=n;h.post(new Runnable(){public void run(){if(stopped||live||g!=generation){for(Bitmap x:bs)if(x!=null)x.recycle();return;}for(int i=0;i<5;i++)if(bs[i]!=null)tiles[i].setImageBitmap(bs[i]);event("jpeg_round","loaded",count,"interval_ms",15000);if(count==5&&++rounds>=2&&!gridReady){gridReady=true;h.postDelayed(open,500);}}});
  }});
 }};
 final Runnable open=new Runnable(){public void run(){if(stopped||live||finishing)return;if(cycle>=cycles){event("done","completed",cycle);return;}cycle++;generation++;live=true;frames=0;first=0;window=0;windowFrames=0;start=SystemClock.elapsedRealtime();grid.setVisibility(View.GONE);
  texture=new TextureView(MainActivity.this);root.addView(texture,new FrameLayout.LayoutParams(-1,-1));
  final int current=cycle;
  texture.setSurfaceTextureListener(new TextureView.SurfaceTextureListener(){
   public void onSurfaceTextureAvailable(SurfaceTexture t,int w,int hh){try{engine=new Engine(MainActivity.this);engine.start(rtsp.replace("{cam}","cam"+((current-1)%5+1)),texture,new Engine.Callback(){public void error(final String err){h.post(()->{if(live&&cycle==current)close("error:"+err);});}public void info(final String k,final String v){h.post(()->{if(cycle==current)event("engine_info","key",k,"value",v);});}});}catch(Throwable e){close("start_exception:"+e.getClass().getName());}}
   public void onSurfaceTextureSizeChanged(SurfaceTexture t,int w,int hh){}
   public boolean onSurfaceTextureDestroyed(SurfaceTexture t){return true;}
   public void onSurfaceTextureUpdated(SurfaceTexture t){if(!live||cycle!=current)return;frames++;if(first==0){first=SystemClock.elapsedRealtime();event("first_frame","startup_ms",first-start);h.postDelayed(()->{if(!live||cycle!=current)return;window=SystemClock.elapsedRealtime();windowFrames=frames;h.postDelayed(()->{if(live&&cycle==current)close("played");},measureMs);},1000);}}
  });event("opening");h.postDelayed(()->{if(live&&cycle==current&&first==0)close("timeout");},15000);
 }};
 void close(String reason){if(!live||finishing)return;finishing=true;live=false;closing=SystemClock.elapsedRealtime();long elapsed=window==0?0:closing-window;double fps=elapsed==0?0:1000.0*(frames-windowFrames)/elapsed;long startup=first==0?-1:first-start;
  event("closing","reason",reason);boolean released=true;try{if(engine!=null)released=engine.stop();}catch(Throwable e){released=false;}engine=null;
  if(texture!=null){root.removeView(texture);texture=null;}grid.setVisibility(View.VISIBLE);finishing=false;event("result","reason",reason,"startup_ms",startup,"fps_proxy",fps,"frames_proxy",frames,"release_ms",SystemClock.elapsedRealtime()-closing,"released",released,"screen_pass",reason.equals("played")&&released&&fps>=Math.max(8,expectedFps*0.75));
  if(!released){event("fatal","reason","release_failed");return;}
  // Keep the grid visible long enough for at least one 15-second refresh every ten cycles.
  h.postDelayed(open,cycle%10==0?17000:1000);
 }
 @Override protected void onDestroy(){stopped=true;h.removeCallbacksAndMessages(null);photos.shutdownNow();try{if(engine!=null)engine.stop();}catch(Throwable ignored){}super.onDestroy();}
}
