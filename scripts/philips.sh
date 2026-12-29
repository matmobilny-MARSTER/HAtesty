#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true && test "$(uname -m)" = x86_64 || exit 99
mkdir -p results .build/classes .build/dex
(free -m; nproc; df -h .; ls -l /dev/kvm || true) | tee results/host.txt
if ! test -c /dev/kvm; then echo 'KVM unavailable; refusing slow CPU emulation' | tee results/blocked.txt; exit 1; fi
sudo chmod 0666 /dev/kvm
if ! command -v ffmpeg >/dev/null; then sudo apt-get update -qq; sudo apt-get install -y --no-install-recommends ffmpeg; fi
SDK="${ANDROID_HOME:?Android SDK missing}"
export PATH="$SDK/emulator:$SDK/platform-tools:$SDK/cmdline-tools/latest/bin:$PATH"
sdkmanager --install 'emulator' 'platform-tools' 'build-tools;35.0.0' 'system-images;android-19;default;x86' 'platforms;android-19' 'platforms;android-33' 'build-tools;33.0.1' >results/sdk.log 2>&1 || { tail -50 results/sdk.log; exit 1; }
gecko_build=0
bash scripts/gecko-build.sh || gecko_build=$?
echo "Gecko build status=$gecko_build" | tee results/gecko-build-status.txt
export ANDROID_AVD_HOME="$PWD/.lab-avd"
mkdir -p "$ANDROID_AVD_HOME"
printf 'no\n' | avdmanager create avd --force --name philips_api19 --path "$ANDROID_AVD_HOME/philips_api19.avd" --package 'system-images;android-19;default;x86' --device 'Nexus 7'
CFG="$ANDROID_AVD_HOME/philips_api19.avd/config.ini"
avdmanager list avd | tee results/avd-list.txt
test -f "$CFG"
python3 - "$CFG" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]); cfg=p.read_text().splitlines(); values={'hw.ramSize':'1024','hw.cpu.ncore':'4','hw.lcd.width':'1280','hw.lcd.height':'800','hw.lcd.density':'160','hw.initialOrientation':'landscape','hw.gpu.enabled':'yes','hw.gpu.mode':'swiftshader_indirect','disk.dataPartition.size':'800M'}
p.write_text('\n'.join([x for x in cfg if x.split('=',1)[0] not in values]+[k+'='+v for k,v in values.items()])+'\n')
PY
cp "$CFG" results/avd-config.ini
emulator -accel-check | tee results/accel.txt
emulator -version >results/emulator-version.txt 2>&1
export ANDROID_SERIAL=emulator-5554
adb start-server
# Keep the entire emulator process tree in a dedicated cgroup. The host
# fixture and ADB are outside it. Caps are stress profiles, not calibrated RK3188 equivalents.
UNIT="halab-philips-${GITHUB_RUN_ID}.scope"
EMU_BIN="$SDK/emulator/emulator"
sudo systemd-run --scope --unit="$UNIT" --quiet sudo -u "$(id -un)" env HOME="$HOME" ANDROID_HOME="$SDK" ANDROID_AVD_HOME="$ANDROID_AVD_HOME" "$EMU_BIN" -avd philips_api19 -port 5554 -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader_indirect -accel on -memory 1024 -cores 4 -skin 1280x800 >results/emulator.log 2>&1 &
EMU=$!
FIX=""
cleanup() {
  code=$?
  if [[ -n "$FIX" ]]; then kill "$FIX" 2>/dev/null || true; fi
  timeout 10 adb emu kill >/dev/null 2>&1 || true
  sudo systemctl stop "$UNIT" >/dev/null 2>&1 || true
  kill "$EMU" 2>/dev/null || true
  if [[ "$code" != 0 ]]; then tail -80 results/emulator.log || true; fi
}
trap cleanup EXIT
for i in $(seq 1 120); do
  kill -0 "$EMU" || exit 1
  if [[ "$(timeout 5 adb shell getprop sys.boot_completed 2>/dev/null | tr -d "\r" || true)" == 1 ]]; then break; fi
  sleep 2
