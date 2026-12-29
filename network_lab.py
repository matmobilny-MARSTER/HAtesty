#!/usr/bin/env python3
"""Exercise actual TCP and UDP RTSP from MediaMTX independently of go2rtc.
TCP impairment is a user-space proxy: no host network changes. Not packet-loss emulation."""
from lab import *
import asyncio,threading,random
def udp_port():
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
def mediamtx():
    rtsp=port()
    for _ in range(100):
        u1=random.randrange(20000,60000,2);u2=u1+1
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as a, socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as b:
                a.bind(('127.0.0.1',u1));b.bind(('127.0.0.1',u2))
            break
        except OSError:continue
    else:raise RuntimeError('No consecutive UDP ports free')
    conf={'rtsp':True,'rtspAddress':f'127.0.0.1:{rtsp}','rtspTransports':['tcp','udp'],
          'rtpAddress':f'127.0.0.1:{u1}','rtcpAddress':f'127.0.0.1:{u2}',
          'rtmp':False,'hls':False,'webrtc':False,'srt':False,'api':False,'metrics':False,'pprof':False,
          'paths':{'all_others':{}}}
    file=WORK/'mediamtx.json';file.write_text(json.dumps(conf))
    log=open(OUT/'mediamtx.log','w')
    p=sp.Popen([str(TOOLS/'mediamtx'),str(file)],stdout=log,stderr=sp.STDOUT,start_new_session=True)
    for i in range(50):
        if p.poll() is not None:raise RuntimeError('MediaMTX failed: '+(OUT/'mediamtx.log').read_text()[-2000:])
        try:
            with socket.create_connection(('127.0.0.1',rtsp),.2):return p,rtsp,0,log
        except OSError:time.sleep(.1)
    raise RuntimeError('MediaMTX startup timeout')
