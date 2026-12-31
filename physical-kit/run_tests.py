#!/usr/bin/env python3
"""Physical RK3188 tests only. Never modifies the production application."""
import argparse, csv, json, pathlib, re, subprocess as sp, sys, time, uuid, statistics, hashlib, urllib.request, os
ROOT=pathlib.Path(__file__).resolve().parent
SIZES={'360':(640,360),'720':(1280,720),'1080':(1920,1080)}
p=argparse.ArgumentParser()
p.add_argument('--adb',required=True);p.add_argument('--serial',required=True);p.add_argument('--ip',required=True)
p.add_argument('--ffmpeg',required=True);p.add_argument('--mediamtx',required=True)
p.add_argument('--profile',choices=SIZES,default='360')
p.add_argument('--mode',choices=['preflight','hybrid','normal','cpu','fault_hw','recover','fault_cpu','fault_process','ffmpeg_surface','ffmpeg_sized'],default='normal')
p.add_argument('--renderer',choices=['texture','surface','isolated'],default='texture')
p.add_argument('--cycles',type=int,default=2);p.add_argument('--hold',type=int,default=5);p.add_argument('--out',default='')
a=p.parse_args()
if not 1<=a.cycles<=100 or not 3<=a.hold<=3600:p.error('cycles 1..100, hold 3..3600 seconds')
if a.mode=='fault_process' and a.renderer!='isolated':p.error('fault_process requires --renderer isolated')
if a.mode=='cpu' and a.profile!='360':p.error('CPU reference uses 360p; main >360 tests normal fallback at 360p')
out=pathlib.Path(a.out or str(ROOT/'results'/(time.strftime('%Y%m%d-%H%M%S')+'-'+a.mode+'-'+a.profile)))
out.mkdir(parents=True,exist_ok=False)
ADB=[a.adb,'-s',a.serial]
def adb(*args,timeout=20,check=True):
 r=sp.run(ADB+list(map(str,args)),stdout=sp.PIPE,stderr=sp.STDOUT,text=True,errors='replace',timeout=timeout)
 if check and r.returncode:raise RuntimeError('ADB '+str(args[:3])+': '+r.stdout[-300:])
 return r.stdout.replace('\r','').strip()
def save(name,data):
 (out/name).write_text(data if isinstance(data,str) else json.dumps(data,indent=2),encoding='utf-8')
def get(path):
 with urllib.request.urlopen('http://'+a.ip+':8767'+path,timeout=4) as r:return json.load(r)
def until(fn,seconds=15):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  v=fn()
  if v:return v
  time.sleep(.25)
 return None
def prop(k):return adb('shell','getprop',k)
props={k:prop(k) for k in ('ro.build.version.sdk','ro.product.cpu.abi','ro.product.device','ro.product.model')}
if props['ro.build.version.sdk']!='19' or 'armeabi-v7a' not in props['ro.product.cpu.abi'] or 'rpa184' not in props['ro.product.device']:raise RuntimeError('Not the expected physical Philips: '+str(props))
save('device.json',props);save('codec-list.txt',adb('shell','cat','/system/etc/media_codecs.xml',check=False));save('meminfo-before.txt',adb('shell','cat','/proc/meminfo'))
save('cpuinfo.txt',adb('shell','cat','/proc/cpuinfo'));save('scope.json',{'scope':'PHYSICAL_ARMV7','profile':a.profile,'mode':a.mode,'cycles':a.cycles,'hold':a.hold,'source':'synthetic H264 baseline 15 FPS','no_glass_to_glass':True,'renderer':a.renderer})
if a.mode=='preflight':print('PASS preflight: API19 ARMv7 rpa184; no APK installed');sys.exit(0)
wh=re.findall(r'(\d+)x(\d+)',adb('shell','wm','size'));w,h=sorted(map(int,wh[-1]),reverse=True)
def tap(x,y):adb('shell','input','tap',round(x*w/1280),round(y*h/800))
def screenshot(name):
 remote='/data/local/tmp/matlab-'+uuid.uuid4().hex+'.png'
 try:adb('shell','screencap','-p',remote);adb('pull',remote,out/name)
 finally:adb('shell','rm',remote,check=False)