done
test "$(timeout 10 adb shell getprop sys.boot_completed | tr -d "\r")" = 1
adb shell getprop >results/android-properties.txt
test "$(adb shell getprop ro.build.version.sdk | tr -d "\r")" = 19
adb shell wm size 1280x800
adb shell wm density 160
adb shell input keyevent 82
(adb shell wm size; adb shell wm density; adb shell cat /proc/meminfo) >results/guest-profile.txt
BT="$SDK/build-tools/35.0.0"
JAR="$SDK/platforms/android-19/android.jar"
javac -source 8 -target 8 -classpath "$JAR" -d .build/classes android/Panel.java
jar cf .build/code.jar -C .build/classes .
"$BT/d8" --min-api 19 --lib "$JAR" --output .build/dex .build/code.jar
"$BT/aapt" package -f -M android/AndroidManifest.xml -I "$JAR" -F .build/raw.apk
(cd .build/dex; zip -q ../raw.apk classes.dex)
"$BT/zipalign" -f 4 .build/raw.apk .build/aligned.apk
keytool -genkeypair -keystore .build/lab.keystore -storepass android -keypass android -alias lab -keyalg RSA -keysize 2048 -validity 30 -dname CN=Lab -storetype JKS >/dev/null 2>&1
"$BT/apksigner" sign --ks .build/lab.keystore --ks-pass pass:android --key-pass pass:android --out .build/lab.apk .build/aligned.apk
adb install .build/lab.apk
if [[ "$gecko_build" == 0 ]]; then adb install .build/gecko.apk | tee results/gecko-install.txt; grep -q Success results/gecko-install.txt || gecko_build=1; fi
python3 android/fixture.py >results/fixture.log 2>&1 &
FIX=$!
for i in $(seq 1 30); do if curl -fsS http://127.0.0.1:8765/ >/dev/null; then break; fi; sleep 1; done
curl -fsS http://127.0.0.1:8765/ >/dev/null
# Record actual guest ABI; never install private ARM APK into the public job.
adb shell getprop ro.product.cpu.abi | tee results/guest-abi.txt
adb shell cat /proc/cpuinfo >results/guest-cpu.txt
CG=$(systemctl show "$UNIT" -p ControlGroup --value)
test -n "$CG"
CG="/sys/fs/cgroup$CG"
test -f "$CG/cpu.max"
status=0
if [[ "${SIGNAL_SWEEP:-0}" != 1 ]]; then
for quota in 200 100; do
  out="results/cpu-${quota}pct"
  mkdir -p "$out"
  sudo systemctl set-property --runtime "$UNIT" CPUQuota="${quota}%"
  cat "$CG/cpu.max" | tee "$out/cpu.max"
  read -r q period < "$CG/cpu.max"
  test "$q" != max && test "$((q * 100 / period))" = "$quota"
  adb shell am force-stop test.halab.panel
  adb logcat -c
  cat "$CG/cpu.stat" >"$out/host-cpu-before.txt"
  adb shell am start -W -n test.halab.panel/.Panel | tee "$out/start.txt"
  for second in 12 23 35 50; do
    sleep "$((second - ${last:-0}))"
    last="$second"
    adb shell dumpsys meminfo test.halab.panel >"$out/mem-${second}s.txt"
    adb shell dumpsys cpuinfo >"$out/cpu-${second}s.txt"
  done
  unset last
  adb logcat -d -s HALAB:I >"$out/halab.log"
  cat "$CG/cpu.stat" >"$out/host-cpu-after.txt"
  adb shell screencap -p /data/local/tmp/halab.png && adb pull /data/local/tmp/halab.png "$out/panel.png" || true
  cat "$out/halab.log"
  # Legacy KitKat WebView is a diagnostic reference, not a Gecko qualification gate.
  for marker in LAB_H264_PASS 'LAB_RELEASE_DOM 0'; do
    if ! grep -q "$marker" "$out/halab.log"; then echo "REFERENCE_WEBVIEW_UNSUPPORTED: $marker" | tee -a "$out/reference.txt"; fi
  done
  for marker in LAB_JPEG_PASS LAB_NATIVE_PASS LAB_NATIVE_RELEASE; do
    if ! grep -q "$marker" "$out/halab.log"; then echo "Missing $marker" | tee -a "$out/failures.txt"; status=1; fi
  done
