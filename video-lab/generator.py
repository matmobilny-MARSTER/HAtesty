#!/usr/bin/env python3
"""Synthetic local-only camera rig. No real credentials or Home Assistant."""
import argparse, ipaddress, json, pathlib, signal, subprocess, threading, time, urllib.request, tempfile, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
p=argparse.ArgumentParser()
p.add_argument('--bind',required=True,help='Laptop LAN IPv4, e.g. 192.168.137.1')
p.add_argument('--ffmpeg',default='ffmpeg');p.add_argument('--mediamtx',default='mediamtx')
p.add_argument('--size',default='640x360',choices=['320x240','640x360','640x480','704x576','1280x720','1920x1080'])
p.add_argument('--fps',type=int,default=15,choices=[5,10,15,20,25]);p.add_argument('--bitrate',default='512k',choices=['128k','256k','512k','1024k','2048k','4096k'])
p.add_argument('--clock',action='store_true',help='Overlay UTC timecode for separate framebuffer latency run')
p.add_argument('--profile',default='baseline',choices=['baseline','main','high']);p.add_argument('--rtsp-port',type=int,default=8554);p.add_argument('--http-port',type=int,default=8766);p.add_argument('--api-port',type=int,default=9997)
a=p.parse_args();ip=ipaddress.ip_address(a.bind)
if ip.version!=4 or not (ip.is_loopback or ip in ipaddress.ip_network('10.0.0.0/8') or ip in ipaddress.ip_network('172.16.0.0/12') or ip in ipaddress.ip_network('192.168.0.0/16')):p.error('private LAN IPv4 only')
workers=[];cache={};lock=threading.Lock();quit=threading.Event()
def terminate(sig,frame): raise KeyboardInterrupt
signal.signal(signal.SIGTERM,terminate)
def launch(cmd):
 x=subprocess.Popen(cmd);workers.append(x);return x
def snap():
 while not quit.is_set():
  for i in range(1,6):
   try:
    jpg=subprocess.check_output([a.ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x180:rate=1','-vf',f'hue=h={i*35+int(time.time())%360}','-frames:v','1','-threads','1','-f','image2pipe','-c:v','mjpeg','pipe:1'],timeout=8)
    with lock:cache[i]=jpg
   except Exception as e: print('JPEG',i,type(e).__name__,flush=True)
  quit.wait(15)
class HTTP(BaseHTTPRequestHandler):
 def do_GET(self):
  path=urlsplit(self.path).path
  if path=='/status':
   try:
    with urllib.request.urlopen(f'http://127.0.0.1:{a.api_port}/v3/paths/list',timeout=3) as r: data=json.load(r)
    counts={x['name']:len(x.get('readers') or []) for x in data.get('items',[])}
    body=json.dumps({'kind':'synthetic_source','counts':counts,'total':sum(counts.values()),'time_ms':int(time.time()*1000)}).encode();typ='application/json'
   except Exception:self.send_error(503);return
  elif path.startswith('/cam') and path.endswith('.jpg') and path[4:-4] in ['1','2','3','4','5']:
   with lock:body=cache.get(int(path[4:-4]))
   if not body:self.send_error(503);return
   typ='image/jpeg'
  else:self.send_error(404);return
  self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
with tempfile.TemporaryDirectory(prefix='mat-video-') as td:
 conf=pathlib.Path(td)/'mediamtx.yml'
 conf.write_text(f'api: yes\napiAddress: 127.0.0.1:{a.api_port}\nrtspAddress: {a.bind}:{a.rtsp_port}\nrtspTransports: [tcp]\nrtmp: no\nhls: no\nwebrtc: no\nsrt: no\npaths:\n  all_others:\n')
 server=None
 try:
  launch([a.mediamtx,str(conf)]);time.sleep(2)
  for i in range(1,6):
   # Real-time encoded H.264 synthetic fixtures; no audio, GOP=1s, no B frames.
   vf=f'hue=h={i*35}'
   if a.clock: vf+=r",drawtext=text='%{gmtime\:%H%M%S.%3N}':x=10:y=10:fontsize=30:fontcolor=white:box=1:boxcolor=black"
   launch([a.ffmpeg,'-hide_banner','-loglevel','warning','-re','-f','lavfi','-i',f'testsrc2=size={a.size}:rate={a.fps}','-vf',vf,'-an','-threads','2','-c:v','libx264','-preset','ultrafast','-tune','zerolatency','-profile:v',a.profile,'-pix_fmt','yuv420p','-b:v',a.bitrate,'-minrate',a.bitrate,'-maxrate',a.bitrate,'-bufsize',a.bitrate,'-g',str(a.fps),'-bf','0','-x264-params','scenecut=0:nal-hrd=cbr','-f','rtsp','-rtsp_transport','tcp',f'rtsp://{a.bind}:{a.rtsp_port}/cam{i}'])
  threading.Thread(target=snap,daemon=True).start()
  server=ThreadingHTTPServer((a.bind,a.http_port),HTTP);server.timeout=1
  print(f'HTTP http://{a.bind}:{a.http_port} RTSP rtsp://{a.bind}:{a.rtsp_port}/cam1',flush=True)
  while all(x.poll() is None for x in workers):server.handle_request()
  raise RuntimeError('source process exited')
 except KeyboardInterrupt:pass
 finally:
  quit.set()
  if server:server.server_close()
  for x in reversed(workers):
   if x.poll() is None:x.terminate()
  for x in workers:
   try:x.wait(timeout=5)
   except subprocess.TimeoutExpired:x.kill()
