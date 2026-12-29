# MAT Panel Video Lab — physical Philips
Isolated from production, package IDs test.halab.physical.*. No Oracle, self-hosted runner, secrets, production APK or HA configuration. Standard public GitHub Ubuntu builds only. CI artifacts are **BUILD_ONLY**, never RK3188 measurements.

## Candidate paths
- platform: Android MediaPlayer RTSP (black box Stagefright/OMX).
- vlc: LibVLC 3.3.13 RTSP TCP, hardware requested, verify actual selected module on device. Legacy library for API19 experiment only, not a production dependency; review CVEs, source and license before distribution.
- ffmpeg: FFmpeg 6.1.2 RTSP TCP demux + H264 Annex B filter + explicit Rockchip MediaCodec Surface. FFmpeg has software H264 enabled for stream probing only; frame playback must use selected Rockchip component. No software fallback. Source PTS not propagated in prototype; frames submitted as received, so this is a low-latency video-only experiment, not production A/V synchronization.
- Direct MediaCodec is exercised by ffmpeg flavor. Existing browser/Gecko experiments remain in existing lab and are not represented as native acceleration measurements.

## Windows physical workflow
1. Download build artifacts from Actions (unzip each APK artifact into one directory), install Python 3, FFmpeg and MediaMTX 1.11.3 from their official sources. Use trusted software; all fixtures are synthetic. Permit inbound TCP only on private LAN for ports 8554 and 8766. No port forward, cloud connection, admin credentials or root on Philips. Keep panel and laptop in same LAN; connect USB ADB.
2. Run generator on laptop in one PowerShell window:
```powershell
python generator.py --bind 192.168.137.1 --ffmpeg C:\tools\ffmpeg.exe --mediamtx C:\tools\mediamtx.exe --size 640x360 --fps 15 --bitrate 512k
```
3. In a separate PowerShell window:
```powershell
.\Run-Philips.ps1 -HostIP 192.168.137.1 -Adb C:\adb_customer\adb\adb.exe -ApkDir C:\MATVideoLab\apks -Serial YOUR_ADB_SERIAL -Cycles 100 -FPS 15
```
Get the serial locally using adb devices and pass -Serial; do not commit it to the public repository. API19, armeabi-v7a and rpa184 verified before install. First run -Cycles 2 for smoke testing. Stop generator with Ctrl+C. Reports stay local. For stable reproduction record MediaMTX/FFmpeg versions and actual profile parameters. Run each profile on the same connection, after cooling, and repeat in reverse engine order. Full matrix suggested: 320x240/10/256k, 640x360/15/512k, 640x480/15/512k, 720p/15/1024k, 720p/25/2048k, 1080p/25/4096k; start baseline, then main/high. 60-minute soak: -Cycles 1 -MeasureSeconds 3600.
4. App starts in JPEG grid (5 independent stills, request schedule 15s, no live subscriptions). One RTSP session only after grid readiness, stops previous player before next camera, cycles camera paths 1–5. Every tenth cycle returns to grid for 17 seconds. First grid readiness requires two complete JPEG rounds. Mock JPEG images are independent synthetic fixtures, not a capture of the RTSP stream.
5. The ADB collector records package and mediaserver per-process CPU as fraction of aggregate CPU capacity, PSS in KiB, raw codec list, media service snapshots, logcat and MediaMTX reader counts. Physical logs may contain unrelated device data: review/redact before sharing. Do not upload raw logs to public HAtesty.
6. Hardware evidence: match selected active OMX component in playback log/service with actual vendor media_codecs.xml and timestamps; available codec listing or HW request is not proof. Google software decoder or ambiguous evidence means NO/UNKNOWN. API19 has no public isHardwareAccelerated flag; VPU utilization counter may be inaccessible. Compare with software reference only if a separate controlled reference is available. Preserve screenshots/optical capture outside measured pass to avoid changing load.
7. Metrics: startup = open to first observed TextureView update; FPS proxy = updates in fixed playback window (not exact decoded frames). For true glass-to-glass latency, record source display and Philips together with external high-speed camera and a visible synchronized changing test clock/frame ID; calculate difference per sample, report median/p95 and camera resolution. This step is deliberately separate; automated script does not claim network end-to-end delay. Source profile and sensor are synthetic; future real Hikvision/HiLook/Dahua validation is required.
8. Suggested qualification (not a measured result): 100/100 cycles, >=75% source FPS and >=8 FPS proxy, no crash, no persistent reader when grid, no more than one live reader, release <=3s and stable PSS after warmup. Require actual VPU evidence and physical optical latency before production selection; current script reports screen pass only and preserves raw observations for review.

## Build/licensing
Gradle debug build, min API19, VLC/FFmpeg ABI limited to armeabi-v7a. FFmpeg built shared with GPL/nonfree disabled; exact source archive + config + JNI source retained, no production distribution. LibVLC published AAR is LGPL-2.1 per Maven metadata; verify actual corresponding VideoLAN native sources and notices before redistributing APK beyond private testing. For automated encode-to-framebuffer latency bounds, restart generator with --clock, use Run-Philips.ps1 -Cycles 1 -MeasureSeconds 60 -Engines platform (or vlc/ffmpeg), then run Measure-Latency.ps1 -Serial YOUR_ADB_SERIAL while a live stream is visible. Tesseract and FFmpeg must be on PATH (or pass paths). It brackets screencap with the same laptop's UTC clock and OCRs the displayed source timecode. Check every screenshot/crop; false OCR, a black hardware overlay, or no video produce invalid samples. This measures encode-clock-to-framebuffer, not optical glass-to-glass latency; keep it separate from CPU/FPS qualification.

The CI does not download user camera data and does not run physical tests. Existing production APK and HA unchanged.
