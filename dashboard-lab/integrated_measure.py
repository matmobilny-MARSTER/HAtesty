#!/usr/bin/env python3
"""Integrated dashboard + actual RTSP decode on API19 x86; never physical VPU evidence."""
import argparse,json,re,statistics,subprocess as sp,time,uuid,sys,shutil
from pathlib import Path
from urllib.request import urlopen
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from lab import fixture,server,stop,FF
from network_lab import mediamtx
PKG="test.halab.dashboard.integrated"
def main():
 p=argparse.ArgumentParser()
 p.add_argument("--out",required=True);p.add_argument("--cgroup",required=True);p.add_argument("--quota",type=int,required=True);p.add_argument("--cycles",type=int,default=10)
 p.add_argument("--renderer",choices=("texture","surface","isolated"),default="texture")
 p.add_argument("--scenario",choices=("mediacodec","cpu","fault_hw","recover","fault_cpu","normal"),default="mediacodec")
 p.add_argument("--profile",choices=("360p15","720p15","720p25","1080p15","1080p25"),default="360p15")
 a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
 w,h,target_fps,bitrate={"360p15":(640,360,15,"512k"),"720p15":(1280,720,15,"1500k"),"720p25":(1280,720,25,"2500k"),"1080p15":(1920,1080,15,"3000k"),"1080p25":(1920,1080,25,"4500k")}[a.profile]
 requested=262144 if w*h<=640*360 else 524288 if w*h<=1280*720 else 1048576
 def adb(*args,timeout=20):
  return sp.run(["adb","-s","emulator-5554",*map(str,args)],capture_output=True,text=True,check=True,timeout=timeout).stdout.replace("\r","")
 def tap(x,y):adb("shell","input","touchscreen","tap",x,y)
 def log():return adb("logcat","-d","-v","threadtime","-s","MATLIVE:I","MATDASH:I")
 def report():return json.load(urlopen("http://127.0.0.1:8767/report?run="+run,timeout=4))
 def wait(fn,seconds=8):
  end=time.monotonic()+seconds
  while time.monotonic()<end:
   x=fn()
   if x:return x
   time.sleep(.15)
  return None
 def pss(pkg):
  m=re.search(r"(?m)^\s*TOTAL\s+(\d+)",adb("shell","dumpsys","meminfo",pkg))
  return int(m[1]) if m else None
 def cpu():
  return int(dict(x.split() for x in (Path(a.cgroup)/"cpu.stat").read_text().splitlines())["usage_usec"])
 def screenshot(name):
  adb("shell","screencap","-p","/data/local/tmp/mat-integrated.png")
  adb("pull","/data/local/tmp/mat-integrated.png",out/name)
 def consumer_count():
  data=json.load(urlopen(f"http://127.0.0.1:{relay[2]}/api/streams",timeout=3))
  return sum(len(x.get("consumers") or []) for x in data.values())
 def selected_count(key):
  data=json.load(urlopen(f"http://127.0.0.1:{relay[2]}/api/streams",timeout=3))
  return len(data[key].get("consumers") or [])
 def jpeg_rounds():return sum(e["kind"]=="jpeg_drawn" for e in report()["events"])
 def toggle():
  old=report()["seq"];t=time.monotonic();tap(160,120)
  data=wait(lambda:next((e for e in report()["events"] if e["kind"]=="render" and e.get("seq")==old+1),None),4)
  return (data["t"]-t)*1000 if data else None
 assert adb("shell","getprop","ro.build.version.sdk").strip()=="19"
 assert "x86" in adb("shell","getprop","ro.product.cpu.abi")
 assert a.quota in (100,200)
 q,period=(Path(a.cgroup)/"cpu.max").read_text().split()
 assert int(q)*100//int(period)==a.quota
 origin=relay=None;pubs=[];rows=[];run="integrated-"+uuid.uuid4().hex[:12]
 try:
  origin=mediamtx()
  sample=fixture("integrated_h264_"+a.profile,w,h,target_fps,"libx264",bitrate,"baseline")
  urls={f"cam{i}":f"rtsp://127.0.0.1:{origin[1]}/cam{i}" for i in range(5)}
  for key,url in urls.items():
   f=open(out/(key+".log"),"w")
   proc=sp.Popen([FF,"-nostdin","-hide_banner","-loglevel","error","-re","-stream_loop","-1","-i",str(sample),"-c","copy","-f","rtsp","-rtsp_transport","tcp",url],stdout=f,stderr=sp.STDOUT)
   pubs.append((proc,f))
  time.sleep(3)
  if any(p.poll() is not None for p,f in pubs):raise RuntimeError("RTSP publisher failed")
  relay=server("integrated_relay_"+str(a.quota),urls,emulator=True)
  adb("shell","am","force-stop",PKG)
  assert "Success" in adb("install","-r","results/apks/dashboard-integrated.apk",timeout=120)
  adb("logcat","-c")
  launch=adb("shell","am","start","-W","-n",PKG+"/test.halab.dashboard.Panel","--es","base","http://10.0.2.2:8767","--es","run",run,"--es","rtsp",f"rtsp://10.0.2.2:{relay[1]}","--es","decoder_test",a.scenario,"--ei","fixture_width",w,"--ei","fixture_height",h,"--ez","hardware_surface",str(a.renderer!="texture").lower(),"--ez","isolated_codec",str(a.renderer=="isolated").lower())
  (out/"launch.txt").write_text(launch);assert "Status: ok" in launch
  if not wait(lambda:jpeg_rounds()>=1,25):raise RuntimeError("initial grid missing")
  time.sleep(3)
  screenshot("grid-before.png")
  # Existing renderer comparison already confirms immersive prompt. Check here too.
  from PIL import Image
  with Image.open(out/"grid-before.png") as im:
   rgb=im.convert("RGB")
   if all(all(abs(c-t)<=8 for c,t in zip(rgb.getpixel(xy),(100,177,234))) for xy in [(500,50),(700,130),(770,150)]):
    tap(738,140);time.sleep(2)
  # Assert idle JPEG-only behavior over at least one full refresh period.
  n=jpeg_rounds();baseline=pss(PKG)
  idle_ok=consumer_count()==0 and bool(wait(lambda:jpeg_rounds()>n,20)) and consumer_count()==0
  if not idle_ok:raise RuntimeError("idle JPEG gate failed")
  def sized_evidence(L,token,row,expected_phases):
   t=re.escape(token)
   sizes=re.findall(r"INPUT_SIZE "+t+r" width=(\d+) height=(\d+) requested=(\d+)",L)
   caps=re.findall(r"INPUT_CAPACITY "+t+r" actual=(\d+)",L)
   outputs=re.findall(r"OUTPUT_SIZE "+t+r" width=(\d+) height=(\d+)",L)
   sizes=[list(map(int,x)) for x in sizes];caps=list(map(int,caps));outputs=[list(map(int,x)) for x in outputs]
   row.update(input_sizes=sizes,input_capacities=caps,output_sizes=outputs)
   # When Rockchip is absent, normal mode never opens MediaCodec. CPU-only uses no MediaCodec buffers.
   row["sized_ok"]=(len(sizes)==expected_phases and all(x==[w,h,requested] for x in sizes)
     and len(caps)==expected_phases and all(x>0 for x in caps)
     and (len(outputs)>=expected_phases if expected_phases else not outputs) and all(x==[w,h] for x in outputs))
   return row["sized_ok"]
  def fault_cycle(i,camera,token,row):
   scenario=a.scenario
   expected={"cpu":["CPU"],"normal":["CPU"],"fault_hw":["MEDIACODEC","CPU"],"recover":["MEDIACODEC","CPU","MEDIACODEC"],"fault_cpu":["MEDIACODEC","CPU"]}[scenario]
   jpeg_before=jpeg_rounds();start=time.monotonic();c0=cpu();tap(136+250*camera,520)
   samples=[];apps=[];media=[];touch=None
   def ended(L):
    return re.search(r"(?m)\bMATLIVE\s*:\s*END "+re.escape(token)+r" reason=",L) is not None
   def trace():
    L=log()
    modes=re.findall(r"PRESENT "+re.escape(token)+r" mode=(\S+) codec=(\S+) phase_ms=(\d+)",L)
    return L,modes
   def sample():
    data=json.load(urlopen(f"http://127.0.0.1:{relay[2]}/api/streams",timeout=3))
    n=sum(len(v.get("consumers") or []) for v in data.values());sel=len(data[f"cam{camera}"].get("consumers") or [])
    samples.append((n,sel))
    v=pss(PKG);m=pss("mediaserver")
    if v is not None:apps.append(v)
    if m is not None:media.append(m)
   deadline=time.monotonic()+32
   L,modes=trace()
   while time.monotonic()<deadline:
    L,modes=trace();sample()
    actual=[m[0] for m in modes]
    if actual==expected or actual!=expected[:len(actual)] or ended(L):break
    time.sleep(.15)
   L,modes=trace()
   reached=[m[0] for m in modes]==expected
   row["expected_phase_reached"]=reached
   if scenario!="fault_cpu" and reached and not ended(L):
    touch=toggle();until=time.monotonic()+3
    while time.monotonic()<until:sample();time.sleep(.15)
    screenshot("live-"+str(i)+".png")
   # Close even if the expected decoder sequence failed. Do NOT convert a
   # failed sequence into PASS; preserve evidence of the separate cleanup.
   L,modes=trace()
   if scenario=="fault_cpu" and not ended(L):
    wait(lambda:ended(log()),8)
   L,modes=trace()
   reached=[m[0] for m in modes]==expected
   row["expected_phase_reached"]=reached
   row["natural_end"]=ended(L)
   if not row["natural_end"]:
    tap(1110,715)
    row["stop_seen"]=bool(wait(lambda:"STOP "+token in log() or ended(log()),3))
    if not row["stop_seen"]:
     tap(1110,715)
     row["close_retried"]=True
   end=wait(lambda:re.search(r"(?m)\bMATLIVE\s*:\s*END "+re.escape(token)+r" reason=(\S+) fps=([\d.]+) frames=(\d+) release_ms=(-?\d+) clean=(\w+) direct=(\w+) codec=(\S+)",log()),15)
   L,modes=trace()
   (out/("cycle-"+str(i)+"-trace.txt")).write_text(L)
   if not end:
    row.update(presented_modes=modes,last_log=L[-5000:])
    screenshot("no-release-"+str(i)+".png")
    (out/("cycle-"+str(i)+"-window.txt")).write_text(adb("shell","dumpsys","window"))
    raise RuntimeError("no release result after explicit close")

   switches=re.findall(r"SWITCH "+re.escape(token)+r" from=(\S+) to=(\S+) reason=([^\n]+)",L)
   releases=re.findall(r"RELEASE "+re.escape(token)+r" mode=(\S+) clean=(\w+)",L)
   phases=re.findall(r"PHASE_END "+re.escape(token)+r" mode=(\S+) frames=(\d+) fps=([\d.]+)",L)
   first=re.search(r"FIRST "+re.escape(token)+r" startup_ms=(\d+) codec=(\S+)",L)
   actual=[x[0] for x in modes]
   expected_switches={"cpu":[],"normal":[("MEDIACODEC","CPU")],"fault_hw":[("MEDIACODEC","CPU")],"recover":[("MEDIACODEC","CPU"),("CPU","MEDIACODEC")],"fault_cpu":[("MEDIACODEC","CPU")]}[scenario]
   # A release marker must precede every switch. Verify event order, not merely presence.
   event_re=r"(RELEASE|SWITCH) "+re.escape(token)+r" (?:mode=|from=)(\S+)"
   events=re.findall(event_re,L)
   order_ok=all(j>0 and events[j-1]==("RELEASE",x[1]) for j,x in enumerate(events) if x[0]=="SWITCH")
   ready=re.findall(r"SURFACE_READY "+re.escape(token)+r" mode=(\S+)",L)
   retired=re.findall(r"SURFACE_RETIRED "+re.escape(token)+r" mode=(\S+)",L)
   surfaces_ok=ready==expected and retired==expected
   surface_events=re.findall(r"(SURFACE_READY|SURFACE_RETIRED) "+re.escape(token)+r" mode=(\S+)",L)
   surfaces_ok &= surface_events==[(event,m) for m in expected for event in ("SURFACE_READY","SURFACE_RETIRED")]
   row.update(scenario=scenario,presented_modes=modes,switches=switches,releases=releases,phases=phases,
    surfaces_ready=ready,surfaces_retired=retired,surface_order_ok=surfaces_ok,
    release_before_switch=order_ok,cpu_posted="CPU_POSTED "+token in L,
    reason=end[1],fps=float(end[2]),frames=int(end[3]),release_ms=int(end[4]),clean=end[5]=="true",direct=end[6]=="true",
    startup_ms=int(first[1]) if first else None,codec=first[2] if first else None,
    max_consumers=max((n for n,_ in samples),default=0),selected_only=all(n==sel for n,sel in samples),
    live_app_pss_peak_kib=max(apps,default=None),live_mediaserver_pss_peak_kib=max(media,default=None),
    live_touch_ms=touch,host_cpu_pct_one_core=(cpu()-c0)/1e6/(time.monotonic()-start)*100)
   row["grid_returned"]=bool(wait(lambda:"GRID "+token in log(),5))
   row["consumer_cleared"]=bool(wait(lambda:consumer_count()==0,5))
   row["jpeg_resumed"]=bool(wait(lambda:jpeg_rounds()>jpeg_before,10))
   row["after"]=consumer_count();row["post_close_pss_kib"]=pss(PKG);row["grid_touch_ms"]=toggle()
   row["pass"]=all([sized_evidence(L,token,row,expected.count("MEDIACODEC")),reached,actual==expected,surfaces_ok,[(x[0],x[1]) for x in switches]==expected_switches,order_ok,
    row["cpu_posted"],row["clean"],all(x[1]=="true" for x in releases),row["selected_only"],
    (row["max_consumers"]<=1 if scenario=="fault_cpu" else row["max_consumers"]==1),row["consumer_cleared"],row["after"]==0,row["grid_returned"],row["jpeg_resumed"],
    row["grid_touch_ms"] is not None,row["startup_ms"] is not None,
    [x[0] for x in phases]==expected and all(int(x[1])>=3 for x in phases),
    row["reason"]==("decode_error" if scenario=="fault_cpu" else "closed"),
    (row["natural_end"] if scenario=="fault_cpu" else (not row["natural_end"] and row.get("stop_seen",False) and not row.get("close_retried",False) and touch is not None and 0<=row["release_ms"]<=8000))])
   return row
  for i in range(1,a.cycles+1):
   camera=(i-1)%5;token=f"?run={run} cycle={i}"
   row={"cycle":i,"camera":camera,"quota_pct":a.quota,"scope":"X86_API19_PROXY","profile":a.profile,"width":w,"height":h,"target_fps":target_fps,"pass":False,"before":consumer_count(),"idle_pss_kib":pss(PKG)}
   if a.scenario!="mediacodec":
    try:
     if row["before"]!=0:raise RuntimeError("prior live consumer")
     fault_cycle(i,camera,token,row)
    except Exception as e:
     row["error"]=str(e)
     (out/("cycle-"+str(i)+"-error-logcat.txt")).write_text(log())
    rows.append(row);print("FALLBACK_CYCLE",json.dumps(row),flush=True);(out/"cycles.json").write_text(json.dumps(rows,indent=2))
    if not row["pass"]:break
    continue
   try:
    if row["before"]!=0:raise RuntimeError("prior live consumer")
    start=time.monotonic();c0=cpu();tap(136+250*camera,520)
    first=wait(lambda:re.search(r"FIRST "+re.escape(token)+r" startup_ms=(\d+) codec=(\S+)",log()),10)
    if not first:
     (out/("cycle-"+str(i)+"-no-first-logcat.txt")).write_text(log())
     screenshot("no-first-"+str(i)+".png")
     (out/("cycle-"+str(i)+"-window.txt")).write_text(adb("shell","dumpsys","window"))
     raise RuntimeError("no first presented frame")
    row.update(startup_ms=int(first[1]),codec=first[2])
    if i==1:screenshot("live.png")
    # Keep dashboard interactive while live video plays.
    row["live_touch_ms"]=toggle()
    begin=time.monotonic();max_clients=0;selected_ok=True;apps=[];media=[]
    while time.monotonic()-begin<4:
     n=consumer_count();max_clients=max(max_clients,n)
     selected_ok &= (n==1 and selected_count(f"cam{camera}")==1)
     v=pss(PKG);m=pss("mediaserver")
     if v is not None:apps.append(v)
     if m is not None:media.append(m)
     time.sleep(.25)
    row.update(max_consumers=max_clients,selected_only=selected_ok,live_app_pss_peak_kib=max(apps,default=None),live_mediaserver_pss_peak_kib=max(media,default=None))
    jpeg_before=jpeg_rounds();tap(1110,715)
    end=wait(lambda:re.search(r"(?m)\bMATLIVE\s*:\s*END "+re.escape(token)+r" reason=(\S+) fps=([\d.]+) frames=(\d+) release_ms=(-?\d+) clean=(\w+) direct=(\w+) codec=(\S+)",log()),8)
    if not end:raise RuntimeError("no release result")
    row.update(reason=end[1],fps=float(end[2]),frames=int(end[3]),release_ms=int(end[4]),clean=end[5]=="true",direct=end[6]=="true")
    row["host_cpu_pct_one_core"]=(cpu()-c0)/1e6/(time.monotonic()-start)*100
    returned=wait(lambda:"GRID "+token in log(),4)
    row["grid_returned"]=bool(returned)
    row["consumer_cleared"]=bool(wait(lambda:consumer_count()==0,3))
    row["jpeg_resumed"]=bool(wait(lambda:jpeg_rounds()>jpeg_before,8))
    row["after"]=consumer_count();row["post_close_pss_kib"]=pss(PKG)
    row["grid_touch_ms"]=toggle()
    row["pass"]=all([sized_evidence(log(),token,row,1),row["reason"]=="closed",row["direct"],row["clean"],row["selected_only"],row["max_consumers"]==1,row["consumer_cleared"],row["after"]==0,row["grid_returned"],row["jpeg_resumed"],row["live_touch_ms"] is not None,row["grid_touch_ms"] is not None,row["live_app_pss_peak_kib"] is not None,row["fps"]>=0.9*target_fps,0<=row["release_ms"]<=3000,row["startup_ms"]<=8000])
   except Exception as e:
    row["error"]=str(e)
   rows.append(row);print("INTEGRATED_CYCLE",json.dumps(row),flush=True);(out/"cycles.json").write_text(json.dumps(rows,indent=2))
   # Stop on invalid lifecycle rather than hide a leak with a force-stop.
   if not row["pass"]:break
  screenshot("grid-after.png")
  (out/"logcat.txt").write_text(log());(out/"fixture-report.json").write_text(json.dumps(report(),indent=2))
  good=[r for r in rows if r["pass"]]
  def med(k):
   v=[r[k] for r in good if isinstance(r.get(k),(float,int))]
   return statistics.median(v) if v else None
  summary={"scenario":a.scenario,"profile":a.profile,"width":w,"height":h,"target_fps":target_fps,"quota_pct":a.quota,"planned":a.cycles,"attempted":len(rows),"passed":len(good),"idle_pss_kib":baseline,"physical_panel":"NOT_TESTED",
           **{k:med(k) for k in ("startup_ms","fps","release_ms","host_cpu_pct_one_core","live_app_pss_peak_kib","live_mediaserver_pss_peak_kib","live_touch_ms","grid_touch_ms","post_close_pss_kib")}}
  (out/"summary.json").write_text(json.dumps(summary,indent=2));print("INTEGRATED_SUMMARY",json.dumps(summary),flush=True)
  return 0 if len(good)==a.cycles else 1
 finally:
  try:adb("shell","am","force-stop",PKG)
  except Exception:pass
  stop(relay)
  for proc,f in pubs:
   proc.terminate()
   try:proc.wait(timeout=3)
   except sp.TimeoutExpired:proc.kill();proc.wait()
   f.close()
  stop(origin)
  if Path("results/mediamtx.log").exists():shutil.copyfile("results/mediamtx.log",out/"mediamtx.log")
if __name__=="__main__":sys.exit(main())

