#!/usr/bin/env python3
"""Synthetic HA-shaped dashboard API, no real HA and no live video."""
import argparse, io, json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from PIL import Image, ImageDraw
from pathlib import Path
LOCK=threading.Lock()
CASES={}
START=time.monotonic()
PAGE=Path(__file__).with_name("page.html").read_text()
def case(run):
    return CASES.setdefault(run,{"seq":0,"state":0,"events":[]})
def record(c,kind,**kw):
    c["events"].append(dict(kind=kind,t=time.monotonic(),**kw))
def model(c):
    tick=int(time.monotonic()-START)
    return dict(seq=c["seq"],state=c["state"],tiles=[
        "Light: "+("ON" if c["state"] else "OFF"), "Gate: closed","Door: closed","Alarm: ready",
        "Temperature: %.1f C"%(21+(tick%8)/10),"Humidity: 45%","Outdoor: 6 C","Motion: clear",
        "Vacuum: docked","Heating: auto","Window: closed","Network: online"])
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send(self,b,typ="application/json",status=200):
        if not isinstance(b,bytes): b=json.dumps(b).encode()
        self.send_response(status);self.send_header("Content-Type",typ);self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(b)));self.end_headers();self.wfile.write(b)
    def do_GET(self):
        u=urlparse(self.path);q=parse_qs(u.query);run=q.get("run",["manual"])[0]
        if u.path=="/health":return self.send({"kind":"SYNTHETIC_ONLY"})
        with LOCK:
            c=case(run)
            if u.path=="/report":return self.send(c)
            if u.path=="/api/states":
                record(c,"state");return self.send(model(c))
            if u.path=="/api/toggle":
                c["seq"]+=1;c["state"]^=1;record(c,"toggle",seq=c["seq"]);return self.send(model(c))
            if u.path=="/mark":
                typ=q.get("type",["unknown"])[0];seq=int(q.get("seq",["-1"])[0]);record(c,typ,seq=seq);return self.send({"ok":True})
            if u.path.startswith("/jpeg/"):
                try:i=int(u.path.rsplit("/",1)[1]);assert 0<=i<5
                except Exception:return self.send({},status=404)
                record(c,"jpeg",camera=i)
                im=Image.new("RGB",(320,180),(20+25*i,55,80));d=ImageDraw.Draw(im);d.rectangle((8,8,312,172),outline="white",width=2)
                d.text((24,35),"Synthetic camera "+str(i+1),fill="white")
                d.text((24,75),"Frame "+str(int(time.monotonic()-START)),fill="white")
                out=io.BytesIO();im.save(out,format="JPEG",quality=75);return self.send(out.getvalue(),"image/jpeg")
            if u.path in ("/page/gecko","/page/webview","/page/lite"):
                record(c,"page");return self.send(PAGE.replace("__MODE__",u.path.split("/")[-1]).encode(),"text/html; charset=utf-8")
        return self.send({},status=404)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--bind",default="127.0.0.1");p.add_argument("--port",type=int,default=8767)
    a=p.parse_args();ThreadingHTTPServer((a.bind,a.port),Handler).serve_forever()
