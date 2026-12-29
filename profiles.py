#!/usr/bin/env python3
"""Real browser playback on public CI; device and RF profiles are simulations."""
from adaptive_lab import CameraRig, Cache
from network_lab import mediamtx
from lab import OUT, WORK, FF, TOOLS, fixture, server, stop, proc
from browser_lab import COLLECT
from playwright.sync_api import sync_playwright
from pathlib import Path
from urllib.parse import urlencode
import argparse, json, os, random, statistics, subprocess as sp, threading, time, urllib.request
import psutil

PROFILES={
    'philips': dict(width=640,height=360,fps=15,rate='512k',viewport={'width':1280,'height':800},mobile=False,description='Desktop Chromium proxy only; not GeckoView 118/API19/RK3188'),
    'android': dict(width=1280,height=720,fps=20,rate='1500k',viewport={'width':412,'height':915},mobile=True,description='Chromium mobile viewport/touch proxy; not Android runtime'),
    'computer': dict(width=2560,height=1440,fps=25,rate='4000k',viewport={'width':1920,'height':1080},mobile=False,description='Actual Linux headless Chromium; not physical user PC')
}
# Per-packet delay/jitter/loss applied on loopback to BOTH client directions.
# Shared bidirectional rate, not independent radio uplink/downlink.
NETWORKS={
    'lan_reference':dict(delay=0,jitter=0,loss=0,rate=100),
    'wifi_simulated':dict(delay=8,jitter=3,loss=.1,rate=30),
    'lte_simulated':dict(delay=40,jitter=15,loss=.5,rate=8),
    '5g_simulated':dict(delay=15,jitter=5,loss=.1,rate=25)
}
HOOK="""(() => {
  const Base=window.RTCPeerConnection;
  window.labPeers=[];
  if(Base) window.RTCPeerConnection=class extends Base {
    constructor(...args){super(...args);window.labPeers.push(this)}
  };
})()"""
DETAIL="""async () => {
  const videos=[]; function scan(r){for(const x of r.querySelectorAll('*')){
    if(x.tagName==='VIDEO')videos.push(x);if(x.shadowRoot)scan(x.shadowRoot)
  }} scan(document);
  const inbound=[];
  for(const p of window.labPeers||[]) {
    const stats=await p.getStats();
    for(const s of stats.values()) if(s.type==='inbound-rtp'&&(s.kind==='video'||s.mediaType==='video')){
      const c=stats.get(s.codecId);
      inbound.push({codec:c?.mimeType,bytes:s.bytesReceived,frames:s.framesDecoded,
        jitter:s.jitter,packetsLost:s.packetsLost,jitterBufferDelay:s.jitterBufferDelay,
        jitterBufferEmittedCount:s.jitterBufferEmittedCount});
    }
  }
  return {rtc:inbound,video:videos.map(v=>({srcObject:!!v.srcObject,blob:v.src.startsWith('blob:'),
    buffered:v.buffered.length?v.buffered.end(v.buffered.length-1)-v.currentTime:null}))};
}"""
def dump(path,data):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,indent=2));temp.replace(path)
def tc(*args):
    return sp.check_output(['sudo','tc',*args],text=True,stderr=sp.STDOUT,timeout=10)
class Net:
    def __init__(self,ports,model):
        self.ports=ports; self.model=model
    def __enter__(self):
        try:
            tc('qdisc','add','dev','lo','root','handle','1:','prio','bands','3','priomap',*(['0']*16))
            self.active=True
            m=self.model
            options=['limit','10000','rate',str(m['rate'])+'mbit']
            if m['delay']:
                options+=['delay',str(m['delay'])+'ms',str(m['jitter'])+'ms','distribution','normal']
            if m['loss']: options+=['loss',str(m['loss'])+'%']
            tc('qdisc','add','dev','lo','parent','1:3','handle','30:','netem',*options)
            for i,p in enumerate(self.ports):
                for j,side in enumerate(('sport','dport')):
                    tc('filter','add','dev','lo','protocol','ip','parent','1:','prio',str(10+i*2+j),'u32','match','ip',side,str(p),'0xffff','flowid','1:3')
            return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def stats(self):
        rows=json.loads(tc('-s','-j','qdisc','show','dev','lo'))
        row=next(x for x in rows if x.get('handle')=='30:')
        return {k:row.get(k,row.get('stats',{}).get(k)) for k in ('bytes','packets','drops','overlimits')}
    def __exit__(self,*args):
        if getattr(self,'active',False):tc('qdisc','del','dev','lo','root')
