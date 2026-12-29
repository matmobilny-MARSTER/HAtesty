#!/usr/bin/env python3
"""Lab-only HTTP snapshot cache, real RTSP->JPEG, staggered 15s refresh.
Loopback only. No production credentials. Measure application payload, not wire bytes."""
from lab import *
from network_lab import mediamtx
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import contextlib, resource, urllib.error

class CameraRig:
    def __init__(self,site,n,fps,emulator=False):
        self.site=site; self.keys=[f'cam{i}' for i in range(n)]
        self.publishers=[]; self.origin=self.relay=None
        try:
            path=fixture('adaptive_'+site,640 if n==4 else 704,360 if n==4 else 576,fps,'libx264','512k')
            self.origin=mediamtx()
            base=f'rtsp://127.0.0.1:{self.origin[1]}/'
            self.urls={k:base+k for k in self.keys}
            for k,url in self.urls.items():
                log=open(OUT/f'adaptive_{site}_{k}.log','w')
                p=sp.Popen([FF,'-hide_banner','-loglevel','error','-re','-stream_loop','-1','-i',str(path),'-c','copy','-f','rtsp','-rtsp_transport','tcp',url],stdout=log,stderr=sp.STDOUT,start_new_session=True)
                self.publishers.append((p,0,0,log))
            time.sleep(2)
            if any(p[0].poll() is not None for p in self.publishers):raise RuntimeError('publisher failed')
            self.relay=server('adaptive_relay_'+site,self.urls,emulator=emulator)
        except BaseException:self.close();raise
    def close(self):
        stop(self.relay)
        for p in self.publishers:stop(p)
        stop(self.origin)
    def live(self,k):return f'rtsp://127.0.0.1:{self.relay[1]}/{k}'

class Cache:
    interval=15
    def __init__(self,rig):
        self.rig=rig;self.lock=threading.Condition();self.halt=False
        self.generation=0;self.epoch=time.monotonic();self.clients=set();self.frames={};self.events=set();self.records=[];self.sent=0;self.requests=0
        self.threads=[threading.Thread(target=self.worker,args=(k,i),daemon=True) for i,k in enumerate(rig.keys)]
        cache=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                if self.path=='/':
                    body=b'<html><body></body></html>';self.send_response(200);self.send_header('Content-Type','text/html');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
                k=self.path.split('?')[0].removeprefix('/jpeg/')
                with cache.lock:
                    frame=cache.frames.get(k)
                    cache.requests+=1
                if not frame:self.send_error(503);return
                stamp,data=frame
                self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(data)));self.send_header('X-Capture-Monotonic',str(stamp));self.send_header('Cache-Control','no-store');self.end_headers()
                self.wfile.write(data)
                with cache.lock:cache.sent+=len(data)
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.base=f'http://127.0.0.1:{self.server.server_port}'
        self.http_thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.http_thread.start()
        self.start=time.monotonic()
        for t in self.threads:t.start()
    def visible(self,client,on):
        with self.lock:
            if on and not self.clients:
                self.epoch=time.monotonic();self.generation+=1
            if on:self.clients.add(client)
            else:self.clients.discard(client)
            self.lock.notify_all()
    def event(self,k):
        with self.lock:self.events.add(k);self.lock.notify_all()
    def worker(self,k,i):
        generation=-1;due=0
        while True:
            with self.lock:
                while True:
                    if self.halt:return
                    if generation!=self.generation:
                        generation=self.generation;due=self.epoch+i*self.interval/len(self.rig.keys)
                    if self.clients and (k in self.events or time.monotonic()>=due):break
                    self.lock.wait(timeout=.25)
                event=k in self.events;self.events.discard(k)
            begin=time.monotonic()
            try:
                p=sp.run([FF,'-hide_banner','-loglevel','error','-nostdin','-rtsp_transport','tcp','-timeout','4000000','-i',self.rig.urls[k],'-frames:v','1','-vf','scale=640:-2','-threads','1','-q:v','5','-f','image2pipe','-c:v','mjpeg','pipe:1'],capture_output=True,timeout=10)
                data=p.stdout
                if p.returncode or not(data.startswith(b'\xff\xd8') and data.endswith(b'\xff\xd9')):raise RuntimeError(p.stderr.decode(errors='replace')[-300:])
                with self.lock:self.frames[k]=(time.monotonic(),data)
                result={'ok':True,'bytes':len(data)}
            except Exception as e:result={'ok':False,'error':str(e)}
            with self.lock:self.records.append(dict(result,key=k,offset_s=round(begin-self.start,3),duration_s=round(time.monotonic()-begin,3),event=event))
            if not event or due<=begin:
                due+=self.interval
                while due<=begin:due+=self.interval
    def get(self,k):
        with urllib.request.urlopen(self.base+'/jpeg/'+k,timeout=5) as r:
            return r.headers['X-Capture-Monotonic'],r.read()
    def wait_ready(self,timeout=25):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            with self.lock:
                if len(self.frames)==len(self.rig.keys):return
            time.sleep(.2)
        raise RuntimeError('cache did not fill: '+str(self.records))
    def close(self):
        with self.lock:self.halt=True;self.lock.notify_all()
        for t in self.threads:t.join(12)
        self.server.shutdown();self.server.server_close();self.http_thread.join(2)

