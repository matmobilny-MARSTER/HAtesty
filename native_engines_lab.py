#!/usr/bin/env python3
"""Real synthetic transport and x86 emulator measurements, never RK3188 VPU measurement."""
import json, os, re, statistics, subprocess as sp, threading, time, sys, select, shlex
from pathlib import Path
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import signal_lab as sl
from adaptive_lab import Cache
from lab import OUT, FF
assert os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('GITHUB_REPOSITORY')=='matmobilny-MARSTER/HAtesty'
# Five identical-format cameras; rotate IDs for all engines. 10 cycles/engine/quota, 120 across two independent matrix jobs.
QUALIFICATION=os.environ.get('NATIVE_QUALIFICATION','full')
assert QUALIFICATION in ('full','focus','resolution','optimization','surface')
OPTIMIZATION=QUALIFICATION=='optimization'
SURFACE=QUALIFICATION=='surface'
RESOLUTION=QUALIFICATION in ('resolution','optimization','surface')
sl.PROFILES=([( 'cam0',640,360,15,'512k','baseline'),
              ( 'cam1',1280,720,15,'1500k','baseline'),
              ( 'cam2',1280,720,25,'2500k','baseline'),
              ( 'cam3',1920,1080,15,'3000k','baseline'),
              ( 'cam4',1920,1080,25,'4500k','baseline')]
             if RESOLUTION else [(f'cam{i}',640,360,15,'512k','baseline') for i in range(5)])
