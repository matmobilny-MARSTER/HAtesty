package test.halab.dashboard;
import android.app.Activity;
import android.os.*;
import android.graphics.*;
import android.view.*;
import android.webkit.*;
import android.widget.*;
import org.json.*;
import java.net.*;
import java.io.*;
import java.util.concurrent.*;

public final class Panel extends Activity {
 static final int BLUE=0xff203b56,BG=0xff101923,WHITE=0xfff0f3f5;
 final Handler h=new Handler(); final ExecutorService io=Executors.newSingleThreadExecutor();
 String base,mode,query; volatile boolean stopped; String[] labels=new String[12]; Bitmap[] images=new Bitmap[5];
 View[] tile=new View[12]; ImageView[] pics=new ImageView[5]; FrameLayout root; Dashboard canvas;
 WebView web; Object gecko; int state=-1, seq=-1, pending=-1, pendingJpeg=-1; volatile long nextJpeg; volatile boolean liveActive; LivePlayer player; int liveSeq; String rtspBase; boolean busy=false;
 @Override public void onCreate(Bundle b){super.onCreate(b);
   getWindow().getDecorView().setSystemUiVisibility(5894);
   getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
   mode=BuildConfig.FLAVOR;String host=getIntent().getStringExtra("base"),run=getIntent().getStringExtra("run");
   if(host==null)host="http://10.0.2.2:8767";if(run==null)run="manual";
   if(!host.matches("http://[0-9.]+:[0-9]+")||!run.matches("[a-zA-Z0-9_-]+")){finish();return;}
   base=host;query="?run="+run;rtspBase=getIntent().getStringExtra("rtsp");String url=base+"/page/"+mode+query;
   if("gecko".equals(mode)){try{gecko=Class.forName("test.halab.dashboard.GeckoBrowser").newInstance();gecko.getClass().getMethod("start",Activity.class,String.class).invoke(gecko,this,url);}catch(Exception e){android.util.Log.e("MATDASH","Gecko failed",e);finish();}return;}
   if("webview".equals(mode)||"lite".equals(mode)){web=new WebView(this);web.getSettings().setJavaScriptEnabled(true);web.getSettings().setDomStorageEnabled(true);web.setWebViewClient(new WebViewClient());setContentView(web);web.loadUrl(url);return;}
   for(int i=0;i<12;i++)labels[i]="Loading";
   if("canvas".equals(mode)){canvas=new Dashboard();setContentView(canvas);}else if(isHybrid()){root=new HybridLayout();setContentView(root);}else {root=new FrameLayout(this);root.setBackgroundColor(BG);setContentView(root);root.post(new Runnable(){public void run(){buildViews();}});}
   h.post(poll);
 }
 boolean isIntegrated(){return "integrated".equals(mode);}
 boolean isHybrid(){return isIntegrated()||"hybrid".equals(mode);}
 int px(float x){return Math.round(x*root.getWidth()/1280f);} int py(float y){return Math.round(y*root.getHeight()/800f);}
 void put(View v,int x,int y,int w,int ht){FrameLayout.LayoutParams p=new FrameLayout.LayoutParams(px(w),py(ht));p.leftMargin=px(x);p.topMargin=py(y);root.addView(v,p);}
 TextView label(String s){TextView v=new TextView(this);v.setTextColor(WHITE);v.setGravity(Gravity.CENTER);v.setTextSize(18);v.setBackgroundColor(BLUE);v.setText(s);return v;}
 void buildViews(){if(root.getWidth()==0||root.getHeight()==0){root.postDelayed(new Runnable(){public void run(){buildViews();}},50);return;}
   put(label("MAT Dashboard LAB"),16,12,1248,48);
   for(int i=0;i<12;i++){TextView v=label(labels[i]);tile[i]=v;put(v,16+(i%4)*312,80+(i/4)*100,296,84);if(i==0)v.setOnClickListener(new View.OnClickListener(){public void onClick(View v){action();}});}
   for(int i=0;i<5;i++){ImageView v=new ImageView(this);v.setScaleType(ImageView.ScaleType.FIT_CENTER);v.setBackgroundColor(BLUE);pics[i]=v;put(v,16+i*250,400,240,240);if(images[i]!=null)v.setImageBitmap(images[i]);}
   put(label("Five cameras • JPEG every 15 s"),16,668,1248,60);
 }
 byte[] get(String path)throws Exception{HttpURLConnection c=(HttpURLConnection)new URL(base+path).openConnection();c.setConnectTimeout(2500);c.setReadTimeout(2500);c.setUseCaches(false);
   try{InputStream in=c.getInputStream();ByteArrayOutputStream o=new ByteArrayOutputStream();byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1)o.write(buf,0,n);in.close();return o.toByteArray();}finally{c.disconnect();}}
 JSONObject json(String p)throws Exception{return new JSONObject(new String(get(p),"UTF-8"));}
 final Runnable poll=new Runnable(){public void run(){if(stopped)return;if(!busy){busy=true;io.execute(new Runnable(){public void run(){
   try{final JSONObject data=json("/api/states"+query);final Bitmap[] fresh=new Bitmap[5];boolean due=!liveActive&&SystemClock.elapsedRealtime()>=nextJpeg;
     if(due){nextJpeg=SystemClock.elapsedRealtime()+15000;for(int i=0;i<5;i++){byte[] b=get("/jpeg/"+i+query);fresh[i]=BitmapFactory.decodeByteArray(b,0,b.length);}}
     h.post(new Runnable(){public void run(){if(stopped)return;apply(data);boolean all=due;for(int i=0;i<5;i++)if(fresh[i]!=null){images[i]=fresh[i];if(pics[i]!=null)pics[i].setImageBitmap(fresh[i]);}else all=false;
       if(all){final int id=data.optInt("seq");if(canvas!=null){pendingJpeg=id;canvas.invalidate();}else if(root!=null){root.postOnAnimation(new Runnable(){public void run(){root.postOnAnimation(new Runnable(){public void run(){mark("jpeg_drawn",id);}});}});}}}});
   }catch(Exception e){android.util.Log.w("MATDASH","poll error",e);}finally{h.post(new Runnable(){public void run(){busy=false;}});}
 }});}h.postDelayed(this,1000);}};
 void apply(JSONObject data){JSONArray a=data.optJSONArray("tiles");if(a==null)return;int now=data.optInt("seq");if(now<seq)return;boolean changed=false;
   for(int i=0;i<12;i++){String next=a.optString(i,"?");if(!next.equals(labels[i])){labels[i]=next;changed=true;if(tile[i]!=null)((TextView)tile[i]).setText(next);}}
   state=data.optInt("state");if(canvas!=null&&(changed||now!=seq))canvas.invalidate();
   if(now!=seq){seq=now;if(canvas!=null){pending=now;}else if(root!=null){final int id=now;root.postOnAnimation(new Runnable(){public void run(){root.postOnAnimation(new Runnable(){public void run(){mark("render",id);}});}});}}
 }
 void mark(final String type,final int id){if(stopped)return;io.execute(new Runnable(){public void run(){try{get("/mark"+query+"&type="+type+"&seq="+id);}catch(Exception ignored){}}});}
 void action(){if(stopped)return;io.execute(new Runnable(){public void run(){try{final JSONObject d=json("/api/toggle"+query);h.post(new Runnable(){public void run(){if(!stopped)apply(d);}});}catch(Exception e){android.util.Log.w("MATDASH","toggle error",e);}}});}
 // One window, one state model, one polling scheduler. The Canvas owns all
 // passive tiles/JPEGs; a real Android Button owns the interactive tile.
 final class HybridLayout extends FrameLayout {
   final Button light; final Button[] cameras=new Button[5]; Button back;
   HybridLayout(){super(Panel.this);
     canvas=new Dashboard();
     addView(canvas,new FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT,LayoutParams.MATCH_PARENT));
     light=new Button(Panel.this);light.setAllCaps(false);light.setGravity(Gravity.CENTER);
     light.setPadding(0,0,0,0);light.setMinWidth(0);light.setMinHeight(0);
     light.setTextColor(WHITE);light.setTextSize(18);light.setText(labels[0]);
     android.graphics.drawable.StateListDrawable bg=new android.graphics.drawable.StateListDrawable();
     bg.addState(new int[]{android.R.attr.state_pressed},new android.graphics.drawable.ColorDrawable(0xff355c80));
     bg.addState(new int[]{},new android.graphics.drawable.ColorDrawable(BLUE));light.setBackground(bg);
     light.setOnClickListener(new View.OnClickListener(){public void onClick(View v){
       android.util.Log.i("MATDASH","HYBRID_CLICK "+query);action();
     }});
     tile[0]=light;addView(light,new FrameLayout.LayoutParams(LayoutParams.WRAP_CONTENT,LayoutParams.WRAP_CONTENT));
     if(isIntegrated()){
       for(int i=0;i<5;i++){final int id=i;Button b=new Button(Panel.this);
         b.setContentDescription("Open camera "+(i+1));b.setBackgroundColor(Color.TRANSPARENT);b.setPadding(0,0,0,0);
         b.setOnClickListener(v->openLive(id));cameras[i]=b;addView(b,new FrameLayout.LayoutParams(0,0));}
       back=new Button(Panel.this);back.setText("Back to cameras");back.setAllCaps(false);
       back.setOnClickListener(v->closeLive());back.setVisibility(View.GONE);addView(back,new FrameLayout.LayoutParams(0,0));
     }
   }
   void showPlayer(LivePlayer p){for(Button b:cameras)b.setVisibility(View.GONE);addView(p.view,new FrameLayout.LayoutParams(0,0));back.setVisibility(View.VISIBLE);back.bringToFront();requestLayout();}
   void hidePlayer(LivePlayer p){removeView(p.view);back.setVisibility(View.GONE);for(Button b:cameras)b.setVisibility(View.VISIBLE);requestLayout();}
   void measureExact(View v,int w,int h){v.measure(View.MeasureSpec.makeMeasureSpec(w,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(h,View.MeasureSpec.EXACTLY));}
   @Override protected void onMeasure(int ws,int hs){
     super.onMeasure(ws,hs);
     int w=getMeasuredWidth(),height=getMeasuredHeight();
     canvas.measure(View.MeasureSpec.makeMeasureSpec(w,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(height,View.MeasureSpec.EXACTLY));
     light.measure(View.MeasureSpec.makeMeasureSpec(Math.round(296*w/1280f),View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(Math.round(84*height/800f),View.MeasureSpec.EXACTLY));
     if(isIntegrated()){for(Button b:cameras)measureExact(b,Math.round(240*w/1280f),Math.round(240*height/800f));
       measureExact(back,Math.round(240*w/1280f),Math.round(75*height/800f));
       if(player!=null)measureExact(player.view,Math.round(640*w/1280f),Math.round(360*height/800f));}
   }
   @Override protected void onLayout(boolean changed,int l,int t,int r,int b){
     int w=r-l,height=b-t;canvas.layout(0,0,w,height);
     int x=Math.round(16*w/1280f),y=Math.round(80*height/800f);
     light.layout(x,y,x+light.getMeasuredWidth(),y+light.getMeasuredHeight());
     if(isIntegrated()){for(int i=0;i<5;i++)layoutAt(cameras[i],16+i*250,400,w,height);
       layoutAt(back,1000,680,w,height);if(player!=null)layoutAt(player.view,320,380,w,height);}
   }
   void layoutAt(View v,int x,int y,int w,int h){int l=Math.round(x*w/1280f),t=Math.round(y*h/800f);v.layout(l,t,l+v.getMeasuredWidth(),t+v.getMeasuredHeight());}
 }
 void openLive(int camera){
   if(stopped||player!=null||rtspBase==null||!rtspBase.matches("rtsp://[0-9.]+:[0-9]+"))return;
   liveActive=true;final int id=++liveSeq;final String token=query+" cycle="+id;
   String cpuBase=getIntent().getStringExtra("rtsp_cpu");
   if(cpuBase==null||!cpuBase.matches("rtsp://[0-9.]+:[0-9]+"))cpuBase=rtspBase;
   player=new LivePlayer(this,rtspBase+"/cam"+camera,cpuBase+"/cam"+camera,token,getIntent().getStringExtra("decoder_test"),getIntent().getIntExtra("fixture_width",0),getIntent().getIntExtra("fixture_height",0),getIntent().getBooleanExtra("hardware_surface",false),getIntent().getBooleanExtra("isolated_codec",false),p->{
     if(player!=p)return;
     if(!stopped){((HybridLayout)root).hidePlayer(p);player=null;liveActive=false;nextJpeg=0;canvas.invalidate();android.util.Log.i("MATLIVE","GRID "+token);}
   });
   ((HybridLayout)root).showPlayer(player);
   player.start();
   canvas.invalidate();
 }
 void closeLive(){if(player!=null)player.requestStop();}
 @Override public void onBackPressed(){if(player!=null){closeLive();return;}super.onBackPressed();}
 final class Dashboard extends View {final Paint p=new Paint(3);Dashboard(){super(Panel.this);}
   void box(Canvas c,String s,float x,float y,float w,float ht){p.setColor(BLUE);c.drawRect(x,y,x+w,y+ht,p);p.setColor(WHITE);p.setTextSize(24);p.setTextAlign(Paint.Align.CENTER);c.drawText(s,x+w/2,y+ht/2+8,p);}
   @Override protected void onDraw(Canvas c){super.onDraw(c);c.save();c.scale(getWidth()/1280f,getHeight()/800f);c.drawColor(BG);box(c,"MAT Dashboard LAB",16,12,1248,48);
   for(int i=0;i<12;i++){if(isHybrid()&&i==0)continue;box(c,labels[i],16+(i%4)*312,80+(i/4)*100,296,84);}
   if(!liveActive)for(int i=0;i<5;i++){float x=16+i*250;box(c,"Camera "+(i+1),x,400,240,240);if(images[i]!=null)c.drawBitmap(images[i],null,new RectF(x,400,x+240,640),p);}
   if(!liveActive)box(c,"Five cameras • JPEG every 15 s",16,668,1248,60);c.restore();
   if(pendingJpeg>=0){final int id=pendingJpeg;pendingJpeg=-1;if(isHybrid())android.util.Log.i("MATDASH","HYBRID_JPEG "+query+" seq="+id);post(new Runnable(){public void run(){mark("jpeg_drawn",id);}});}
   if(pending>=0){final int id=pending;pending=-1;if(isHybrid())android.util.Log.i("MATDASH","HYBRID_DRAW "+query+" seq="+id);post(new Runnable(){public void run(){mark("render",id);}});}
   }
   @Override public boolean onTouchEvent(android.view.MotionEvent e){if(isHybrid())return false;if(e.getAction()==MotionEvent.ACTION_UP){float x=e.getX()*1280/getWidth(),y=e.getY()*800/getHeight();if(x>=16&&x<=312&&y>=80&&y<=164)action();}return true;}
 }
 @Override public boolean dispatchTouchEvent(MotionEvent e){if(e.getAction()==MotionEvent.ACTION_UP)android.util.Log.i("MATDASH","touch_up x="+e.getX()+" y="+e.getY());return super.dispatchTouchEvent(e);}
 @Override protected void onDestroy(){stopped=true;if(player!=null)player.requestStop();h.removeCallbacksAndMessages(null);if(web!=null){web.stopLoading();web.destroy();}if(gecko!=null)try{gecko.getClass().getMethod("stop").invoke(gecko);}catch(Exception ignored){}io.shutdownNow();super.onDestroy();}
}