def trial(site,n,fps):
    rig=CameraRig(site,n,fps);cache=None
    try:
        cache=Cache(rig)
        start=time.monotonic(); cpu=resource.getrusage(resource.RUSAGE_CHILDREN); own=time.process_time()
        cache.visible('panel',True);cache.visible('phone',True)
        cache.wait_ready()
        polls=[]; rss=[]; initial_sent=cache.sent; relayticks=proc(rig.relay[0].pid)[0];netstart=time.monotonic()
        # Two clients poll identical cached objects. No direct camera requests by clients.
        for _ in range(3):
            for k in rig.keys:
                a=cache.get(k);b=cache.get(k)
                polls.append(a==b and a[1].startswith(b'\xff\xd8'))
            rss.append(proc(os.getpid())[1]);time.sleep(15)
        network_s=time.monotonic()-netstart; steady_sent=cache.sent-initial_sent
        relay_cpu=(proc(rig.relay[0].pid)[0]-relayticks)/os.sysconf('SC_CLK_TCK')/network_s*100
        k=rig.keys[0];old=cache.get(k)[0];event_start=time.monotonic();cache.event(k)
        while cache.get(k)[0]==old and time.monotonic()-event_start<12:time.sleep(.2)
        event_s=time.monotonic()-event_start
        # Dashboard sleep suppresses new capture starts; drain outstanding operations before assertion.
        cache.visible('panel',False);cache.visible('phone',False);time.sleep(11)
        before=len(cache.records);time.sleep(16);sleep_delta=len(cache.records)-before
        cache.visible('panel',True)
        cache.event(k); wake_start=time.monotonic()
        while not any(r['event'] and r['offset_s']>=wake_start-cache.start-.1 for r in cache.records) and time.monotonic()-wake_start<12:time.sleep(.2)
        wake_s=time.monotonic()-wake_start
        with cache.lock: records=list(cache.records)
        elapsed=time.monotonic()-start;after=resource.getrusage(resource.RUSAGE_CHILDREN)
        row={'site':site,'camera_count':n,'elapsed_s':round(elapsed,2),'poll_pairs':len(polls),'cache_identical':all(polls),'requests':cache.requests,'http_payload_bytes':cache.sent,'steady_two_client_payload_bytes':steady_sent,'cache_bytes':sum(len(x[1]) for x in cache.frames.values()),'steady_seconds':round(network_s,2),'steady_relay_cpu_pct_one_core':round(relay_cpu,2),'python_rss_peak_mib':round(max(rss),2),'python_cpu_pct_one_core':round((time.process_time()-own)/elapsed*100,2),'completed_child_cpu_pct_one_core':round((after.ru_utime+after.ru_stime-cpu.ru_utime-cpu.ru_stime)/elapsed*100,2),'event_refresh_s':round(event_s,2),'sleep_capture_delta':sleep_delta,'wake_refresh_s':round(wake_s,2),'captures':records}
        row['pass']=all(polls) and all(r['ok'] for r in records) and sleep_delta==0 and event_s<12 and wake_s<12
        return row
    finally:
        if cache:cache.close()
        rig.close()

if __name__=='__main__':
    rows=[]
    for site,n,fps in [('site4',4,25),('site5',5,15)]:
        row=trial(site,n,fps); rows.append(row); print('ADAPTIVE',json.dumps(row),flush=True)
        (OUT/'adaptive.json').write_text(json.dumps(rows,indent=2))
    if not all(r['pass'] for r in rows):sys.exit(1)