def delta(a,b):
    return {k:b[k]-a[k] if isinstance(a[k],int) and isinstance(b[k],int) else None for k in a}
class Rig(CameraRig):
    def __init__(self,p):
        self.site='profiles';self.keys=['cam'+str(i) for i in range(5)]
        self.publishers=[];self.origin=self.relay=None
        try:
            self.origin=mediamtx()
            keys=self.keys+['hevc']
            self.urls={k:f'rtsp://127.0.0.1:{self.origin[1]}/{k}' for k in keys}
            avc=fixture('profile-avc',p['width'],p['height'],p['fps'],'libx264',p['rate'],'baseline')
            hevc=fixture('profile-hevc',p['width'],p['height'],p['fps'],'libx265',p['rate'])
            self.media={}
            for name,path in [('h264',avc),('h265',hevc)]:
                self.media[name]=json.loads(sp.check_output([str(TOOLS/'ffprobe'),'-v','error','-show_streams','-show_format','-of','json',str(path)],text=True))
                assert self.media[name]['streams'][0]['codec_name']==('h264' if name=='h264' else 'hevc')
            for k,url in self.urls.items():
                log=open(OUT/f'publisher-{k}.log','w')
                q=sp.Popen([FF,'-hide_banner','-loglevel','error','-re','-stream_loop','-1','-i',str(hevc if k=='hevc' else avc),'-c','copy','-f','rtsp','-rtsp_transport','tcp',url],stdout=log,stderr=sp.STDOUT,start_new_session=True)
                self.publishers.append((q,0,0,log))
            time.sleep(2)
            if any(q[0].poll() is not None for q in self.publishers):raise RuntimeError('publisher exited')
            self.relay=server('profile-relay',self.urls)
            self.rtc_port=int(json.loads((WORK/'profile-relay.json').read_text())['webrtc']['listen'].split(':')[-1])
        except BaseException:self.close();raise
def consumers(rig):
    with urllib.request.urlopen(f'http://127.0.0.1:{rig.relay[2]}/api/streams',timeout=5) as r:
        return sum(len(x.get('consumers') or []) for x in json.load(r).values())
class Resources:
    """Observed Chrome descendants of the Python/Playwright process. CPU is one-core percent;
       RSS sums shareable pages; PSS is preferable. Exited processes may be undercounted."""
    def __init__(self,relay_pid):
        self.relay_pid=relay_pid;self.rows=[];self.done=threading.Event()
    def sample(self):
        processes={}
        for p in psutil.Process().children(recursive=True):
            try:
                if 'chrome' not in p.name().lower():continue
                c=p.cpu_times();m=p.memory_full_info()
                processes[str(p.pid)+':'+str(p.create_time())]=[c.user+c.system,m.rss,getattr(m,'pss',None)]
            except (psutil.Error,OSError):pass
        ticks,rss=proc(self.relay_pid)
        self.rows.append({'time':time.monotonic(),'chrome':processes,'relay_ticks':ticks,'relay_rss_mib':rss})
    def __enter__(self):
        self.sample()
        def loop():
            while not self.done.wait(.5):self.sample()
        self.thread=threading.Thread(target=loop,daemon=True);self.thread.start();return self
    def __exit__(self,*args):
        self.done.set();self.thread.join();self.sample()
    def summary(self):
        rows=self.rows;elapsed=rows[-1]['time']-rows[0]['time']
        cpu=sum(sum(max(0,b['chrome'][k][0]-a['chrome'][k][0]) for k in a['chrome'].keys()&b['chrome'].keys()) for a,b in zip(rows,rows[1:]))
        pss=[sum(v[2] for v in x['chrome'].values())/1048576 for x in rows if x['chrome'] and all(v[2] is not None for v in x['chrome'].values())]
        return dict(samples=len(rows),duration_s=elapsed,chrome_cpu_pct_one_core=100*cpu/elapsed if elapsed and any(x['chrome'] for x in rows) else None,
            chrome_peak_sum_rss_mib=max((sum(v[1] for v in x['chrome'].values())/1048576 for x in rows if x['chrome']),default=None),
            chrome_peak_pss_mib=max(pss,default=None),relay_cpu_pct_one_core=100*(rows[-1]['relay_ticks']-rows[0]['relay_ticks'])/os.sysconf('SC_CLK_TCK')/elapsed if elapsed else None,
            relay_peak_rss_mib=max(x['relay_rss_mib'] for x in rows))
