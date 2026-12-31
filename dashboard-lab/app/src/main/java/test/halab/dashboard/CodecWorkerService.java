package test.halab.dashboard;

import android.app.Service;
import android.content.Intent;
import android.media.MediaCodec;
import android.media.MediaFormat;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Message;
import android.os.Messenger;
import android.os.RemoteException;
import android.os.SystemClock;
import android.util.Log;
import android.view.Surface;
import java.nio.ByteBuffer;

/** Opt-in lab candidate: vendor MediaCodec and its JNI reader live in :video.
 * Surface is parcelled from the UI; the UI retains the original holder.
 * CPU fallback remains independently owned by the UI worker. */
public final class CodecWorkerService extends Service {
    static final int START=1, STOP=2, FRAME=3, DONE=4;
    private volatile boolean stop;
    private Thread worker;
    private final Messenger inbound=new Messenger(new Handler(){
        @Override public void handleMessage(Message m){
            if(m.what==STOP){stop=true;return;}
            if(m.what!=START||m.replyTo==null)return;
            if(worker!=null&&worker.isAlive()){reply(m.replyTo,DONE,false,false,"worker_busy");return;}
            Bundle b=m.getData();b.setClassLoader(Surface.class.getClassLoader());
            final Surface surface=b.getParcelable("surface");
            final Messenger client=m.replyTo;
            stop=false;
            worker=new Thread(()->decode(b,surface,client),"isolated-codec");
            worker.start();
        }
    });
    @Override public IBinder onBind(Intent intent){return inbound.getBinder();}
    @Override public boolean onUnbind(Intent intent){stop=true;return false;}
    @Override public void onDestroy(){stop=true;super.onDestroy();}
    private void reply(Messenger client,int what,boolean ok,boolean clean,String error){
        Message msg=Message.obtain(null,what);
        Bundle data=new Bundle();data.putBoolean("ok",ok);data.putBoolean("clean",clean);data.putString("error",error);
        msg.setData(data);
        try{client.send(msg);}catch(RemoteException e){stop=true;}
    }
    private void decode(Bundle b,Surface surface,Messenger client){
        long ctx=0;MediaCodec codec=null;boolean started=false,clean=true,ok=false;
        String t=b.getString("token"),error="none";
        try{
            System.loadLibrary("halabdemux");
            if(surface==null||!surface.isValid())throw new IllegalStateException("surface_invalid");
            ctx=LivePlayer.openRtsp(b.getString("url"));if(ctx==0)throw new IllegalStateException("rtsp_open");
            int w=LivePlayer.widthRtsp(ctx),h=LivePlayer.heightRtsp(ctx);
            int ew=b.getInt("width"),eh=b.getInt("height");
            if(w<=0||h<=0||w>1920||h>1080||(ew>0&&eh>0&&(ew!=w||eh!=h)))throw new IllegalStateException("unknown_or_mismatched_dimensions");
            int requested=w*h<=640*360?262144:w*h<=1280*720?524288:1048576;
            Log.i("MATLIVE","INPUT_SIZE "+t+" width="+w+" height="+h+" requested="+requested);
            MediaFormat f=MediaFormat.createVideoFormat("video/avc",w,h);
            f.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,requested);
            byte[] csd=LivePlayer.configRtsp(ctx);if(csd!=null&&csd.length>0)f.setByteBuffer("csd-0",ByteBuffer.wrap(csd));
            if(stop){ok=true;return;}
            codec=MediaCodec.createByCodecName(b.getString("codec"));
            codec.configure(f,surface,null,0);codec.start();started=true;
            ByteBuffer[] inputs=codec.getInputBuffers();MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
            long last=SystemClock.elapsedRealtime();int frames=0;boolean cap=false;
            while(!stop){
                if(frames>=5&&b.getBoolean("inject_process")){Log.w("MATLIVE","INJECT_PROCESS_DEATH "+t);android.os.Process.killProcess(android.os.Process.myPid());return;}
                if(frames>=4&&b.getBoolean("inject"))throw new IllegalStateException("injected_mediacodec_fault");
                if(SystemClock.elapsedRealtime()-last>8000)throw new IllegalStateException("submission_timeout");
                int index=codec.dequeueInputBuffer(10000);
                if(index>=0){
                    ByteBuffer buf=inputs[index];buf.clear();
                    if(!buf.isDirect())throw new IllegalStateException("direct_buffer");
                    if(!cap){Log.i("MATLIVE","INPUT_CAPACITY "+t+" actual="+buf.capacity());cap=true;}
                    int len=LivePlayer.readRtspInto(ctx,buf);
                    if(len<=0){if(stop)break;throw new IllegalStateException(len==-4?"stream_change_before_submit":"packet_read_"+len);}
                    codec.queueInputBuffer(index,0,len,Math.max(0,LivePlayer.ptsRtsp(ctx)),0);
                }
                int out=codec.dequeueOutputBuffer(info,10000);
                if(out>=0){
                    boolean render=info.size>0;codec.releaseOutputBuffer(out,render);
                    if(render){frames++;last=SystemClock.elapsedRealtime();reply(client,FRAME,true,true,"");}
                }else if(out==MediaCodec.INFO_OUTPUT_FORMAT_CHANGED){
                    MediaFormat o=codec.getOutputFormat();
                    int ow=o.getInteger(MediaFormat.KEY_WIDTH),oh=o.getInteger(MediaFormat.KEY_HEIGHT);
                    if(o.containsKey("crop-left")&&o.containsKey("crop-right"))ow=o.getInteger("crop-right")-o.getInteger("crop-left")+1;
                    if(o.containsKey("crop-top")&&o.containsKey("crop-bottom"))oh=o.getInteger("crop-bottom")-o.getInteger("crop-top")+1;
                    Log.i("MATLIVE","OUTPUT_SIZE "+t+" width="+ow+" height="+oh);
                    if(ow!=w||oh!=h)throw new IllegalStateException("output_geometry_mismatch");
                }
            }
            ok=true;
        }catch(Throwable e){error=e.getClass().getSimpleName()+":"+String.valueOf(e.getMessage());Log.e("MATLIVE","ISOLATED_ERROR "+t,e);}
        finally{
            if(codec!=null){
                try{Log.i("MATLIVE","CODEC_STOP_BEGIN "+t);if(started)codec.stop();Log.i("MATLIVE","CODEC_STOP_END "+t);}catch(Throwable e){clean=false;}
                try{Log.i("MATLIVE","CODEC_RELEASE_BEGIN "+t);codec.release();Log.i("MATLIVE","CODEC_RELEASE_END "+t);}catch(Throwable e){clean=false;}
            }
            if(ctx!=0)try{Log.i("MATLIVE","RTSP_CLOSE_BEGIN "+t);LivePlayer.closeRtsp(ctx);Log.i("MATLIVE","RTSP_CLOSE_END "+t);}catch(Throwable e){clean=false;}
            if(surface!=null)surface.release();
            reply(client,DONE,ok,clean,error);
        }
    }
}
