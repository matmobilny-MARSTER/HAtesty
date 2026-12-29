#!/usr/bin/env python3
"""Real RTSP -> go2rtc -> GeckoView, 100 live cycles split over two CPU caps.
All services are local to the ephemeral public runner; source uses synthetic patterns."""
from adaptive_lab import CameraRig, Cache
from lab import OUT, proc
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pathlib import Path
import json, os, re, subprocess as sp, sys, threading, time, urllib.request

ADB=['adb']
def adb(*args,timeout=12):
    return sp.run(ADB+list(args),capture_output=True,text=True,timeout=timeout,check=True).stdout.replace('\r','')
def write_json(path,x):
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(x,indent=2));tmp.replace(path)
def cpu_stat(cg):
    return {k:int(v) for k,v in (line.split() for line in (cg/'cpu.stat').read_text().splitlines())}
def app_processes():
    result={}
    for line in adb('shell','ps').splitlines():
        p=line.split()
        if len(p)>2 and p[1].isdigit() and re.fullmatch(r'test\.halab\.gecko(?::[\w.-]+)?',p[-1]):
            result[int(p[1])]=p[-1]
    return result
def sample(cg,phase,cycle,with_pss=False):
    row={'monotonic_s':time.monotonic(),'phase':phase,'cycle':cycle,'host_cpu':cpu_stat(cg)}
    try:
        row['guest_meminfo']={k:int(v) for k,v in re.findall(r'^(MemTotal|MemFree|Buffers|Cached|SwapTotal):\s+(\d+)',adb('shell','cat','/proc/meminfo'),re.M)}
        ps=app_processes();row['processes']=[]
        stat=adb('shell','cat','/proc/stat').splitlines()[0].split()[1:]
        row['guest_total_ticks']=sum(map(int,stat[:8]))
        for pid,name in ps.items():
            entry={'pid':pid,'name':name}
            try:
                raw=adb('shell','cat',f'/proc/{pid}/stat')
                fields=raw.rsplit(')',1)[1].split()
                entry['ticks']=int(fields[11])+int(fields[12]);entry['start_ticks']=int(fields[19])
                if with_pss:
                    mem=adb('shell','dumpsys','meminfo',str(pid))
                    m=re.search(r'^\s*TOTAL\s+(\d+)',mem,re.M)
                    if m:entry['pss_kib']=int(m[1])
            except (sp.SubprocessError,ValueError,IndexError):entry['missing']=True
            row['processes'].append(entry)
        if with_pss:
            measured=[p['pss_kib'] for p in row['processes'] if 'pss_kib' in p]
            row['pss_complete']=bool(ps) and len(measured)==len(ps)
            row['pss_kib']=sum(measured) if row['pss_complete'] else None
    except Exception as e:row['sample_error']=str(e)
    return row

def annotate(samples):
    for a,b in zip(samples,samples[1:]):
        dt=b['monotonic_s']-a['monotonic_s']
        b['interval_phase']=a['phase'] if (a['phase'],a['cycle'])==(b['phase'],b['cycle']) else 'mixed'
        if dt>0:
            b['emulator_cpu_pct_one_core']=(b['host_cpu']['usage_usec']-a['host_cpu']['usage_usec'])/1e6/dt*100
        if 'guest_total_ticks' in a and 'guest_total_ticks' in b:
            total=b['guest_total_ticks']-a['guest_total_ticks']
            prev={(p['pid'],p.get('start_ticks')):p['ticks'] for p in a.get('processes',[]) if 'ticks' in p}
            cur={(p['pid'],p.get('start_ticks')):p['ticks'] for p in b.get('processes',[]) if 'ticks' in p}
            if total>0 and prev.keys()==cur.keys() and cur:
                b['gecko_cpu_pct_guest_capacity']=100*sum(cur[k]-prev[k] for k in cur)/total

