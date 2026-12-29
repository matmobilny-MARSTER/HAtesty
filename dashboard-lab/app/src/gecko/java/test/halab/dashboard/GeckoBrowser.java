package test.halab.dashboard;
import android.app.Activity;
import org.mozilla.geckoview.*;
public final class GeckoBrowser {
 private static GeckoRuntime runtime;
 private GeckoSession session;
 public void start(Activity a,String url){
   GeckoView view=new GeckoView(a);view.setFocusable(true);view.setFocusableInTouchMode(true);a.setContentView(view);
   if(runtime==null)runtime=GeckoRuntime.create(a.getApplicationContext(),new GeckoRuntimeSettings.Builder().consoleOutput(true).build());
   session=new GeckoSession(new GeckoSessionSettings.Builder().suspendMediaWhenInactive(true).build());
   session.open(runtime);view.setSession(session);session.setActive(true);view.requestFocus();session.loadUri(url);
 }
 public void stop(){if(session!=null&&session.isOpen()){session.setActive(false);session.close();}}
}