def grid(page,cache,rig,n):
    page.goto(cache.base+'/')
    page.set_content('<button id="open">Live</button><button id="close">Close</button><main id="grid">'+''.join(f'<img width="180" data-url="{cache.base}/jpeg/{k}">' for k in rig.keys[:n])+'</main><div id="live"></div>')
    page.evaluate("""() => {
      window.refresh=()=>{for(const i of document.images)i.src=i.dataset.url+'?t='+Date.now()};
      window.refresh();window.timer=setInterval(window.refresh,15000);
      window.openLive=url=>{clearInterval(window.timer);document.querySelector('#grid').hidden=true;
        const f=document.createElement('iframe');f.src=url;f.allow='autoplay';
        f.style='width:100%;height:75vh;border:0';document.querySelector('#live').replaceChildren(f)};
      document.querySelector('#close').onclick=()=>{document.querySelector('#live').replaceChildren();
        document.querySelector('#grid').hidden=false};
    }""")
    page.wait_for_function("Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)",timeout=12000)
def jpeg_trial(page,cache,rig,n,net):
    payload0=cache.sent; before=net.stats(); times=[]; violations=[]; resource=Resources(rig.relay[0].pid)
    page.on('request',lambda r:times.append((time.monotonic(),r.url)) if '/jpeg/' in r.url else None)
    with resource:
        grid(page,cache,rig,n)
        t=time.monotonic()
        while time.monotonic()-t<31:
            if consumers(rig)!=0:violations.append('live consumer while grid visible')
            if page.locator('iframe,video').count():violations.append('live DOM while grid visible')
            page.wait_for_timeout(500)
    page.evaluate('clearInterval(window.timer)')
    by={k:[t for t,u in times if '/jpeg/'+k+'?' in u] for k in rig.keys[:n]}
    intervals=[b-a for ts in by.values() for a,b in zip(ts,ts[1:])]
    return {'camera_count':n,'jpeg_count':len(times),'intervals_s':intervals,'jpeg_payload_bytes':cache.sent-payload0,
        'netem_delta':delta(before,net.stats()),'resources':resource.summary(),'violations':violations,
        'pass':not violations and all(len(ts)==3 for ts in by.values()) and all(14<=i<=16 for i in intervals)}
def playback(page,rig,p,codec,mode,net):
    k='cam0' if codec=='h264' else 'hevc'
    url=f'http://127.0.0.1:{rig.relay[2]}/stream.html?'+urlencode({'src':k,'mode':mode})
    sockets=[]; logs=[]
    page.on('console',lambda m:logs.append(m.type+': '+m.text))
    page.on('pageerror',lambda e:logs.append(str(e)))
    def ws(w):
        w.on('framereceived',lambda data:sockets.append(len(data) if isinstance(data,bytes) else 0))
    page.on('websocket',ws)
    row={'codec':codec,'mode':mode,'before_consumers':consumers(rig)}
    page.evaluate("url=>document.querySelector('#open').onclick=()=>window.openLive(url)",url)
    before=net.stats();resource=Resources(rig.relay[0].pid)
    try:
        with resource:
            start=time.monotonic();page.click('#open')
            frame=None;state=[]
            while time.monotonic()-start<15:
                frame=next((f for f in page.frames if '/stream.html' in f.url),None)
                if frame:
                    state=frame.evaluate(COLLECT)
                    if state and state[0]['frames']>0:break
                page.wait_for_timeout(200)
            played=bool(state and state[0]['frames']>0)
            row['startup_ms']=round((time.monotonic()-start)*1000) if played else None
            row['initial_video']=state
            if played:
                row['initial_transport']=frame.evaluate(DETAIL)
                t=time.monotonic()
                page.wait_for_timeout(5000)
                final=frame.evaluate(COLLECT);elapsed=time.monotonic()-t
                row['fps']=(final[0]['frames']-state[0]['frames'])/elapsed
                row['dropped_frames']=final[0]['dropped']-state[0]['dropped']
                row['final_video']=final;row['transport']=frame.evaluate(DETAIL)
                rtc=row['transport']['rtc'];video=row['transport']['video']
                expected='video/h264' if codec=='h264' else 'video/h265'
                row['mode_verified']=bool(video and ((mode=='webrtc' and video[0]['srcObject'] and any((x.get('codec') or '').lower()==expected for x in rtc)) or (mode=='mse' and video[0]['blob'] and not video[0]['srcObject'] and not rtc)))
                row['rtc_inbound_video_bytes']=sum(x.get('bytes') or 0 for x in rtc) if rtc else None
            else:row['fps']=None;row['mode_verified']=False
            row['during_consumers']=consumers(rig)
            t=time.monotonic();page.click('#close')
            while consumers(rig) and time.monotonic()-t<6:page.wait_for_timeout(100)
            row['release_ms']=round((time.monotonic()-t)*1000)
            row['after_consumers']=consumers(rig);row['after_iframes']=page.locator('iframe').count()
            row['pass']=bool(played and row['mode_verified'] and row['fps']>=.75*p['fps'] and row['before_consumers']==0 and row['during_consumers']==1 and row['after_consumers']==0 and row['after_iframes']==0)
            row['status']='pass' if row['pass'] else ('not_played_or_unsupported' if not played else 'failed_gate')
    except Exception as e:
        row.update(status='test_error',error=repr(e));row['pass']=False
    finally:
        row['resources']=resource.summary();row['netem_delta']=delta(before,net.stats())
        row['websocket_binary_payload_bytes']=sum(sockets);row['logs']=logs[-20:]
        print('PLAYBACK',json.dumps(row),flush=True)
    return row
