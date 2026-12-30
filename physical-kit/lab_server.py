#!/usr/bin/env python3
"""Private LAN synthetic fixture. No actual Home Assistant or camera data."""
import argparse, io, ipaddress, json, pathlib, signal, subprocess, threading, time, tempfile, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
ROOT=pathlib.Path(__file__).resolve().parent
SIZES={'360':(640,360),'720':(1280,720),'1080':(1920,1080)}
p=argparse.ArgumentParser()
p.add_argument('--bind',required=True);p.add_argument('--ffmpeg',required=True);p.add_argument('--mediamtx',required=True)
p.add_argument('--profile',choices=SIZES,default='360');p.add_argument('--stop-file',required=True);p.add_argument('--out',required=True)
a=p.parse_args();ip=ipaddress.ip_address(a.bind)
if ip.version!=4 or not any(ip in ipaddress.ip_network(n) for n in ('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12','127.0.0.0/8')):p.error('private IPv4 only')
OUT=pathlib.Path(a.out);OUT.mkdir(parents=True,exist_ok=True)
LOCK=threading.Lock();CASES={};START=time.monotonic();workers=[];files=[];apis=[9997]+([9998] if a.profile!='360' else [])
def launch(cmd,name):
 f=open(OUT/(name+'.log'),'wb');files.append(f);x=subprocess.Popen(cmd,stdout=f,stderr=subprocess.STDOUT);workers.append(x);return x
def readers():
 result={}
 for idx,api in enumerate(apis):
  with urllib.request.urlopen(f'http://127.0.0.1:{api}/v3/paths/list',timeout=2) as r:d=json.load(r)
  label='main' if idx==0 else 'cpu'
  for x in d.get('items',[]):result[label+'/'+x['name']]=len(x.get('readers') or [])
 return {'counts':result,'total':sum(result.values()),'profile':a.profile}
def case(run):return CASES.setdefault(run,{'seq':0,'state':0,'events':[]})
def record(c,kind,**kw):c['events'].append(dict(kind=kind,t=time.monotonic(),**kw))
def model(c):
 tick=int(time.monotonic()-START)
 return dict(seq=c['seq'],state=c['state'],tiles=['Light: '+('ON' if c['state'] else 'OFF'),'Gate: closed','Door: closed','Alarm: ready','Temperature: %.1f C'%(21+(tick%8)/10),'Humidity: 45%','Outdoor: 6 C','Motion: clear','Vacuum: docked','Heating: auto','Window: closed','Network: online'])
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def send(self,b,typ='application/json',status=200):
  if not isinstance(b,bytes):b=json.dumps(b).encode()
  self.send_response(status);self.send_header('Content-Type',typ);self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_GET(self):
  u=urlparse(self.path);q=parse_qs(u.query);run=q.get('run',['manual'])[0]
  if u.path in ('/health','/status'):
   try:
    d=readers();d['kind']='SYNTHETIC_LAB';return self.send(d)
   except Exception:return self.send({'error':'media server not ready'},status=503)
  with LOCK:
   c=case(run)
   if u.path=='/report':return self.send(c)
   if u.path=='/api/states':record(c,'state');return self.send(model(c))
   if u.path=='/api/toggle':c['seq']+=1;c['state']^=1;record(c,'toggle',seq=c['seq']);return self.send(model(c))
   if u.path=='/mark':
    try:seq=int(q.get('seq',['-1'])[0])
    except ValueError:return self.send({},status=400)
    record(c,q.get('type',['unknown'])[0],seq=seq);return self.send({'ok':True})
   if u.path.startswith('/jpeg/'):
    try:i=int(u.path.rsplit('/',1)[1]);assert 0<=i<5
    except Exception:return self.send({},status=404)
    record(c,'jpeg',camera=i);j=int((time.monotonic()-START)//15)%4
    return self.send((ROOT/'fixtures'/f'cam{i}-{j}.jpg').read_bytes(),'image/jpeg')
  return self.send({},status=404)
def terminate(sig,frame):raise KeyboardInterrupt
signal.signal(signal.SIGTERM,terminate)
with tempfile.TemporaryDirectory(prefix='mat-physical-') as td:
 http=None
 try:
  for idx,api in enumerate(apis):
   port=8554+idx;profile=a.profile if idx==0 else '360'
   conf=pathlib.Path(td)/f'mediamtx-{idx}.yml'
   conf.write_text(f'api: yes\napiAddress: 127.0.0.1:{api}\nrtspAddress: {a.bind}:{port}\nrtspTransports: [tcp]\nrtmp: no\nhls: no\nwebrtc: no\nsrt: no\npaths:\n  all_others:\n')
   launch([a.mediamtx,str(conf)],f'mediamtx-{idx}')
   deadline=time.monotonic()+12
   while True:
    try:
     with urllib.request.urlopen(f'http://127.0.0.1:{api}/v3/paths/list',timeout=1):break
    except Exception:
     if time.monotonic()>deadline or workers[-1].poll() is not None:raise RuntimeError('MediaMTX failed: check logs')
     time.sleep(.2)
   for i in range(5):
    url=f'rtsp://{a.bind}:{port}/cam{i}'
    launch([a.ffmpeg,'-nostdin','-hide_banner','-loglevel','warning','-re','-stream_loop','-1','-i',str(ROOT/'fixtures'/f'h264-{profile}.mp4'),'-an','-c','copy','-f','rtsp','-rtsp_transport','tcp',url],f'publisher-{idx}-{i}')
  http=ThreadingHTTPServer((a.bind,8767),Handler);http.timeout=.5
  print(f'HTTP http://{a.bind}:8767, RTSP {a.bind}:8554; profile {a.profile}',flush=True)
  while not pathlib.Path(a.stop_file).exists():
   if any(x.poll() is not None for x in workers):raise RuntimeError('publisher/media server terminated')
   http.handle_request()
 except KeyboardInterrupt:pass
 finally:
  if http:http.server_close()
  for x in reversed(workers):
   if x.poll() is None:x.terminate()
  for x in workers:
   try:x.wait(timeout=5)
   except subprocess.TimeoutExpired:x.kill();x.wait()
  for f in files:f.close()