class Lab:
    def __init__(self,rig,cache,cg):
        self.rig,self.cache,self.cg=rig,cache,cg
        self.api=rig.relay[2]
        self.lock=threading.Lock()
        self.profile=None;self.events=[];self.rows=[];self.sampled=set();self.phase='initial';self.cycle=0;self.done=False
        self.html=Path('android/live.html').read_bytes()
        with urllib.request.urlopen(f'http://127.0.0.1:{self.api}/video-rtc.js',timeout=5) as r:self.js=r.read()
        lab=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def send(self,data,content='application/json',code=200):
                if not isinstance(data,bytes):data=json.dumps(data).encode()
                self.send_response(code);self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
            def do_GET(self):
                path=urlparse(self.path).path
                try:
                    if path=='/':return self.send(lab.html,'text/html')
                    if path=='/video-rtc.js':return self.send(lab.js,'text/javascript')
                    if path=='/config':return self.send({'api':lab.api,'keys':lab.rig.keys,'cycles':50})
                    if path=='/checkpoint':
                        with lab.lock:return self.send({'sampled':sorted(lab.sampled)})
                    if path=='/consumers':
                        with urllib.request.urlopen(f'http://127.0.0.1:{lab.api}/api/streams',timeout=3) as r: streams=json.load(r)
                        counts={k:len(streams[k].get('consumers') or []) for k in lab.rig.keys}
                        return self.send({'counts':counts,'total':sum(counts.values())})
                    if path.startswith('/jpeg/') and path[6:] in lab.rig.keys:
                        _,frame=lab.cache.get(path[6:]);return self.send(frame,'image/jpeg')
                    self.send(b'not found','text/plain',404)
                except Exception as e:self.send({'error':str(e)},code=503)
            def do_POST(self):
                if self.path!='/report':return self.send({},code=404)
                try:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=8192:raise ValueError('size')
                    e=json.loads(self.rfile.read(size))
                    with lab.lock:
                        if e.get('profile')!=lab.profile:raise ValueError('profile')
                        typ=e.get('type')
                        if typ not in ('ready','phase','cycle','finished','fatal'):raise ValueError('type')
                        e['host_monotonic_s']=time.monotonic();e['host_cpu']=cpu_stat(lab.cg)
                        if typ=='ready':lab.phase='ready'
                        if typ=='phase':lab.phase=e.get('phase');lab.cycle=e.get('cycle')
                        if typ=='cycle':
                            if e.get('cycle')!=len(lab.rows)+1:raise ValueError('duplicate or missing cycle')
                            lab.rows.append(e)
                            print('LIVE_CYCLE',json.dumps(e),flush=True)
                        if typ in ('finished','fatal'):lab.done=True;lab.phase=typ
                        lab.events.append(e)
                    self.send({'ok':True})
                except Exception as e:self.send({'error':str(e)},code=400)
        self.server=ThreadingHTTPServer(('127.0.0.1',8766),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def close(self):
        self.server.shutdown();self.server.server_close()
    def run(self,quota):
        out=OUT/f'live-{quota}pct';out.mkdir(exist_ok=True)
        profile=f'l{quota}'
        with self.lock:
            self.profile=profile;self.phase='initial';self.cycle=0;self.done=False;self.events=[];self.rows=[];self.sampled=set()
        sp.run(['sudo','systemctl','set-property','--runtime',os.environ['PHILIPS_UNIT'],f'CPUQuota={quota}%'],check=True)
        (out/'cpu.max').write_text((self.cg/'cpu.max').read_text())
        q,period=(self.cg/'cpu.max').read_text().split()
        assert q!='max' and int(q)*100//int(period)==quota
        adb('shell','am','force-stop','test.halab.gecko')
        adb('logcat','-c')
        (out/'start.txt').write_text(adb('shell','am','start','-W','-n','test.halab.gecko/.Panel','--es','profile',profile))
        samples=[];checkpoints=set();clicked=False;deadline=time.monotonic()+1200
        start=time.monotonic()
        while time.monotonic()<deadline:
            with self.lock:
                phase,cycle,done=self.phase,self.cycle,self.done
                rows=list(self.rows);events=list(self.events)
            if phase=='ready' and not clicked:
                samples.append(sample(self.cg,'ready',0,True))
                adb('shell','input','tap','100','30');clicked=True
            if not clicked and time.monotonic()-start>75:break
            pss=phase=='checkpoint' and cycle not in checkpoints
            result=sample(self.cg,phase,cycle,pss)
            samples.append(result)
            if pss and result.get('pss_complete'):
                checkpoints.add(cycle)
                with self.lock:self.sampled.add(cycle)
            annotate(samples)
            write_json(out/'samples.json',samples);write_json(out/'cycles.json',rows);write_json(out/'events.json',events)
            if done:break
            time.sleep(2)
        samples.append(sample(self.cg,'final',len(rows),True));annotate(samples)
        (out/'logcat.txt').write_text(adb('logcat','-d',timeout=30))
        adb('shell','am','force-stop','test.halab.gecko')
        write_json(out/'samples.json',samples);write_json(out/'cycles.json',rows);write_json(out/'events.json',events)
        ready_pss=[r['pss_kib'] for r in samples if r.get('phase')=='ready' and r.get('pss_complete')]
        final_pss=[r['pss_kib'] for r in samples if r.get('phase')=='final' and r.get('pss_complete')]
        checkpoints_pss=[r for r in samples if r.get('phase')=='checkpoint' and r.get('pss_complete')]
        # A first-use decoder cache may legitimately grow. Compare warmed checkpoints 10 and 50.
        growth=None
        by_cycle={r['cycle']:r['pss_kib'] for r in checkpoints_pss}
        if all(c in by_cycle for c in (10,20,30,40,50)):
            growth=by_cycle[50]-by_cycle[10]
        # A repeated rising trend is a flag, not proof of leak; explicit provisional gate.
        memory_pass=(growth is not None and growth<=max(32*1024,int(by_cycle[10]*.20)) and bool(ready_pss) and bool(final_pss))
        mode_summary={}
        import statistics
        for mode in ('webrtc','mse'):
            subset=[r for r in rows if r.get('mode')==mode];ok=[r for r in subset if r.get('pass')]
            mode_summary[mode]={'count':len(subset),'pass_count':len(ok),
                'median_start_ms':statistics.median(r['startup_ms'] for r in ok) if ok else None,
                'median_fps':statistics.median(r['fps'] for r in ok) if ok else None,
                'max_release_ms':max((r.get('release_ms',0) for r in subset),default=None)}
        phase_cpu={}
        for a,b in zip(events,events[1:]):
            if a.get('type')!='phase' or a.get('cycle')!=b.get('cycle'):continue
            phase=a.get('phase');dt=b['host_monotonic_s']-a['host_monotonic_s']
            if dt>0 and phase in ('opening','playing','closing'):
                phase_cpu.setdefault(phase,[]).append((b['host_cpu']['usage_usec']-a['host_cpu']['usage_usec'])/1e6/dt*100)
        summary={'host_phase_cpu_pct_one_core_median':{k:statistics.median(v) for k,v in phase_cpu.items()},'profile':profile,'completed':len(rows),'passed':sum(bool(x.get('pass')) for x in rows),'modes':mode_summary,
            'ready_pss_kib':ready_pss[-1] if ready_pss else None,'final_pss_kib':final_pss[-1] if final_pss else None,
            'checkpoint_pss_kib':[{k:r[k] for k in ('cycle','pss_kib')} for r in checkpoints_pss],
            'warmed_pss_growth_kib':growth,'memory_gate_pass':memory_pass,
            'pass':len(rows)==50 and all(x.get('pass') for x in rows) and all(x['count']==25 for x in mode_summary.values()) and memory_pass}
        write_json(out/'summary.json',summary);print('LIVE_SUMMARY',json.dumps(summary),flush=True)
        return summary

def main():
    cg=Path(os.environ['PHILIPS_CGROUP'])
    rig=CameraRig('philips_live',5,15,emulator=True);cache=None;lab=None
    try:
        cache=Cache(rig);cache.visible('philips-lab',True);cache.wait_ready(timeout=35)
        lab=Lab(rig,cache,cg);rows=[]
        for quota in (200,100):
            rows.append(lab.run(quota));write_json(OUT/'live-summary.json',rows)
        return 0 if all(r['pass'] for r in rows) else 1
    finally:
        if lab:lab.close()
        if cache:cache.close()
        rig.close()
if __name__=='__main__':sys.exit(main())
