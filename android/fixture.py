from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
import os,subprocess
root=Path(".lab-fixture");root.mkdir(exist_ok=True)
subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","testsrc2=size=640x360:rate=15","-t","12","-c:v","libx264","-profile:v","baseline","-pix_fmt","yuv420p","-movflags","+faststart",str(root/"sample.mp4")],check=True)
subprocess.run(["ffmpeg","-v","error","-y","-i",str(root/"sample.mp4"),"-frames:v","1",str(root/"cam.jpg")],check=True)
(root/"index.html").write_text("""<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{background:#121820;color:white;font:20px sans-serif}img{width:24%;height:auto}video{width:95%;height:90vh}</style><button id="open">Live H264</button><div id="grid"><img><img><img><img></div><div id="live"></div><script>
var rounds=0,loaded=0,timer,opened=false;
function refresh(){loaded=0;var imgs=document.getElementsByTagName('img');for(var i=0;i<imgs.length;i++){imgs[i].onload=function(){loaded++;if(loaded===4){rounds++;console.log('LAB_JPEG_ROUND '+rounds);if(rounds===2){console.log('LAB_JPEG_PASS');clearInterval(timer);document.getElementById('open').click();}}};imgs[i].onerror=function(){console.log('LAB_JPEG_ERROR');};imgs[i].src='cam.jpg?slot='+i+'&t='+Date.now();}}
document.getElementById('open').onclick=function(){if(opened)return;opened=true;document.getElementById('grid').style.display='none';var v=document.createElement('video');v.muted=true;v.autoplay=true;v.controls=true;var t=Date.now();console.log('LAB_H264_START '+t);v.onerror=function(){console.log('LAB_H264_ERROR '+(v.error?v.error.code:0));};v.onplaying=function(){console.log('LAB_H264_PLAYING_MS '+(Date.now()-t));};v.ontimeupdate=function(){if(v.currentTime>=2){console.log('LAB_H264_PASS');v.pause();v.removeAttribute('src');v.load();v.parentNode.removeChild(v);document.getElementById('grid').style.display='block';console.log('LAB_RELEASE_DOM '+document.getElementsByTagName('video').length);}};document.getElementById('live').appendChild(v);v.src='sample.mp4';v.play();};
refresh();timer=setInterval(refresh,15000);
</script>""")
os.chdir(root)
ThreadingHTTPServer(("127.0.0.1",8765),SimpleHTTPRequestHandler).serve_forever()