def log(tag):return adb('logcat','-d','-v','threadtime','-s',tag+':I',timeout=20)
def codec_evidence(name):
 raw=adb('logcat','-d','-v','threadtime',check=False,timeout=25)
 save(name, '\n'.join(x for x in raw.splitlines() if re.search(r'OMX\.|Rockchip|rkvpu|MediaCodec|VPU|MATLIVE|HALABENG',x,re.I)))
def sample(pkg,phase,cycle):
 try:total=sum(map(int,adb('shell','cat','/proc/stat').splitlines()[0].split()[1:9]))
 except Exception:total=None
 rows=[]
 for line in adb('shell','ps').splitlines():
  f=line.split()
  if f:f[-1]=f[-1].rsplit('/',1)[-1]
  if len(f)<3 or not f[1].isdigit() or not (f[-1]==pkg or f[-1].startswith(pkg+':') or f[-1] in ('mediaserver','surfaceflinger')):continue
  pid=f[1];r={'cycle':cycle,'phase':phase,'t_monotonic':time.monotonic(),'name':f[-1],'pid':pid,'total_ticks':total,'process_ticks':None,'start_ticks':None,'pss_kib':None}
  try:
   st=adb('shell','cat','/proc/'+pid+'/stat').rsplit(')',1)[1].split()
   r.update(process_ticks=int(st[11])+int(st[12]),start_ticks=int(st[19]))
   m=re.search(r'(?m)^\s*TOTAL\s+(\d+)',adb('shell','dumpsys','meminfo',pid))
   if m:r['pss_kib']=int(m[1])
  except Exception:pass
  key=pid+':'+str(r['start_ticks']);old=prev.get(key)
  r['cpu_pct_total_capacity']=None
  if old and None not in (total,old['total_ticks'],r['process_ticks'],old['process_ticks']) and total>old['total_ticks']:
   r['cpu_pct_total_capacity']=100*(r['process_ticks']-old['process_ticks'])/(total-old['total_ticks'])
  prev[key]=r;rows.append(r)
 with (out/'samples.jsonl').open('a',encoding='utf8') as f:
  for r in rows:f.write(json.dumps(r)+'\n')
 return rows
prev={};runs=[];server=None;stop=out/'stop-server';pkg=None;serverlog=None
def status():return get('/status')
def readers(camera,observed):
 d=status();observed.append(d);return d['total'],sum(v for k,v in d['counts'].items() if k.endswith('/cam'+str(camera)))
def launch_apk(name,package,activity,extras):
 apk=ROOT/'apks'/name
 if not apk.is_file():raise RuntimeError('Missing '+name)
 save('apk-sha256.txt',hashlib.sha256(apk.read_bytes()).hexdigest()+' '+name)
 if 'Success' not in adb('install','-r',apk,timeout=120):raise RuntimeError('Install failed; do not uninstall production app')
 adb('shell','am','force-stop',package)
 res=adb('shell','am','start','-W','-n',package+'/'+activity,*extras)
 save('launch.txt',res)
 if 'Status: ok' not in res:raise RuntimeError('Launch unsuccessful')
def write_rows():
 save('cycles.json',runs)
 fields=sorted({k for r in runs for k in r if k not in ('readers','trace')})
 if fields:
  with (out/'cycles.csv').open('w',newline='',encoding='utf8') as f:
   writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(runs)
