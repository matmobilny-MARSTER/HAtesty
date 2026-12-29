#!/usr/bin/env python3
"""Aggregate completed evidence without inventing missing metrics."""
import json, statistics, sys
from pathlib import Path
out=Path('comparison');out.mkdir(exist_ok=True)
data={}
for f in Path('artifacts').rglob('profiles.json'):
    x=json.loads(f.read_text());data[x['profile']]=x
def med(rows,fn):
    values=[v for r in rows if isinstance(v:=fn(r),(int,float))]
    return f'{statistics.median(values):.1f}' if values else '—'
lines=['# HAtesty — 3 client profiles','', 'Actual CI measurements using synthetic sources; device and network models are NOT physical measurements. Startup is not glass-to-glass latency. CPU is percentage of one core. Transfer includes control probes.','',
'| Profile | Network | Codec | Mode | Pass / observed | Startup ms | FPS | Chrome CPU % | Peak PSS MiB | Net KiB | Release ms |','|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
for profile in ('philips','android','computer'):
    x=data.get(profile,{})
    for network in ('lan_reference','wifi_simulated','lte_simulated','5g_simulated'):
        e=x.get('networks',{}).get(network,{})
        for codec in ('h264','h265'):
            for mode in ('webrtc','mse'):
                rows=[r for r in e.get('live',[]) if r['codec']==codec and r['mode']==mode]
                ok=[r for r in rows if r.get('pass')]
                lines.append('| '+' | '.join([profile,network,codec,mode,f'{len(ok)}/{len(rows)} (expected 2)',
                    med(ok,lambda r:r.get('startup_ms')),med(ok,lambda r:r.get('fps')),
                    med(ok,lambda r:r.get('resources',{}).get('chrome_cpu_pct_one_core')),
                    med(ok,lambda r:r.get('resources',{}).get('chrome_peak_pss_mib')),
                    med(ok,lambda r:(r.get('netem_delta',{}).get('bytes')/1024 if isinstance(r.get('netem_delta',{}).get('bytes'),int) else None)),
                    med(ok,lambda r:r.get('release_ms'))])+' |')
lines+=['','Medians use passing trials only; missing/unsupported cases have no fabricated numerical values. Consult per-profile raw JSON for all failure metrics.','',
'## JPEG-only dashboard','| Profile | Network | JPEG requests | Pass | Payload bytes |','|---|---|---:|---|---:|']
for p in ('philips','android','computer'):
    for n,e in data.get(p,{}).get('networks',{}).items():
        j=e.get('jpeg') or {}
        lines.append(f"| {p} | {n} | {j.get('jpeg_count','—')} | {j.get('pass','missing')} | {j.get('jpeg_payload_bytes','—')} |")
lines+=['','## Coverage']
for p in ('philips','android','computer'):
    x=data.get(p,{})
    lines.append(f"- {p}: {x.get('case_count',sum(len(e.get('live',[])) for e in x.get('networks',{}).values()))}/32 live cases; complete={x.get('completed',False)}; lab gate={x.get('qualification_pass','missing')}.")
report='\n'.join(lines)+'\n';(out/'comparison.md').write_text(report);(out/'all-profiles.json').write_text(json.dumps(data,indent=2))
print(report)
if not all(data.get(p,{}).get('qualification_pass') for p in ('philips','android','computer')):sys.exit(1)
