MAT Panel Philips – 720 buffer recovery candidate (LAB ONLY)
Copy apks/dashboard-integrated.apk, run_tests.py and Start-Test.ps1 from
this update into the existing physical lab directory. Keep tools.json,
fixtures, lab_server.py and results. Do not copy production applications.
The runner creates a new debug signature; if adb install -r rejects the
signature, uninstall ONLY test.halab.dashboard.integrated (lab data only).
No production APK modification.

Start with -Mode normal -Profile 360 -Cycles 2 -Hold 30 -Renderer texture.
Then 720 and 1080 only if previous gates PASS. A normal PASS now requires
Rockchip OMX, matching input/output geometry and real phase evidence.
Surface (and isolated) use output-submission proxy, not optical FPS.
Repeat 720 with -Renderer surface, then -Renderer isolated after baseline.
Fault process test is a controlled kill of the separate :video process
(-Mode fault_process -Renderer isolated -Profile 360 -Cycles 2 -Hold 30).
CPU reference is 360p; no simultaneous camera readers; JPEG every 15s.
Stop on any unexpected FAIL. Do not run 100 cycles or 1h until short tests PASS.
Never publish raw logs. Tests only on local LAN and physical Philips.
Standalone optimized-codec.apk is not rebuilt by this update; the new
runner rejects a standalone run if it does not meet the requested hold gate.
