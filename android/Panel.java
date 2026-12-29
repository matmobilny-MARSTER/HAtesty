package test.halab.panel;
import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.webkit.*;
public class Panel extends Activity {
    private WebView web;
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        web=new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setMediaPlaybackRequiresUserGesture(false);
        web.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onConsoleMessage(ConsoleMessage m){
                Log.i("HALAB",m.message()); return true;
            }
        });
        setContentView(web);
        web.loadUrl("http://10.0.2.2:8765/");
    }
    @Override protected void onDestroy(){ if(web!=null){web.stopLoading();web.destroy();} super.onDestroy(); }
}