done
# GeckoView uses the same quota and guest, but a separate, public synthetic APK.
if [[ "$gecko_build" != 0 ]]; then
  echo 'LAB_GECKO_BUILD_OR_INSTALL_FAILED' | tee results/gecko-blocked.txt
  exit 1
fi
# Legacy WebView failures are recorded separately; Gecko and native reference are required.
for quota in 200 100; do
  out="results/gecko-${quota}pct"
  mkdir -p "$out"
  sudo systemctl set-property --runtime "$UNIT" CPUQuota="${quota}%"
  cat "$CG/cpu.max" | tee "$out/cpu.max"
  adb shell am force-stop test.halab.panel
  adb shell am force-stop test.halab.gecko
  adb logcat -c
  cat "$CG/cpu.stat" >"$out/host-cpu-before.txt"
  adb shell am start -W -n test.halab.gecko/.Panel --es profile "g$quota" | tee "$out/start.txt"
  ready=0
  for i in $(seq 1 50); do
    if grep -Fq "GECKO_REPORT g$quota LAB_JPEG_PASS" results/fixture.log; then ready=1; break; fi
    sleep 1
  done
  adb shell dumpsys meminfo test.halab.gecko >"$out/mem-jpeg.txt"
  adb shell dumpsys cpuinfo >"$out/cpu-jpeg.txt"
  adb shell screencap -p /data/local/tmp/halab.png && adb pull /data/local/tmp/halab.png "$out/jpeg.png" || true
  if [[ "$ready" == 1 ]]; then
    adb shell input tap 100 30
    sleep 4
    adb shell dumpsys meminfo test.halab.gecko >"$out/mem-video.txt"
    adb shell dumpsys cpuinfo >"$out/cpu-video.txt"
    adb shell screencap -p /data/local/tmp/halab.png && adb pull /data/local/tmp/halab.png "$out/video.png" || true
    sleep 20
  fi
  adb shell dumpsys meminfo test.halab.gecko >"$out/mem-post.txt"
  adb shell dumpsys cpuinfo >"$out/cpu-post.txt"
  adb logcat -d >"$out/logcat.txt"
  cat "$CG/cpu.stat" >"$out/host-cpu-after.txt"
  grep -F "GECKO_REPORT g$quota " results/fixture.log | tee "$out/report.txt" || true
  for marker in LAB_JPEG_PASS LAB_H264_PASS 'LAB_RELEASE_DOM 0'; do
    if ! grep -q "$marker" "$out/report.txt"; then echo "Missing $marker" | tee -a "$out/failures.txt"; status=1; fi
  done
  adb shell am force-stop test.halab.gecko
done
fi
if [[ "$gecko_build" != 0 ]]; then exit 1; fi
# Real media source, pinned same versions as Chrome lab. Never expose ports beyond runner loopback.
mkdir -p .lab-tools
ln -sf "$(command -v ffmpeg)" .lab-tools/ffmpeg
ln -sf "$(command -v ffprobe)" .lab-tools/ffprobe
curl -fsSL --retry 2 --max-time 120 https://github.com/AlexxIT/go2rtc/releases/download/v1.11.0/go2rtc_linux_amd64 -o .lab-tools/go2rtc
chmod +x .lab-tools/go2rtc
curl -fsSL --retry 2 --max-time 120 https://github.com/bluenviron/mediamtx/releases/download/v1.11.3/mediamtx_v1.11.3_linux_amd64.tar.gz -o .lab-tools/mediamtx.tar.gz
tar -xzf .lab-tools/mediamtx.tar.gz -C .lab-tools mediamtx
sha256sum .lab-tools/go2rtc .lab-tools/mediamtx | tee results/live-tools-sha256.txt
export PHILIPS_CGROUP="$CG" PHILIPS_UNIT="$UNIT"
if [[ "${NATIVE_ENGINES:-0}" == 1 ]]; then
  bash scripts/native-engines-build.sh || echo "Native build incomplete; recording available engines" | tee results/native-build-warning.txt
  python3 native_engines_lab.py || status=1
elif [[ "${SIGNAL_SWEEP:-0}" == 1 ]]; then
  python3 signal_lab.py || status=1
else
  python3 gecko_live_lab.py || status=1
fi
exit "$status"