def main():
    parser=argparse.ArgumentParser();parser.add_argument('profile',choices=PROFILES);args=parser.parse_args()
    p=PROFILES[args.profile];rig=Rig(p);cache=None
    result={'profile':args.profile,'device_model':p,'network_models':NETWORKS,
        'evidence':{'playback':'measured on GitHub Ubuntu x64 with synthetic RTSP sources and real go2rtc/Chromium',
                    'device':'proxy; hardware decoding not certified','network':'actual traffic under synthetic netem, no radio/Internet/NAT/TURN',
                    'latency':'startup/release only, not camera-to-screen latency','transfer':'netem total bidirectional bytes including control probes, plus observed ws/RTC payload; no carrier billing estimate'},'media':rig.media,'networks':{}}
    path=OUT/'profiles.json';dump(path,result)
    try:
        cache=Cache(rig);cache.visible('profiles',True);cache.wait_ready(timeout=40)
        cache_port=cache.server.server_port
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ['LAB_CHROME'],headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--autoplay-policy=no-user-gesture-required'])
            try:
                result['browser_version']=browser.version
                for name,model in NETWORKS.items():
                    entry={'jpeg':None,'live':[]}
                    result['networks'][name]=entry
                    with Net([rig.relay[2],rig.rtc_port,cache_port],model) as net:
                        def context():
                            c=browser.new_context(viewport=p['viewport'],is_mobile=p['mobile'],has_touch=p['mobile'])
                            c.add_init_script(HOOK);return c
                        c=context()
                        try:
                            entry['jpeg']=jpeg_trial(c.new_page(),cache,rig,5,net)
                        finally:c.close()
                        dump(path,result)
                        cases=[(codec,mode,rep) for rep in (1,2) for codec in ('h264','h265') for mode in ('webrtc','mse')]
                        random.Random(118).shuffle(cases)
                        for codec,mode,rep in cases:
                            c=context()
                            try:
                                page=c.new_page();grid(page,cache,rig,5)
                                row=playback(page,rig,p,codec,mode,net);row['rep']=rep
                                entry['live'].append(row)
                            finally:c.close()
                            dump(path,result)
                        entry['qdisc_final']=net.stats()
                        if not entry['qdisc_final'].get('bytes'):raise RuntimeError('netem traffic counter absent or zero')
                    dump(path,result)
            finally:browser.close()
        # Capability failure for H265 is a result, not a harness failure.
        result['completed']=True;result['case_count']=sum(len(x['live']) for x in result['networks'].values())
        result['qualification_pass']=result['case_count']==32 and all(e['jpeg']['pass'] and all(r['status']!='test_error' for r in e['live']) for e in result['networks'].values()) and any(r['pass'] for r in result['networks']['lan_reference']['live'] if r['codec']=='h264')
        dump(path,result)
        print('PROFILE_RESULT',json.dumps({'profile':args.profile,'case_count':result['case_count'],'qualification_pass':result['qualification_pass']}),flush=True)
        return 0 if result['qualification_pass'] else 1
    finally:
        if cache:cache.close()
        rig.close()
if __name__=='__main__':raise SystemExit(main())
