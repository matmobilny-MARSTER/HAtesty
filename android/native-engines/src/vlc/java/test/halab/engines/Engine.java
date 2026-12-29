package test.halab.engines;
import android.view.Surface;
import org.videolan.libvlc.LibVLC;
import org.videolan.libvlc.Media;
import org.videolan.libvlc.MediaPlayer;
import java.util.ArrayList;
class Engine {
    LibVLC vlc; MediaPlayer player;
    Engine(Panel p, Surface s, String url) {
        try {
            ArrayList<String> opts=new ArrayList<>(); opts.add("--network-caching=300"); opts.add("--rtsp-tcp");
            vlc=new LibVLC(p,opts); player=new MediaPlayer(vlc);
            player.getVLCVout().setVideoSurface(s,null); player.getVLCVout().attachViews(); player.getVLCVout().setWindowSize(1280,800);
            Media m=new Media(vlc,android.net.Uri.parse(url));
            m.setHWDecoderEnabled(true,false);
            m.addOption(":no-audio");
            player.setMedia(m); m.release(); player.play();
        } catch(RuntimeException e) { close(); throw e; }
    }
    void close() {
        if(player!=null){try{player.stop();}finally{try{player.getVLCVout().detachViews();}finally{player.release();player=null;}}}
        if(vlc!=null){vlc.release();vlc=null;}
    }
}