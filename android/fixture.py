from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
import os,subprocess,re
from urllib.parse import urlparse,parse_qs
root=Path(".lab-fixture");root.mkdir(exist_ok=True)
subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","testsrc2=size=640x360:rate=15","-t","12","-c:v","libx264","-profile:v","baseline","-pix_fmt","yuv420p","-movflags","+faststart",str(root/"sample.mp4")],check=True)
subprocess.run(["ffmpeg","-v","error","-y","-i",str(root/"sample.mp4"),"-frames:v","1",str(root/"cam.jpg")],check=True)
(root/"index.html").write_text("""<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{background:#121820;color:white;font:20px sans-serif}img{width:24%;height:auto}video{width:95%;height:90vh}</style><button id="open">Live H264</button><div id="grid"><img><img><img><img></div><div id="live"></div><script>
var rounds=0,loaded=0,timer,opened=false;
window.onerror=function(m){console.log('LAB_JS_ERROR '+m);};
console.log('LAB_CAPS MSE='+!!window.MediaSource+' WebRTC='+!!(window.RTCPeerConnection||window.webkitRTCPeerConnection));
function refresh(){loaded=0;var imgs=document.getElementsByTagName('img');for(var i=0;i<imgs.length;i++){imgs[i].onload=function(){loaded++;if(loaded===4){rounds++;console.log('LAB_JPEG_ROUND '+rounds);if(rounds===2){console.log('LAB_JPEG_PASS');clearInterval(timer);document.getElementById('open').click();}}};imgs[i].onerror=function(){console.log('LAB_JPEG_ERROR');};(function(img,slot){setTimeout(function(){img.src='cam.jpg?slot='+slot+'&t='+Date.now();},slot*750);})(imgs[i],i);}}
document.getElementById('open').onclick=function(){if(opened)return;opened=true;document.getElementById('grid').style.display='none';var v=document.createElement('video');v.muted=true;v.autoplay=true;v.controls=true;var t=Date.now();console.log('LAB_H264_START '+t);v.onerror=function(){console.log('LAB_H264_ERROR '+(v.error?v.error.code:0));};v.onplaying=function(){console.log('LAB_H264_PLAYING_MS '+(Date.now()-t));};v.ontimeupdate=function(){if(v.currentTime>=2){v.ontimeupdate=null;console.log('LAB_H264_PASS');v.pause();v.removeAttribute('src');v.load();v.parentNode.removeChild(v);document.getElementById('grid').style.display='block';console.log('LAB_RELEASE_DOM '+document.getElementsByTagName('video').length);}};document.getElementById('live').appendChild(v);v.src='sample.mp4';v.play();};
refresh();timer=setInterval(refresh,15000);
</script>""")
(root/"gecko.html").write_text("<!doctype html><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><style>body{margin:0;background:#121820;color:white;font:20px sans-serif}#open{position:absolute;top:0;left:0;width:240px;height:64px}#grid{padding-top:72px}img{width:19%;height:auto}video{width:100%;height:100vh}</style><button id=\"open\" disabled>Live H264</button><div id=\"grid\"><img><img><img><img><img></div><div id=\"live\"></div><script>\nvar profile=location.search.indexOf('g100')>=0?'g100':'g200',reports=[],rounds=0,loaded=0,timer,opened=false;\nfunction log(m){console.log(m);var img=new Image();reports.push(img);img.src='/report?profile='+profile+'&message='+encodeURIComponent(m)+'&t='+Date.now();}\nwindow.onerror=function(m){log('LAB_JS_ERROR '+m);};\nvar caps=document.createElement('video');log('LAB_CAPS MSE='+!!window.MediaSource+' WebRTC='+!!(window.RTCPeerConnection||window.mozRTCPeerConnection)+' MSE_H264='+(!!window.MediaSource&&MediaSource.isTypeSupported('video/mp4; codecs=\"avc1.42E01E\"'))+' H264='+caps.canPlayType('video/mp4; codecs=\"avc1.42E01E\"'));\nfunction refresh(){loaded=0;var imgs=document.getElementById('grid').getElementsByTagName('img');for(var i=0;i<imgs.length;i++){imgs[i].onload=function(){loaded++;if(loaded===5){rounds++;log('LAB_JPEG_ROUND '+rounds);if(rounds===2){clearInterval(timer);log('LAB_JPEG_PASS');document.getElementById('open').disabled=false;}}};imgs[i].onerror=function(){log('LAB_JPEG_ERROR');};(function(img,slot){setTimeout(function(){img.src='cam.jpg?slot='+slot+'&t='+Date.now();},slot*750);})(imgs[i],i);}}\ndocument.getElementById('open').onclick=function(){if(opened)return;opened=true;clearInterval(timer);document.getElementById('open').style.display='none';document.getElementById('grid').style.display='none';var v=document.createElement('video');v.muted=true;v.autoplay=true;v.controls=true;var t=Date.now(),done=false,first=false;\nfunction release(result){if(done)return;done=true;clearTimeout(deadline);log(result);var start=Date.now();v.pause();v.removeAttribute('src');v.load();v.parentNode.removeChild(v);document.getElementById('grid').style.display='block';log('LAB_RELEASE_DOM '+document.getElementsByTagName('video').length+' ms='+ (Date.now()-start));}\nv.onerror=function(){release('LAB_H264_ERROR '+(v.error?v.error.code:0));};v.onplaying=function(){if(!first){first=true;log('LAB_H264_PLAYING_MS '+(Date.now()-t));}};v.ontimeupdate=function(){if(v.currentTime>=5){var n=v.getVideoPlaybackQuality?v.getVideoPlaybackQuality():null;if(n)log('LAB_FRAMES total='+n.totalVideoFrames+' dropped='+n.droppedVideoFrames+' media_s='+v.currentTime);release('LAB_H264_PASS');}};var deadline=setTimeout(function(){release('LAB_H264_TIMEOUT');},20000);document.getElementById('live').appendChild(v);v.src='sample.mp4';var p=v.play();if(p&&p.catch)p.catch(function(e){release('LAB_H264_PLAY_REJECT '+e.name);});log('LAB_H264_START');};\nrefresh();timer=setInterval(refresh,15000);\n</script>")
os.chdir(root)
class FixtureHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        u=urlparse(self.path)
        if u.path=="/report":
            q=parse_qs(u.query)
            profile=q.get("profile",[""])[0]
            message=q.get("message",[""])[0]
            if profile in ("g200","g100") and re.fullmatch(r"LAB_[A-Za-z0-9_ =.:+/-]{1,200}",message):
                print("GECKO_REPORT",profile,message,flush=True)
            self.send_response(204);self.end_headers();return
        super().do_GET()
    def send_head(self):
        if self.path.split("?",1)[0] != "/sample.mp4":
            return super().send_head()
        stream=open("sample.mp4","rb")
        size=os.fstat(stream.fileno()).st_size
        r=self.headers.get("Range")
        start,end=0,size-1
        if r:
            m=re.fullmatch(r"bytes=(\d*)-(\d*)",r)
            if not m or not any(m.groups()):
                stream.close(); self.send_error(416); return None
            if m[1]:
                start=int(m[1]); end=min(int(m[2]),size-1) if m[2] else size-1
            else:
                start=max(0,size-int(m[2]))
            if start>end or start>=size:
                stream.close(); self.send_response(416); self.send_header("Content-Range",f"bytes */{size}"); self.end_headers(); return None
        self.send_response(206 if r else 200)
        self.send_header("Content-Type","video/mp4")
        self.send_header("Accept-Ranges","bytes")
        self.send_header("Content-Length",str(end-start+1))
        if r: self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
        self.end_headers()
        stream.seek(start)
        self.remaining=end-start+1
        return stream
    def copyfile(self,source,output):
        if self.path.split("?",1)[0] != "/sample.mp4":
            return super().copyfile(source,output)
        while self.remaining:
            part=source.read(min(65536,self.remaining))
            if not part: break
            output.write(part); self.remaining-=len(part)
ThreadingHTTPServer(("127.0.0.1",8765),FixtureHandler).serve_forever()
