#!/usr/bin/env python3
"""Synthetic camera lab: isolated local listeners, measured RTSP transport and FFmpeg.
Startup is time to first reported frame, not glass-to-glass latency."""
import os, sys, json, time, subprocess as sp, socket, pathlib, concurrent.futures, statistics, signal, urllib.request, re, threading
ROOT=pathlib.Path.cwd()
TOOLS=ROOT/'.lab-tools'
OUT=ROOT/'results'; OUT.mkdir(exist_ok=True)
WORK=ROOT/'.lab-work'; WORK.mkdir(exist_ok=True)
FF=str(TOOLS/'ffmpeg'); GO=str(TOOLS/'go2rtc')
os.environ['PATH']=str(TOOLS)+':'+os.environ['PATH']
assert os.environ.get('GITHUB_ACTIONS')=='true' and os.uname().machine=='x86_64'
def run(args,timeout=120):
    p=sp.run(args,stdout=sp.PIPE,stderr=sp.PIPE,text=True,timeout=timeout)
    if p.returncode: raise RuntimeError(str(args[:6])+' '+p.stderr[-3000:])
    return p.stdout
def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0)); return s.getsockname()[1]
def fixture(name,w,h,fps,codec,rate,profile=None):
    path=WORK/(name+'.mp4')
    args=[FF,'-hide_banner','-loglevel','error','-y','-f','lavfi','-i',f'testsrc2=size={w}x{h}:rate={fps}','-t','4','-an','-threads','2','-c:v',codec,'-preset','ultrafast','-pix_fmt','yuv420p','-b:v',rate,'-g',str(fps),'-bf','0']
    if profile and codec=='libx264': args+=['-profile:v',profile,'-minrate',rate,'-maxrate',rate,'-bufsize',rate,'-x264-params',f'nal-hrd=cbr:force-cfr=1:scenecut=0:keyint={fps}:min-keyint={fps}']
    if codec=='libx265': args+=['-x265-params','pools=1:frame-threads=1:log-level=error']
    args+=[str(path)]
    run(args)
    return path
def server(name,streams,emulator=False):
    api,rtsp,rtc=port(),port(),port()
    config={'api':{'listen':f'127.0.0.1:{api}'},'rtsp':{'listen':f'127.0.0.1:{rtsp}'},'webrtc':{'listen':f'127.0.0.1:{rtc}','candidates':[f'127.0.0.1:{rtc}']},'streams':streams}
    if emulator:
        config['api']['origin']='*'
        config['webrtc'].update(candidates=[f'10.0.2.2:{rtc}'],ice_servers=[],filters={'networks':['udp4','tcp4']})
    if emulator: config['log']={'webrtc':'trace'}
    conf=WORK/(name+'.json'); conf.write_text(json.dumps(config))
    log=open(OUT/(name+'.log'),'w')
    p=sp.Popen([GO,'-config',str(conf)],stdout=log,stderr=sp.STDOUT,start_new_session=True)
    for _ in range(50):
        if p.poll() is not None: raise RuntimeError('go2rtc failed; check '+name+'.log')
        try:
            urllib.request.urlopen(f'http://127.0.0.1:{api}/api/streams',timeout=.4).close()
            return p,rtsp,api,log
        except Exception: time.sleep(.1)
    raise RuntimeError('go2rtc startup timeout')
def reader(url,transport,duration,decode=False):
    begin=time.monotonic(); first=None; frames=0; last=0
    args=[FF,'-hide_banner','-loglevel','error','-nostdin','-rtsp_transport',transport,'-timeout','5000000','-i',url,'-map','0:v:0','-an','-threads','1','-t',str(duration)]
    if not decode: args+=['-c:v','copy']
    args+=['-stats_period','0.1','-progress','pipe:1','-f','null','-']
    with open(OUT/'reader-errors.log','a') as err:
        p=sp.Popen(args,stdout=sp.PIPE,stderr=err,text=True)
        watchdog=threading.Timer(duration+15,lambda: p.kill() if p.poll() is None else None);watchdog.daemon=True;watchdog.start()
        try:
            for line in p.stdout:
                if line.startswith('frame='):
                    frames=int(line.split('=',1)[1])
                    if frames>0 and first is None: first=time.monotonic()-begin
                if line.startswith('out_time_us='):
                    try: last=int(line.split('=',1)[1])/1e6
                    except ValueError: pass
                if time.monotonic()-begin>duration+15: p.kill(); break
            rc=p.wait(timeout=5)
        finally:
            watchdog.cancel()
            if p.poll() is None: p.kill();p.wait()
    return {'transport':transport,'frames':frames,'media_seconds':last,'fps_media':round(frames/last,2) if last>0 else None,'startup_s':round(first,3) if first is not None else None,'elapsed_s':round(time.monotonic()-begin,3),'rc':rc}
def proc(pid):
    try:
        s=pathlib.Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        return int(s[11])+int(s[12]), int(s[21])*os.sysconf('SC_PAGE_SIZE')/1024**2
    except (OSError,ValueError,IndexError): return 0,0
def bench(scenario,label,urls,transport,relay_pid,origin_pid,duration=8):
    before_o,before_r=proc(origin_pid)[0],proc(relay_pid)[0]; start=time.monotonic()
    rss=[]; readings=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(urls)) as pool:
        futures=[pool.submit(reader,u,transport,duration) for u in urls]
        while not all(f.done() for f in futures):
            rss.append([proc(origin_pid)[1],proc(relay_pid)[1]])
            time.sleep(.25)
        for f in futures:
            try: readings.append(f.result())
            except Exception as e: readings.append({'error':str(e)})
    elapsed=time.monotonic()-start; hz=os.sysconf('SC_CLK_TCK')
    row={'site':scenario,'test':label,'transport':transport,'streams':len(urls),'readers':readings,
         'origin_cpu_percent':round((proc(origin_pid)[0]-before_o)/hz/elapsed*100,2),
         'relay_cpu_percent':round((proc(relay_pid)[0]-before_r)/hz/elapsed*100,2),
         'relay_peak_rss_mib':round(max([x[1] for x in rss] or [0]),2),
         'elapsed_s':round(elapsed,2)}
    row['pass']=all(x.get('rc')==0 and x.get('frames',0)>=duration*10 for x in readings)
    print(json.dumps(row),flush=True);return row
def stop(s):
    if s:
        p,_,_,log=s
        try: os.killpg(p.pid,signal.SIGTERM);p.wait(timeout=5)
        except (ProcessLookupError,sp.TimeoutExpired):
            if p.poll() is None: os.killpg(p.pid,signal.SIGKILL);p.wait()
        log.close()

