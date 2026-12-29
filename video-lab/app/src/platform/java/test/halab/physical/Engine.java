package test.halab.physical;
import android.content.Context;import android.media.MediaPlayer;import android.view.*;import android.media.MediaCodecList;import android.media.MediaCodecInfo;
class Engine{
 interface Callback{void error(String e);void info(String k,String v);}
 MediaPlayer p;Surface s;
 Engine(Context c){}
 void start(String url,TextureView t,Callback cb)throws Exception{
  for(int i=0;i<MediaCodecList.getCodecCount();i++){MediaCodecInfo x=MediaCodecList.getCodecInfoAt(i);if(!x.isEncoder())for(String type:x.getSupportedTypes())if(type.equalsIgnoreCase("video/avc"))cb.info("available_decoder_NOT_SELECTED",x.getName());}
  s=new Surface(t.getSurfaceTexture());p=new MediaPlayer();p.setSurface(s);p.setAudioStreamType(android.media.AudioManager.STREAM_MUSIC);p.setVolume(0,0);
  p.setOnErrorListener((mp,w,e)->{cb.error(w+":"+e);return true;});p.setOnPreparedListener(mp->mp.start());p.setOnCompletionListener(mp->cb.error("unexpected_eos"));p.setDataSource(url);p.prepareAsync();
 }
 boolean stop(){if(p!=null){p.release();p=null;}if(s!=null){s.release();s=null;}return true;}
}
