package test.halab.physical;
import android.content.Context;import android.net.Uri;import android.view.TextureView;
import org.videolan.libvlc.*;import java.util.ArrayList;
class Engine{
 interface Callback{void error(String e);void info(String k,String v);}
 LibVLC lib;MediaPlayer p;Media m;Context context;android.view.Surface surface;
 Engine(Context c){context=c;}
 void start(String url,TextureView t,Callback cb){
  ArrayList<String> opts=new ArrayList<>();opts.add("--network-caching=300");opts.add("--rtsp-tcp");opts.add("-vv");
  lib=new LibVLC(context,opts);p=new MediaPlayer(lib);surface=new android.view.Surface(t.getSurfaceTexture());p.getVLCVout().setVideoSurface(surface,null);p.getVLCVout().attachViews();
  p.setEventListener(e->{if(e.type==MediaPlayer.Event.EncounteredError||e.type==MediaPlayer.Event.EndReached)cb.error("vlc:"+e.type);});
  m=new Media(lib,Uri.parse(url));m.setHWDecoderEnabled(true,false);m.addOption(":no-audio");p.setMedia(m);cb.info("hardware_requested_NOT_VERIFIED","true");p.play();
 }
 boolean stop(){if(p!=null){p.stop();p.getVLCVout().detachViews();p.release();p=null;}if(m!=null){m.release();m=null;}if(lib!=null){lib.release();lib=null;}if(surface!=null){surface.release();surface=null;}return true;}
}
