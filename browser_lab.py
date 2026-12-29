#!/usr/bin/env python3
"""Qualify a single, explicitly opened live view after JPEG dashboard.
Real MediaMTX source removes ambiguity from on-demand exec producer startup."""
from adaptive_lab import *
from playwright.sync_api import sync_playwright
from urllib.parse import urlencode

COLLECT="""() => {let a=[];function scan(root){for(const x of root.querySelectorAll('*')){if(x.tagName==='VIDEO')a.push(x);if(x.shadowRoot)scan(x.shadowRoot)}}scan(document);return a.map(v=>({ready:v.readyState,w:v.videoWidth,h:v.videoHeight,t:v.currentTime,frames:v.getVideoPlaybackQuality().totalVideoFrames,dropped:v.getVideoPlaybackQuality().droppedVideoFrames,error:v.error?.message,paused:v.paused}))}"""
def case(pw,rig,cache,mode):
    k=rig.keys[0]; api=rig.relay[2];url=f'http://127.0.0.1:{api}/stream.html?'+urlencode({'src':k,'mode':mode})
    browser=pw.chromium.launch(executable_path=os.environ['LAB_CHROME'],headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--autoplay-policy=no-user-gesture-required'])
    context=browser.new_context(viewport={'width':1280,'height':800}); page=context.new_page()
    logs=[]; page.on('console',lambda m:logs.append(m.type+': '+m.text));page.on('pageerror',lambda e:logs.append(str(e)))
    page.on('requestfailed',lambda req:logs.append('request failed: '+req.url+' '+str(req.failure)))
    row={'site':rig.site,'test':'browser_'+mode,'streams':1,'browser_version':browser.version}
    try:
        # Navigate to cache origin so images are same-origin. A real user click creates one iframe.
        page.goto(cache.base+'/')
        page.set_content('<button id="open">Live</button><button id="close">Close</button><main id="grid">'+''.join(f'<img width="200" src="{cache.base}/jpeg/{x}">' for x in rig.keys)+'</main><div id="live"></div>')
        page.evaluate("""url=>{document.querySelector('#open').onclick=()=>{document.querySelector('#grid').hidden=true;const f=document.createElement('iframe');f.src=url;f.allow='autoplay';f.style='width:100%;height:720px;border:0';document.querySelector('#live').replaceChildren(f)};document.querySelector('#close').onclick=()=>{document.querySelector('#live').replaceChildren();document.querySelector('#grid').hidden=false}}""",url)
        page.wait_for_function("Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)")
        row['jpeg_count']=page.locator('img').count()
        row['codecs']=page.evaluate("""()=>({mse:MediaSource.isTypeSupported('video/mp4; codecs="avc1.42E01E"'),rtc:RTCRtpReceiver.getCapabilities('video').codecs.map(x=>x.mimeType)})""")
        print('H264_PREFLIGHT',json.dumps({'browser':browser.version,'site':rig.site,'mode':mode,'codecs':row['codecs']}),flush=True)
        if not row['codecs']['mse'] or 'video/h264' not in [x.lower() for x in row['codecs']['rtc']]:
            raise RuntimeError('H.264 unavailable in Chrome: refusing misleading playback measurement')
        start=time.monotonic();page.click('#open')
        frame=None;state=[]
        while time.monotonic()-start<20:
            frame=next((f for f in page.frames if '/stream.html' in f.url),None)
            if frame:
                state=frame.evaluate(COLLECT)
                if state and state[0]['frames']>0:break
            page.wait_for_timeout(200)
        row['startup_s']=round(time.monotonic()-start,3);row['before']=state
        if frame:
            t=time.monotonic();page.wait_for_timeout(5000);after=frame.evaluate(COLLECT);elapsed=time.monotonic()-t
            row['after']=after;row['fps']=round((after[0]['frames']-state[0]['frames'])/elapsed,2) if after and state else 0
            row['frame_dom']=frame.locator('body').inner_html()[:1800]
        else:row['fps']=0
        # Compare relay consumer counts before/after closing. Any remaining server consumer fails release test.
        def consumers():
            with urllib.request.urlopen(f'http://127.0.0.1:{api}/api/streams?src={k}',timeout=2) as res:
                d=json.load(res); return len(d.get('consumers') or [])
        row['consumers_during']=consumers()
        t=time.monotonic();page.click('#close')
        while consumers() and time.monotonic()-t<5:time.sleep(.1)
        row['release_s']=round(time.monotonic()-t,3);row['consumers_after']=consumers();row['iframes_after']=page.locator('iframe').count()
        row['pass']=row['fps']>=10 and row['consumers_during']>=1 and row['consumers_after']==0 and row['iframes_after']==0
    except Exception as e:row['error']=str(e);row['pass']=False
    finally:
        row['diagnostics']=logs[-30:];context.close();browser.close()
    print('BROWSER',json.dumps(row),flush=True);return row

def main():
    rows=[]
    with sync_playwright() as pw:
        for site,n,fps in [('site4',4,25),('site5',5,15)]:
            rig=CameraRig(site,n,fps);cache=None
            try:
                cache=Cache(rig);cache.visible('browser',True);cache.wait_ready()
                for mode in ('webrtc','mse'):
                    rows.append(case(pw,rig,cache,mode));(OUT/'browser.json').write_text(json.dumps(rows,indent=2))
            finally:
                if cache:cache.close()
                rig.close()
    if not rows or any(not r['pass'] for r in rows):sys.exit(1)
if __name__=='__main__':main()