sl.META={p[0]:dict(width=p[1],height=p[2],fps=p[3],bitrate=p[4],h264=p[5]) for p in sl.PROFILES}
sl.SCHEDULE=[dict(key=f'cam{i%5}',mode=m,fps=15,rep=i//5+1) for i in range(10) for m in ('mse','webrtc')]
sl.N=len(sl.SCHEDULE)
FOCUS=QUALIFICATION in ('focus','resolution','optimization','surface')
NATIVE_CYCLES=50 if FOCUS else 10
NATIVE_MODES=('ffmpeg_sized','ffmpeg_surface') if SURFACE else ('ffmpeg_direct','ffmpeg_sized','ffmpeg_pump') if OPTIMIZATION else ('ffmpeg_direct',) if RESOLUTION else (('ffmpeg','ffmpeg_direct') if FOCUS else ('ffmpeg','ffmpeg_direct','vlc','mediacodec'))
original_sample=sl.sample
def sample(cg,phase,cycle,with_pss=False):
    return original_sample(cg,phase,cycle,with_pss or phase=='playing')
sl.sample=sample
class Transport:
    """MPEG-TS HTTP relay for platform MediaExtractor. RTSP origin is identical, not direct RTSP.
    Only one selected source, copy without re-encoding; not a production server."""
    def __init__(self,rig):
        self.rig=rig;self.active=0;self.lock=threading.Lock()
        relay=self
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                key=self.path.partition('?')[0].removeprefix('/ts/')
                if key not in rig.keys:return self.send_error(404)
                # Record legacy Stagefright probe/reconnect attempts. A live relay cannot seek.
                requested_range=self.headers.get('Range','')
                safe_range=requested_range if re.fullmatch(r'bytes=\d+-\d*',requested_range) else ('other' if requested_range else 'none')
                print('TS_RELAY_REQUEST',json.dumps({'key':key,'range':safe_range}),flush=True)
                if safe_range not in ('none','bytes=0-'):return self.send_error(416)
                with relay.lock:
                    if relay.active:return self.send_error(503)
                    relay.active+=1
                proc=None
                try:
                    proc=sp.Popen([FF,'-nostdin','-hide_banner','-loglevel','error','-rtsp_transport','tcp','-timeout','4000000','-probesize','32768','-analyzeduration','500000','-i',f'rtsp://127.0.0.1:{rig.relay[1]}/{key}','-map','0:v:0','-c','copy','-f','mpegts','-muxdelay','0','-muxpreload','0','-flush_packets','1','pipe:1'],stdout=sp.PIPE,stderr=sp.DEVNULL)
                    self.send_response(200);self.send_header('Content-Type','video/mp2t');self.send_header('Cache-Control','no-store');self.send_header('Accept-Ranges','none');self.send_header('Connection','close');self.end_headers()
                    self.connection.settimeout(4)
                    # Bound even if client keeps connection open.
                    end=time.monotonic()+15;sent=0
                    while time.monotonic()<end:
                        ready,_,_=select.select([proc.stdout],[],[],min(0.5,max(0,end-time.monotonic())))
                        if not ready:
                            if proc.poll() is not None:break
                            continue
                        data=os.read(proc.stdout.fileno(),1316)
                        if not data:break
                        self.wfile.write(data);self.wfile.flush();sent+=len(data)
                    print('TS_RELAY_END',json.dumps({'key':key,'bytes':sent}),flush=True)
                except (OSError,ValueError):pass
                finally:
                    if proc is not None:
                        proc.terminate()
                        try:proc.wait(timeout=2)
                        except sp.TimeoutExpired:proc.kill();proc.wait()
                    with relay.lock:relay.active-=1
        self.server=ThreadingHTTPServer(('127.0.0.1',8767),H);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def close(self):self.server.shutdown();self.server.server_close()
def pss(pkg):
    m=re.search(r'^\s*TOTAL\s+(\d+)',sl.adb('shell','dumpsys','meminfo',pkg),re.M)
    return int(m[1]) if m else None
def wait_clear(rig,timeout=4):
    start=time.monotonic()
    while time.monotonic()-start<timeout:
        if sl.consumers(rig)==0:return round((time.monotonic()-start)*1000)
        time.sleep(.15)
    return None
def guest_ready():
    try:return 'package:' in sl.adb('shell','pm','path','android') and 'Service activity: found' in sl.adb('shell','service','check','activity')
    except Exception:return False
class SurfaceSamples:
    """API19 SurfaceFlinger latency ring; never substitute codec submissions for presentation."""
    def __init__(self,pkg,mode):
        self.pkg=pkg;self.mode=mode;self.layer=None;self.timestamps=set();self.raw=[]
    def poll(self):
        try:
            if self.layer is None:
                listed=sl.adb('shell','dumpsys','SurfaceFlinger','--list',timeout=3)
                self.raw.append({'list':listed})
                names=listed.splitlines()
                if self.mode=='ffmpeg_surface':
                    matches=[n for n in names if 'SurfaceView' in n and self.pkg in n]
                    if not matches:matches=[n for n in names if n.strip()=='SurfaceView']
                else:
                    matches=[n for n in names if self.pkg in n and 'Panel' in n and 'SurfaceView' not in n]
                if len(matches)!=1:return
                self.layer=matches[0].strip()
            raw=sl.adb('shell','dumpsys SurfaceFlinger --latency '+shlex.quote(self.layer),timeout=3)
            self.raw.append({'layer':self.layer,'latency':raw})
            for line in raw.splitlines():
                p=line.split()
                if len(p)==3 and all(x.isdigit() for x in p):
                    # API19 FrameTracker: desiredPresentTime, actualPresentTime, frameReadyTime.
                    timestamp=int(p[1])
                    if 0<timestamp<9223372036854775807:self.timestamps.add(timestamp)
        except (sp.SubprocessError,OSError) as exc:self.raw.append({'error':str(exc)})
    def result(self,log,token):
        m=re.search(r'WINDOW_END '+re.escape(token)+r' (\d+) (\d+) ([\d.]+)',log)
        result={'sf_layer':self.layer,'sf_presented_fps':None,'sf_samples':0,'sf_span_s':0,
                'texture_update_fps':None,'presentation_verified':False}
        if not m:return result
        begin,end=int(m[1]),int(m[2])
        if self.mode!='ffmpeg_surface':result['texture_update_fps']=float(m[3])
        timestamps=sorted(t for t in self.timestamps if begin<=t<=end)
        result['sf_samples']=len(timestamps)
        if len(timestamps)>=2:
            span=(timestamps[-1]-timestamps[0])/1e9
            result['sf_span_s']=span
            # Require coverage of at least 75% of the actual measured window.
            if span>=max(2.0,.75*(end-begin)/1e9):
                result['sf_presented_fps']=(len(timestamps)-1)/span
        result['presentation_verified']=(result['sf_presented_fps'] is not None if self.mode=='ffmpeg_surface' else result['texture_update_fps'] is not None)
        return result

def run_native(rig,cg,quota,mode,bridge):
    pkg='test.halab.engines.'+('vlc' if mode=='vlc' else 'codec')
    out=OUT/f'comparison-{quota}-{mode}';out.mkdir(exist_ok=True)
    sl.adb('shell','am','force-stop',pkg)
    installed='package:' in sl.adb('shell','pm','path',pkg)
    rows=[]
    for i in range(NATIVE_CYCLES):
        key=f'cam{i%5}';token=f'{quota}-{mode}-{i+1}'
        row={'mode':mode,'cycle':i+1,'key':key,'quota_pct':quota,'pass':False,'measurement_scope':'API19 x86 emulator','transport':'HTTP MPEG-TS remux' if mode=='mediacodec' else 'RTSP TCP requested','target_fps':sl.META[key]['fps'],'width':sl.META[key]['width'],'height':sl.META[key]['height'],'bitrate':sl.META[key]['bitrate'],'qualification':QUALIFICATION}
        try:
            if not guest_ready():raise RuntimeError('GUEST_SYSTEM_UNAVAILABLE')
            if not installed:raise RuntimeError('APK build/install unavailable')
            if mode in ('ffmpeg','ffmpeg_direct','ffmpeg_sized','ffmpeg_pump','ffmpeg_surface') and (not (OUT/'native-build/codec-abi.txt').exists() or 'lib/x86/libhalabdemux.so' not in (OUT/'native-build/codec-abi.txt').read_text()):
                row['reason']='BUILD_BLOCKED_MISSING_JNI';rows.append(row);sl.write_json(out/'cycles.json',rows);print('ENGINE',json.dumps(row),flush=True);continue
            wait_clear(rig)
            row['before']=sl.consumers(rig)
            if row['before'] or bridge.active:raise RuntimeError('prior session still active')
            sl.adb('logcat','-c')
            uri=(f'http://10.0.2.2:8767/ts/{key}' if mode=='mediacodec' else f'rtsp://10.0.2.2:{rig.relay[1]}/{key}')
            start=time.monotonic();cpu=sl.cpu_stat(cg);row['pss_before_kib']=pss(pkg)
            launch=sl.adb('shell','am','start','-W','-n',pkg+'/test.halab.engines.Panel','--es','mode',mode,'--es','url',uri,'--es','token',token,'--ei','fixture_width',str(row['width']),'--ei','fixture_height',str(row['height']),'--ez','compare_surface',str(SURFACE).lower(),timeout=20)
            (out/f'{i+1}-launch.txt').write_text(launch)
            if 'Status: ok' not in launch or 'Error:' in launch or 'Exception' in launch:
                raise RuntimeError('ACTIVITY_LAUNCH_FAILED: '+launch)
            if not guest_ready():raise RuntimeError('GUEST_SYSTEM_UNAVAILABLE_AFTER_LAUNCH')
            max_clients=0;mem=[];sysmem=[];log='';measure_start=time.monotonic()
            sf=SurfaceSamples(pkg,mode) if SURFACE else None
            while time.monotonic()-measure_start<20:
                max_clients=max(max_clients,sl.consumers(rig))
                log=sl.adb('logcat','-d','-s','HALABENG:I',timeout=10)
                if 'RESULT '+token+' ' in log:break
                if sf and 'WINDOW_START '+token+' ' in log:sf.poll()
                if time.monotonic()-measure_start>1:
                    a=pss(pkg);b=pss('mediaserver')
                    if a is not None:mem.append(a)
                    if b is not None:sysmem.append(b)
                time.sleep(.25)
            elapsed=time.monotonic()-start;after=sl.cpu_stat(cg)
            row.update(cpu_pct_one_core=(after['usage_usec']-cpu['usage_usec'])/1e6/elapsed*100,app_pss_peak_sample_kib=max(mem,default=None),mediaserver_pss_peak_sample_kib=max(sysmem,default=None),max_consumers=max_clients)
            m=re.search(r'RESULT '+re.escape(token)+r' (\S+) startup_ms=(-?\d+) fps=([\d.]+) frames=(\d+) release_ms=(\d+) released=(\w+) codec=(\S+)',log)
            if m:
                row.update(reason=m[1],startup_ms=int(m[2]),fps=float(m[3]),frames=int(m[4]),release_ms=int(m[5]),released=m[6]=='true',codec=m[7])
            else:row['reason']='no_result_timeout'
            (out/f'{i+1}.log').write_text(log)
            row['decode_details']=re.findall(r'DETAIL '+re.escape(token)+r' ([^\r\n]+)',log)
            row['packet_capacity_errors']=re.findall(r'PACKET_CAPACITY size=(\d+) capacity=(\d+)',log)
            row['stages']=re.findall(r'STAGE '+re.escape(token)+r' ([^\r\n]+)',log)
            row['input_path']='direct' if 'INPUT_PATH '+token+' direct' in log else ('array' if 'INPUT_PATH '+token+' array' in log else None)
            row['natural_consumer_release_ms']=wait_clear(rig)
            row['after']=sl.consumers(rig);row['pss_after_kib']=pss(pkg)
            formats=re.findall(r'OUTPUT_FORMAT '+re.escape(token)+r' (\d+)x(\d+)',log)
            row['output_dimensions']=[list(map(int,p)) for p in formats]
            row['resolution_verified']=bool(formats) and list(map(int,formats[-1]))==[row['width'],row['height']]
            row['pass']=row.get('reason')=='played' and 0<=row.get('startup_ms',-1)<=8000 and row.get('fps',0)>=(0.9*row['target_fps'] if RESOLUTION else 11.25) and (not RESOLUTION or row['resolution_verified']) and row.get('release_ms',99999)<=3000 and row.get('released') and max_clients==1 and row['after']==0 and row['natural_consumer_release_ms'] is not None and row['natural_consumer_release_ms']<=3000 and (mode not in ('ffmpeg_direct','ffmpeg_sized','ffmpeg_pump','ffmpeg_surface') or row['input_path']=='direct')
            if sf:
                row['submitted_fps']=row.get('fps')
                row['fps_metric']='codec_output_submissions'
                row['startup_metric']='first_codec_output_submission'
                row['decoder_pass']=bool(row['pass'])
                row.update(sf.result(log,token))
                (out/f'{i+1}-surfaceflinger.json').write_text(json.dumps(sf.raw,indent=2))
                presented=row['sf_presented_fps'] if mode=='ffmpeg_surface' else row['texture_update_fps']
                row['presentation_metric']='surfaceflinger_actual_present' if mode=='ffmpeg_surface' else 'texture_update_callback'
                row['pass']=bool(row['decoder_pass'] and row['presentation_verified'] and presented is not None and presented>=.9*row['target_fps'])
            # A force stop is a recovery action, never counted as a natural release pass.
            if not row.get('released') or row['after']:
                row['forced_recovery']=True
                sl.adb('shell','am','force-stop',pkg);wait_clear(rig,18)
        except Exception as e:
            row['error']=str(e);row['reason']='LAB_INFRASTRUCTURE_ERROR' if 'GUEST_SYSTEM' in str(e) or 'ACTIVITY_LAUNCH_FAILED' in str(e) else 'HARNESS_ERROR';row['forced_recovery']=True
            try:
                (out/f'{i+1}-diagnostic.log').write_text(sl.adb('logcat','-d',timeout=15))
                sl.adb('shell','am','force-stop',pkg);wait_clear(rig,18)
            except Exception:pass
        rows.append(row);sl.write_json(out/'cycles.json',rows);print('ENGINE',json.dumps(row),flush=True)
    sl.adb('shell','am','force-stop',pkg);wait_clear(rig)
    return rows
def aggregate(rows):
    groups={}
    for quota in (int(os.environ['NATIVE_QUOTA']),):
        for mode in (NATIVE_MODES if FOCUS else ('mse','webrtc','vlc','mediacodec','ffmpeg','ffmpeg_direct')):
            rr=[r for r in rows if r.get('quota_pct')==quota and r.get('mode')==mode]
            ok=[r for r in rr if r.get('pass')]
            def med(key):
                v=[r[key] for r in ok if isinstance(r.get(key),(int,float))]
                return statistics.median(v) if v else None
            planned=NATIVE_CYCLES if mode in NATIVE_MODES else 10
            warm=[r['pss_after_kib'] for r in rr if isinstance(r.get('pss_after_kib'),(int,float))]
            decoders=sorted({r['codec'] for r in rr if r.get('codec')})
            groups[f'{quota}-{mode}']={'planned':planned,'attempted':sum(r.get('reason') not in ('BUILD_BLOCKED_MISSING_JNI','LAB_INFRASTRUCTURE_ERROR','HARNESS_ERROR') for r in rr),'blocked':sum(r.get('reason') in ('BUILD_BLOCKED_MISSING_JNI','LAB_INFRASTRUCTURE_ERROR','HARNESS_ERROR') for r in rr),'not_recorded':planned-len(rr),'passed':len(ok),'qualified':len(ok)==planned,'decoder_names':decoders,'direct_path_count':sum(r.get('input_path')=='direct' for r in rr),'warm_pss_delta_kib':warm[-1]-warm[0] if len(warm)>1 else None,'forced_recovery_count':sum(bool(r.get('forced_recovery')) for r in rr),'median_startup_ms_success_only':med('startup_ms'),'median_fps_success_only':med('fps'),'median_release_ms_success_only':med('release_ms'),'median_cpu_pct_one_core':med('cpu_pct_one_core'),'median_app_pss_peak_sample_kib':med('app_pss_peak_sample_kib'),'median_mediaserver_pss_peak_sample_kib':med('mediaserver_pss_peak_sample_kib'),'warm_memory_samples_kib':[r.get('pss_after_kib') for r in rr],'physical_panel':'NOT_TESTED'}
    if RESOLUTION:
        for mode in NATIVE_MODES:
          for key,meta in sl.META.items():
            rr=[r for r in rows if r.get('key')==key and r.get('mode')==mode]
            ok=[r for r in rr if r.get('pass')]
            def metric(k,passed_only=False):
                v=[r[k] for r in (ok if passed_only else rr) if isinstance(r.get(k),(float,int))]
                return statistics.median(v) if v else None
            groups[f"{int(os.environ['NATIVE_QUOTA'])}-{mode}-{meta['width']}x{meta['height']}-{meta['fps']}fps"]={
                **meta,'planned':NATIVE_CYCLES//len(sl.PROFILES),'recorded':len(rr),'passed':len(ok),
                'qualified':len(ok)==NATIVE_CYCLES//len(sl.PROFILES),
                'resolution_verified_count':sum(bool(r.get('resolution_verified')) for r in rr),
                'decode_error_count':sum(r.get('reason')=='decode_error' for r in rr),
                'packet_capacity_error_count':sum(bool(r.get('packet_capacity_errors')) for r in rr),
                'median_observed_fps':metric('fps'),'median_submitted_fps':metric('submitted_fps'),'median_sf_presented_fps':metric('sf_presented_fps'),'median_texture_update_fps':metric('texture_update_fps'),'decoder_pass_count':sum(bool(r.get('decoder_pass')) for r in rr),'presentation_verified_count':sum(bool(r.get('presentation_verified')) for r in rr),'median_startup_ms':metric('startup_ms',True),
                'median_release_ms':metric('release_ms',True),'median_cpu_pct_one_core':metric('cpu_pct_one_core'),
                'median_app_pss_peak_sample_kib':metric('app_pss_peak_sample_kib'),
                'median_mediaserver_pss_peak_sample_kib':metric('mediaserver_pss_peak_sample_kib'),
                'forced_recovery_count':sum(bool(r.get('forced_recovery')) for r in rr),
                'physical_panel':'NOT_TESTED'}
    return groups
def main():
    cg=Path(os.environ['PHILIPS_CGROUP']);rig=sl.SignalRig();cache=lab=bridge=None;rows=[]
    try:
        cache=Cache(SimpleNamespace(keys=rig.keys,urls=rig.urls));cache.visible('philips-lab',True);cache.wait_ready(timeout=35)
        lab=None if FOCUS else sl.Lab(rig,cache,cg);bridge=Transport(rig)
        for quota in (int(os.environ['NATIVE_QUOTA']),):
            assert quota in (100,200)
            # Fresh independent runner per quota; exercise native candidates before Gecko,
            # whose low-quota WindowManager watchdog previously killed the guest.
            sp.run(['sudo','systemctl','set-property','--runtime',os.environ['PHILIPS_UNIT'],f'CPUQuota={quota}%'],check=True)
            q,period=(cg/'cpu.max').read_text().split();assert q!='max' and int(q)*100//int(period)==quota
            (OUT/'native-cpu.max').write_text((cg/'cpu.max').read_text())
            for mode in (tuple(reversed(NATIVE_MODES)) if FOCUS and quota==100 else NATIVE_MODES):
                rows.extend(run_native(rig,cg,quota,mode,bridge))
                sl.write_json(OUT/'engine-cycles.json',rows)
                sl.write_json(OUT/'engine-summary.json',aggregate(rows))
            if FOCUS:continue
            lab.run(quota)
            go=OUT/f'signal-gecko-{quota}pct'
            gr=json.loads((go/'cycles.json').read_text());samples=json.loads((go/'samples.json').read_text());events=json.loads((go/'events.json').read_text())
            for row in gr:
                row['quota_pct']=quota;row['measurement_scope']='API19 x86 emulator'
                mem=[s['pss_kib'] for s in samples if s.get('phase')=='playing' and s.get('cycle')==row['cycle'] and s.get('pss_complete')]
                row['app_pss_peak_sample_kib']=max(mem,default=None)
                for a,b in zip(events,events[1:]):
                    if a.get('phase')=='playing' and a.get('cycle')==row['cycle'] and b.get('cycle')==row['cycle']:
                        dt=b['host_monotonic_s']-a['host_monotonic_s']
                        if dt>0:row['cpu_pct_one_core']=(b['host_cpu']['usage_usec']-a['host_cpu']['usage_usec'])/1e6/dt*100
                rows.append(row)
            sl.write_json(OUT/'engine-cycles.json',rows)
            sl.write_json(OUT/'engine-summary.json',aggregate(rows))
        summary=aggregate(rows);print('ENGINE_SUMMARY',json.dumps(summary),flush=True)
        expected=len(NATIVE_MODES)*NATIVE_CYCLES+(0 if FOCUS else 20)
        return 0 if len(rows)==expected and all(r.get('pass') for r in rows) else 1
    finally:
        if bridge:bridge.close()
        if lab:lab.close()
        if cache:cache.close()
        rig.close()
if __name__=='__main__':sys.exit(main())