try:
 serverlog=open(out/'source.log','wb')
 server=sp.Popen([sys.executable,str(ROOT/'lab_server.py'),'--bind',a.ip,'--ffmpeg',a.ffmpeg,'--mediamtx',a.mediamtx,'--profile',a.profile,'--stop-file',str(stop.resolve()),'--out',str((out/'source').resolve())],stdout=serverlog,stderr=sp.STDOUT)
 def ready():
  if server.poll() is not None:raise RuntimeError('Source exited: source.log')
  try:
   d=status();return len(d['counts'])==(5 if a.profile=='360' else 10) and d['total']==0
  except Exception:return False
 if not until(ready,25):raise RuntimeError('Source not ready; check LAN IP and ports 8767/8554/8555/9997/9998')
 if a.mode in ('ffmpeg_surface','ffmpeg_sized'):
  pkg='test.halab.engines.codec';apk=ROOT/'apks/optimized-codec.apk'
  if 'Success' not in adb('install','-r',apk,timeout=120):raise RuntimeError('Codec APK install failed')
  save('apk-sha256.txt',hashlib.sha256(apk.read_bytes()).hexdigest()+' optimized-codec.apk')
  adb('shell','am','force-stop',pkg)
  for i in range(1,a.cycles+1):
   camera=(i-1)%5;token='physical-'+uuid.uuid4().hex[:12];observed=[];row={'cycle':i,'mode':a.mode,'profile':a.profile,'pass':False}
   try:
    if status()['total']!=0:raise RuntimeError('Previous RTSP reader still open')
    sample(pkg,'before',i);width,height=SIZES[a.profile]
    launch=adb('shell','am','start','-W','-n',pkg+'/test.halab.engines.Panel','--es','mode',a.mode,'--es','url',f'rtsp://{a.ip}:8554/cam{camera}','--es','token',token,'--ei','fixture_width',width,'--ei','fixture_height',height,'--ez','compare_surface','true','--ei','fixture_hold_seconds',a.hold)
    if 'Status: ok' not in launch:raise RuntimeError(launch)
    t=time.monotonic();sf=[];last_sample=0
    while time.monotonic()-t<a.hold+25:
     L=log('HALABENG');readers(camera,observed)
     if 'RESULT '+token+' ' in L:break
     if time.monotonic()-last_sample>=1.5:
      sample(pkg,'live',i);last_sample=time.monotonic()
      if 'WINDOW_START '+token in L:
       layers=adb('shell','dumpsys','SurfaceFlinger','--list',check=False)
       save(f'cycle-{i}-layers.txt',layers)
       for layer in layers.splitlines():
        if ('SurfaceView' in layer if a.mode=='ffmpeg_surface' else pkg in layer):
         # Preserve raw compositor evidence; do not count unknown layers as displayed FPS.
         sf.append({'layer':layer,'data':adb('shell','dumpsys','SurfaceFlinger','--latency', '"'+layer+'"',check=False)})
     time.sleep(.25)
    L=log('HALABENG');save(f'cycle-{i}-trace.txt',L);save(f'cycle-{i}-surfaceflinger.json',sf)
    m=re.search(r'RESULT '+re.escape(token)+r' (\S+) startup_ms=(-?\d+) fps=([\d.]+) frames=(\d+) release_ms=(\d+) released=(\w+) codec=(\S+)',L)
    if not m:raise RuntimeError('No result')
    dims=re.findall(r'OUTPUT_FORMAT '+re.escape(token)+r' (\d+)x(\d+)',L)
    row.update(reason=m[1],startup_ms=int(m[2]),output_submission_fps=float(m[3]),frames=int(m[4]),release_ms=int(m[5]),released=m[6]=='true',codec=m[7],dimensions=dims,direct='INPUT_PATH '+token+' direct' in L,display_fps='REVIEW_SURFACEFLINGER_OR_VISUAL',readers=observed)
    row['hold_verified']=row['frames']>=max(1,int(13.5*a.hold));row['released_readers']=bool(until(lambda:status()['total']==0,5));row['pass']=all([row['reason']=='played',row['hold_verified'],row['released'],row['released_readers'],row['direct'],[str(width),str(height)] in [list(x) for x in dims],row['output_submission_fps']>=13.5,row['release_ms']<=3000,0<=row['startup_ms']<=8000,any(d['total']==1 for d in observed),all(d['total']<=1 and all(v==0 or k.endswith('/cam'+str(camera)) for k,v in d['counts'].items()) for d in observed)])
   except Exception as e:row['error']=str(e)
   runs.append(row);write_rows();print(i,a.mode,'PASS (decoder only)' if row['pass'] else 'FAIL',flush=True)
   sample(pkg,'after',i)
   if not row['pass']:break
 else:
  hybrid=a.mode=='hybrid';pkg='test.halab.dashboard.'+('hybrid' if hybrid else 'integrated')
  run='physical-'+uuid.uuid4().hex[:12]
  extras=['--es','base','http://'+a.ip+':8767','--es','run',run]
  if not hybrid:extras+=['--ei','fixture_width',SIZES[a.profile][0],'--ei','fixture_height',SIZES[a.profile][1],'--ez','hardware_surface',str(a.renderer!='texture').lower(),'--ez','isolated_codec',str(a.renderer=='isolated').lower(),'--es','rtsp','rtsp://'+a.ip+':8554','--es','rtsp_cpu','rtsp://'+a.ip+(':'+'8554' if a.profile=='360' else ':8555'),'--es','decoder_test',a.mode]
  launch_apk('dashboard-'+('hybrid' if hybrid else 'integrated')+'.apk',pkg,'test.halab.dashboard.Panel',extras)
  def report():return get('/report?run='+run)
  def jpeg():return sum(e['kind']=='jpeg_drawn' for e in report()['events'])
  def toggle():
   old=report()['seq'];t=time.monotonic();tap(160,120)
   x=until(lambda:next((e for e in report()['events'] if e['kind']=='render' and e.get('seq')==old+1),None),5)
   return (x['t']-t)*1000 if x else None
  if not until(lambda:jpeg()>=1,25):raise RuntimeError('Initial JPEG grid not visible; verify LAN')
  screenshot('grid-before.png')
  print('Grid ready. If KitKat shows immersive confirmation, dismiss it on screen.',flush=True)
  time.sleep(3)
  n=jpeg()
  if status()['total']!=0 or not until(lambda:jpeg()>n,20):raise RuntimeError('JPEG-only idle gate failed')
  sample(pkg,'idle',0)
  for i in range(1,a.cycles+1):
   camera=(i-1)%5;token=f'?run={run} cycle={i}';row={'cycle':i,'mode':a.mode,'profile':a.profile,'pass':False};observed=[]
   try:
    if status()['total']!=0:raise RuntimeError('Previous RTSP reader still open')
    if hybrid:
     row['touch_ms']=toggle();row['pass']=row['touch_ms'] is not None and status()['total']==0;sample(pkg,'grid',i)
    else:
     n=jpeg();tap(136+250*camera,520);t=time.monotonic();last_sample=0
     def phase_data():
      L=log('MATLIVE')
      modes=re.findall(r'PRESENT '+re.escape(token)+r' mode=(\S+) codec=(\S+) phase_ms=(\d+)',L)
      end=re.search(r'(?m)\bMATLIVE\s*:\s*END '+re.escape(token)+r' reason=(\S+) fps=([\d.]+) frames=(\d+) release_ms=(-?\d+) clean=(\w+) direct=(\w+) codec=(\S+)',L)
      return L,modes,end
     expected={'normal':['MEDIACODEC'],'cpu':['CPU'],'fault_hw':['MEDIACODEC','CPU'],'recover':['MEDIACODEC','CPU','MEDIACODEC'],'fault_cpu':['MEDIACODEC','CPU'],'fault_process':['MEDIACODEC','CPU']}[a.mode]
     while time.monotonic()-t<35:
      L,modes,end=phase_data();readers(camera,observed)
      if end or (modes and (expected is None or [x[0] for x in modes]==expected)):break
      if time.monotonic()-last_sample>=2:sample(pkg,'opening',i);last_sample=time.monotonic()
      time.sleep(.25)
     if not modes:
      save(f'cycle-{i}-no-present-logcat.txt',adb('logcat','-d','-v','threadtime',check=False));screenshot(f'cycle-{i}-no-present.png');raise RuntimeError('No PRESENT marker')
     row['live_touch_ms']=None if a.mode=='fault_cpu' else toggle()
     if a.mode!='fault_cpu' and not end:
      if i==1:
       processes=adb('shell','ps',check=False);save('live-processes.txt',processes)
       save('live-device-nodes.txt',adb('shell','ls','-l','/dev',check=False))
       for line in processes.splitlines():
        fields=line.split()
        if len(fields)>2 and fields[1].isdigit() and (fields[-1].rsplit('/',1)[-1] in ('mediaserver','surfaceflinger') or fields[-1].startswith(pkg)):
         save('live-fd-'+fields[1]+'.txt',adb('shell','ls','-l','/proc/'+fields[1]+'/fd',check=False))
       save('live-kernel.txt',adb('shell','dmesg',check=False))
      until_t=time.monotonic()+a.hold
      while time.monotonic()<until_t:
       L,modes,end=phase_data();readers(camera,observed);sample(pkg,'live',i)
       if end:break
       time.sleep(1)
      if not end:
       tap(1110,715)
     L,modes,end=phase_data()
     end=until(lambda:phase_data()[2],15)
     L,modes,end=phase_data();save(f'cycle-{i}-trace.txt',L)
     if not end:raise RuntimeError('No exact MATLIVE END; PHASE_END is not terminal')
     switches=re.findall(r'SWITCH '+re.escape(token)+r' from=(\S+) to=(\S+) reason=([^\n]+)',L)
     releases=re.findall(r'RELEASE '+re.escape(token)+r' mode=(\S+) clean=(\w+)',L)
     phases=re.findall(r'PHASE_END '+re.escape(token)+r' mode=(\S+) frames=(\d+) fps=([\d.]+)',L)
     surfaces=re.findall(r'(SURFACE_READY|SURFACE_RETIRED) '+re.escape(token)+r' mode=(\S+)',L)
     first=re.search(r'FIRST '+re.escape(token)+r' startup_ms=(\d+) codec=(\S+)',L)
     actual=[x[0] for x in modes]
     row.update(presented_modes=modes,switches=switches,releases=releases,phases=phases,surface_events=surfaces,reason=end[1],fps_proxy=float(end[2]),frames=int(end[3]),release_ms=int(end[4]),clean=end[5]=='true',direct=end[6]=='true',codec=end[7],startup_ms=int(first[1]) if first else None,readers=observed)
     row['grid_returned']=bool(until(lambda:'GRID '+token in log('MATLIVE'),5));row['reader_cleared']=bool(until(lambda:status()['total']==0,5));row['jpeg_resumed']=bool(until(lambda:jpeg()>n,20));row['grid_touch_ms']=toggle()
     row['hardware_candidate']=any(x[0]=='MEDIACODEC' and re.search(r'^OMX\.(rk|rockchip)\.',x[1],re.I) for x in modes)
     row['surface_order_ok']=surfaces==[(ev,m) for m in actual for ev in ('SURFACE_READY','SURFACE_RETIRED')]
     expected_end='decode_error' if a.mode=='fault_cpu' else 'closed'
     cap_ok=all(d['total']<=1 and all(v==0 or k.endswith('/cam'+str(camera)) for k,v in d['counts'].items()) for d in observed)
     # normal may attempt an unavailable codec before CPU; failed phase is evidence, not HW success.
     sequence_ok=(actual==expected and row['surface_order_ok']) if expected is not None else bool(actual)
     cpu_ok=('CPU' not in actual or 'CPU_POSTED '+token in L)
     row['pass']=all([sequence_ok,cpu_ok,row['clean'],row['reason']==expected_end,row['grid_returned'],row['reader_cleared'],row['jpeg_resumed'],row['grid_touch_ms'] is not None,cap_ok,row['startup_ms'] is not None,row['startup_ms']<=8000,row['release_ms']<=8000,all(x[1]=='true' for x in releases),all(int(x[1])>=3 for x in phases),a.mode=='fault_cpu' or row['live_touch_ms'] is not None])
     row['input_dimensions']=re.findall(r'INPUT_SIZE '+re.escape(token)+r' width=(\d+) height=(\d+) requested=(\d+)',L)
     row['output_dimensions']=re.findall(r'OUTPUT_SIZE '+re.escape(token)+r' width=(\d+) height=(\d+)',L)
     row['presentation_source']=re.findall(r'PRESENT_SOURCE '+re.escape(token)+r' (\S+)',L)
     if a.mode=='normal':
      expected_dim=tuple(map(str,SIZES[a.profile]))
      row['hardware_gate']=row['hardware_candidate'] and bool(row['input_dimensions']) and all(tuple(x[:2])==expected_dim for x in row['input_dimensions']) and bool(row['output_dimensions']) and all(tuple(x)==expected_dim for x in row['output_dimensions'])
      row['pass'] &= row['hardware_gate']
     if a.mode=='fault_process':
      row['process_death_confirmed']='INJECT_PROCESS_DEATH '+token in L and 'ISOLATED_PROCESS_DIED '+token in L
      row['pass']=all([row['process_death_confirmed'],sequence_ok,cpu_ok,not row['clean'],row['reason']=='closed',row['grid_returned'],row['reader_cleared'],row['jpeg_resumed'],row['grid_touch_ms'] is not None,cap_ok,row['startup_ms'] is not None,row['startup_ms']<=8000,0<=row['release_ms']<=8000,row['live_touch_ms'] is not None])
     if a.mode=='fault_cpu':row['pass'] &= 0<=row['release_ms']<=8000
     if a.mode in ('normal','cpu'):
      row['fps_gate_15fps']=row['fps_proxy']>=13.5;row['pass'] &= row['fps_gate_15fps'] and row['release_ms']<=3000
     if i==1 or i%10==0:codec_evidence(f'cycle-{i}-codec.txt')
     sample(pkg,'after',i)
   except Exception as e:row['error']=str(e)
   runs.append(row);write_rows();print(i,a.mode,'PASS screen' if row['pass'] else 'FAIL',flush=True)
   if not row['pass']:break
  save('fixture-report.json',report())
 screenshot('after.png')
finally:
 if pkg:
  try:codec_evidence('codec-evidence.txt');save('media-player.txt',adb('shell','dumpsys','media.player',check=False));save('meminfo-after.txt',adb('shell','cat','/proc/meminfo'));adb('shell','am','force-stop',pkg,check=False)
  except Exception:pass
 if server:
  stop.touch()
  try:server.wait(timeout=45)
  except sp.TimeoutExpired:server.terminate();server.wait()
 if serverlog:serverlog.close()
 write_rows()
 save('summary.json',{'scope':'PHYSICAL_ARMV7','mode':a.mode,'profile':a.profile,'planned':a.cycles,'attempted':len(runs),'screen_pass':sum(bool(x['pass']) for x in runs),'hardware_candidate_cycles':sum(bool(x.get('hardware_candidate')) for x in runs),'hardware_verified':'REVIEW_VENDOR_LOGS','optical_latency':'NOT_MEASURED','qualification':'REVIEW_REQUIRED'})
 print('Results:',out,flush=True)
sys.exit(0 if len(runs)==a.cycles and all(r['pass'] for r in runs) else 1)
