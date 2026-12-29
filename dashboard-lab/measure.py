#!/usr/bin/env python3
"""ADB harness; physical and x86 measurements are never pooled."""
import argparse,json,re,subprocess,time,uuid,statistics,os
from pathlib import Path
from urllib.request import urlopen
MODES=("gecko","webview","lite","views","canvas","hybrid")
PKG="test.halab.dashboard."
def median(v):return statistics.median(v) if v else None
def pss(s):
    m=re.search(r"(?m)^\s*TOTAL\s+(\d+)\b",s);return int(m[1]) if m else None
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--kind",choices=["X86_API19_PROXY","PHYSICAL_ARMV7"],required=True)
    p.add_argument("--adb",default="adb");p.add_argument("--serial",required=True);p.add_argument("--base",required=True);p.add_argument("--server",default="http://127.0.0.1:8767")
    p.add_argument("--apks",required=True);p.add_argument("--out",required=True);p.add_argument("--seconds",type=int,default=55);p.add_argument("--taps",type=int,default=6)
    p.add_argument("--modes",nargs="+",choices=MODES,default=list(MODES));p.add_argument("--quota",default="none");p.add_argument("--cgroup")
    a=p.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    def adb(*args,check=True,timeout=20):return subprocess.run([a.adb,"-s",a.serial,*map(str,args)],capture_output=True,text=True,errors="replace",check=check,timeout=timeout).stdout.strip()
    def shell(*args):return adb("shell",*args)
    props={k:shell("getprop",k) for k in ("ro.build.version.sdk","ro.product.cpu.abi","ro.product.device")}
    if props["ro.build.version.sdk"]!="19":raise RuntimeError("API19 required")
    abi=props["ro.product.cpu.abi"]
    if a.kind=="PHYSICAL_ARMV7" and ("armeabi-v7a" not in abi or "rpa184" not in props["ro.product.device"]):raise RuntimeError("not expected Philips")
    if a.kind=="X86_API19_PROXY" and ("x86" not in abi or not a.serial.startswith("emulator-")):raise RuntimeError("not x86 emulator")
    wh=shell("wm","size");matches=re.findall(r"(\d+)x(\d+)",wh);w,hh=map(int,matches[-1]);w,hh=max(w,hh),min(w,hh)
    def capture(path):
        adb("shell","screencap","-p","/data/local/tmp/matdash.png")
        adb("pull","/data/local/tmp/matdash.png",path)
    def immersive_prompt(path):
        # KitKat 1280x800 stock CI prompt (two solid blue regions, distinct from dashboard).
        from PIL import Image
        with Image.open(path) as im:
            im=im.convert("RGB");width,height=im.size
            def blue(x,y):
                rgb=im.getpixel((round(x*width/1280),round(y*height/800)))
                return all(abs(c-t)<=8 for c,t in zip(rgb,(100,177,234)))
            return blue(500,50) and blue(700,130) and blue(770,150)
    def report(run):return json.load(urlopen(a.server+"/report?run="+run,timeout=4))
    def hostcpu():
        if not a.cgroup:return None
        return int(dict(x.split() for x in (Path(a.cgroup)/"cpu.stat").read_text().splitlines())["usage_usec"])
    def sample(pkg,prev):
        total=None
        try:total=sum(map(int,shell("cat","/proc/stat").splitlines()[0].split()[1:9]))
        except Exception:pass
        processes=[];now={}
        for line in shell("ps").splitlines():
            v=line.split()
            if len(v)<3 or not v[1].isdigit() or not (v[-1]==pkg or v[-1].startswith(pkg+":")):continue
            pid=v[1];r={"pid":pid,"name":v[-1],"pss_kib":None,"cpu_pct_total":None}
            try:
                fields=shell("cat","/proc/"+pid+"/stat").rsplit(")",1)[1].split()
                key=pid+":"+fields[19];ticks=int(fields[11])+int(fields[12])
                now[key]=(ticks,total)
                if total is not None and key in prev and prev[key][1] is not None and total>prev[key][1]:
                    r["cpu_pct_total"]=100*(ticks-prev[key][0])/(total-prev[key][1])
                r["pss_kib"]=pss(shell("dumpsys","meminfo",pid))
            except Exception:pass
            processes.append(r)
        return {"t":time.monotonic(),"processes":processes,"aggregate_pss_kib":sum(x["pss_kib"] for x in processes) if processes and all(x["pss_kib"] is not None for x in processes) else None,"aggregate_cpu_pct_total":sum(x["cpu_pct_total"] for x in processes) if processes and all(x["cpu_pct_total"] is not None for x in processes) else None},now
    summaries=[]
    for mode in a.modes:
        pkg=PKG+mode;d=out/mode;d.mkdir(exist_ok=True);run=mode+"-"+uuid.uuid4().hex[:12]
        result={"mode":mode,"kind":a.kind,"quota":a.quota,"run":run,"pass":False}
        try:
            apk=Path(a.apks)/("dashboard-"+mode+".apk")
            if "Success" not in adb("install","-r",apk,timeout=120):raise RuntimeError("install failed")
            for m in MODES:adb("shell","am","force-stop",PKG+m,check=False)
            adb("logcat","-c") if a.kind=="X86_API19_PROXY" else None
            before=hostcpu();begin=time.monotonic()
            start=adb("shell","am","start","-W","-n",pkg+"/test.halab.dashboard.Panel","--es","base",a.base,"--es","run",run);(d/"start.txt").write_text(start)
            if "Error:" in start or "Exception" in start or "Status: ok" not in start:raise RuntimeError("Activity launch failed: "+start)
            ready=None
            for _ in range(25):
                rr=report(run)
                if any(e["kind"]=="jpeg_drawn" for e in rr["events"]) and any(e["kind"]=="render" and e["seq"]==0 for e in rr["events"]):
                    ready=time.monotonic();break
                time.sleep(1)
            if ready is None:raise RuntimeError("no initial model and JPEG render")
            result["startup_proxy_ms"]=(ready-begin)*1000
            focus=shell("dumpsys","window","windows");(d/"window-before.txt").write_text(focus)
            adb("shell","screencap","-p","/data/local/tmp/matdash.png",check=False);adb("pull","/data/local/tmp/matdash.png",d/"screen-before.png",check=False)
            if "mCurrentFocus" in focus and not any(pkg in line for line in focus.splitlines() if "mCurrentFocus" in line):
                raise RuntimeError("Dashboard not focused; inspect system overlay in screen-before.png")
            # First-use system confirmation is not a dashboard event. Wait until it can
            # appear, inspect screenshot, accept only the verified stock CI prompt.
            time.sleep(3)
            capture(d/"screen-touch-preflight.png")
            if a.kind=="X86_API19_PROXY" and immersive_prompt(d/"screen-touch-preflight.png"):
                result["immersive_prompt_detected"]=True
                adb("shell","input","touchscreen","tap",round(w*738/1280),round(hh*140/800))
                time.sleep(2)
                capture(d/"screen-touch-confirmed.png")
                if immersive_prompt(d/"screen-touch-confirmed.png"):
                    raise RuntimeError("Immersive confirmation still visible; no dashboard touch measurements")
            elif a.kind=="PHYSICAL_ARMV7" and immersive_prompt(d/"screen-touch-preflight.png"):
                raise RuntimeError("Confirm Android full-screen message manually and rerun physical test")
            # Start 55s measurement after preflight, not after launch.
            measured=time.monotonic()
            samples=[];prev={};tapresults=[];next_tap=measured+1;next_sample=measured;deadline=measured+a.seconds
            while time.monotonic()<deadline:
                if len(tapresults)<a.taps and time.monotonic()>=next_tap:
                    old=report(run)["seq"];t=time.monotonic()
                    tap_output=adb("shell","input","touchscreen","tap",round(w*160/1280),round(hh*120/800))
                    if re.search(r"Error|Exception|usage:",tap_output,re.I):raise RuntimeError("ADB tap failed: "+tap_output)
                    mark=None;action=None
                    while time.monotonic()-t<4:
                        events=report(run)["events"]
                        action=next((e for e in events if e["kind"]=="toggle" and e["seq"]==old+1),None)
                        mark=next((e for e in events if e["kind"]=="render" and e["seq"]==old+1),None)
                        if mark and action:break
                        time.sleep(.15)
                    # host monotonic same fixture machine in CI and documented physical procedure
                    tapresults.append({"seq":old+1,"adb_output":tap_output,"tap_dispatch_to_render_ms":(mark["t"]-t)*1000 if mark and action else None,"service_to_render_ms":(mark["t"]-action["t"])*1000 if mark and action else None})
                    next_tap=time.monotonic()+3
                if time.monotonic()>=next_sample:
                    s,prev=sample(pkg,prev);samples.append(s);next_sample=time.monotonic()+4
                time.sleep(.15)
            end=time.monotonic();after=hostcpu();rr=report(run);events=rr["events"]
            (d/"events.json").write_text(json.dumps(events,indent=2));(d/"samples.json").write_text(json.dumps(samples,indent=2));(d/"taps.json").write_text(json.dumps(tapresults,indent=2))
            adb("shell","screencap","-p","/data/local/tmp/matdash.png",check=False);adb("pull","/data/local/tmp/matdash.png",d/"screen.png",check=False)
            hybrid_ok=True
            if a.kind=="X86_API19_PROXY" or mode=="hybrid":
                touchlog=adb("logcat","-d","-s","MATDASH:I",check=False);(d/"touch-log.txt").write_text(touchlog)
                if mode=="hybrid":
                    token="?run="+run
                    native_clicks=sum(("HYBRID_CLICK "+token) in line for line in touchlog.splitlines())
                    draw_seqs={int(x) for x in re.findall(r"HYBRID_DRAW "+re.escape(token)+r" seq=(\d+)",touchlog)}
                    jpeg_draws=sum(("HYBRID_JPEG "+token) in line for line in touchlog.splitlines())
                    expected_seqs={x["seq"] for x in tapresults if x["tap_dispatch_to_render_ms"] is not None}
                    hybrid_ok=native_clicks==a.taps and expected_seqs.issubset(draw_seqs) and jpeg_draws>=3
                    result.update(hybrid_native_clicks=native_clicks,hybrid_canvas_draw_seqs=sorted(draw_seqs),hybrid_canvas_jpeg_draws=jpeg_draws,hybrid_path_verified=hybrid_ok)
            rts=[x["tap_dispatch_to_render_ms"] for x in tapresults if x["tap_dispatch_to_render_ms"] is not None]
            mem=[x["aggregate_pss_kib"] for x in samples if x["aggregate_pss_kib"] is not None];cpu=[x["aggregate_cpu_pct_total"] for x in samples if x["aggregate_cpu_pct_total"] is not None]
            jpeg=[x for x in events if x["kind"]=="jpeg"];rounds=[x for x in events if x["kind"]=="jpeg_drawn"]
            intervals=[rounds[i]["t"]-rounds[i-1]["t"] for i in range(1,len(rounds))]
            # per-camera request cadence, not only total request count
            cadence={str(i):[y["t"]-x["t"] for x,y in zip([e for e in jpeg if e["camera"]==i],[e for e in jpeg if e["camera"]==i][1:])] for i in range(5)}
            jpeg_ok=len(rounds)>=3 and all(len(v)>=2 and all(12<=x<=19 for x in v) for v in cadence.values())
            result.update(taps_pass=len(rts),taps_requested=a.taps,median_tap_proxy_ms=median(rts),max_tap_proxy_ms=max(rts) if rts else None,median_pss_kib=median(mem),peak_pss_kib=max(mem) if mem else None,pss_last_minus_first_kib=mem[-1]-mem[0] if len(mem)>1 else None,median_cpu_pct_guest_total=median(cpu),host_emulator_cpu_pct_one_core=100*(after-before)/1e6/(end-begin) if after is not None and before is not None else None,jpeg_ready_rounds=len(rounds),jpeg_requests=len(jpeg),jpeg_cadence_s=cadence,jpeg_draw_intervals_s=intervals,measurement_s=end-measured,pass_=False)
            result["pass"]=len(rts)==a.taps and jpeg_ok and len(mem)>=2 and len(cpu)>=1 and hybrid_ok
            result.pop("pass_",None)
        except Exception as e:result["error"]=str(e)
        finally:
            adb("shell","am","force-stop",pkg,check=False)
            (d/"summary.json").write_text(json.dumps(result,indent=2));summaries.append(result);print("DASHBOARD_RESULT",json.dumps(result),flush=True)
    (out/"summary.json").write_text(json.dumps({"device":props,"screen":[w,hh],"kind":a.kind,"results":summaries},indent=2))
    return 0 if all(x["pass"] for x in summaries) else 1
if __name__=="__main__":raise SystemExit(main())



