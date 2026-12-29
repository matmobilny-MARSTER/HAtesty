package test.halab.gecko;
import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import org.mozilla.geckoview.GeckoRuntime;
import org.mozilla.geckoview.GeckoRuntimeSettings;
import org.mozilla.geckoview.GeckoSession;
import org.mozilla.geckoview.GeckoSessionSettings;
import org.mozilla.geckoview.GeckoView;

public class Panel extends Activity {
    private static GeckoRuntime runtime;
    private GeckoSession session;
    private GeckoView view;
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        view=new GeckoView(this);
        setContentView(view);
        try {
            if(runtime==null) runtime=GeckoRuntime.create(getApplicationContext(),
                new GeckoRuntimeSettings.Builder().consoleOutput(true).build());
            session=new GeckoSession(new GeckoSessionSettings.Builder()
                .suspendMediaWhenInactive(true).build());
            session.getSettings().setUseTrackingProtection(false);
            session.open(runtime);
            view.setSession(session);
            String profile=getIntent().getStringExtra("profile");
            if("l200".equals(profile)||"l100".equals(profile))
                session.loadUri("http://10.0.2.2:8766/?profile="+profile);
            else {
                if(!"g200".equals(profile)&&!"g100".equals(profile)) profile="g200";
                session.loadUri("http://10.0.2.2:8765/gecko.html?profile="+profile);
            }
            Log.i("HALAB","LAB_GECKO_SESSION_OPEN "+profile);
        } catch(Throwable ex) {
            Log.e("HALAB","LAB_GECKO_START_ERROR",ex);
            finish();
        }
    }
    @Override protected void onStart(){super.onStart();if(session!=null&&session.isOpen())session.setActive(true);}
    @Override protected void onStop(){if(session!=null&&session.isOpen())session.setActive(false);super.onStop();}
    @Override protected void onDestroy(){if(session!=null&&session.isOpen()) session.close();super.onDestroy();}
}