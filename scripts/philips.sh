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
sdkmanager --install 'emulator' 'platform-tools' 'build-tools;35.0.0' 'system-images;android-19;default;x86' 'platforms;android-19' >results/sdk.log 2>&1 || { tail -50 results/sdk.log; exit 1; }
printf 'no\n' | avdmanager create avd --force --name philips_api19 --package 'system-images;android-19;default;x86' --device 'Nexus 7'
CFG="$HOME/.android/avd/philips_api19.avd/config.ini"
python3 - "$CFG" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]); cfg=p.read_text().splitlines(); values={'hw.ramSize':'1024','hw.cpu.ncore':'4','hw.lcd.width':'1280','hw.lcd.height':'800','hw.lcd.density':'160','hw.initialOrientation':'landscape','hw.gpu.enabled':'yes','hw.gpu.mode':'swiftshader_indirect','disk.dataPartition.size':'800M'}
p.write_text('\n'.join([x for x in cfg if x.split('=',1)[0] not in values]+[k+'='+v for k,v in values.items()])+'\n')
PY
cp "$CFG" results/avd-config.ini
emulator -accel-check | tee results/accel.txt
emulator -avd philips_api19 -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader_indirect -accel on -memory 1024 -cores 4 -skin 1280x800 >results/emulator.log 2>&1 &
EMU=$!
FIX=""
trap 'if [[ -n "$FIX" ]]; then kill "$FIX" 2>/dev/null || true; fi; adb -s emulator-5554 emu kill >/dev/null 2>&1 || true; kill "$EMU" 2>/dev/null || true' EXIT
export ANDROID_SERIAL=emulator-5554
timeout 180 adb wait-for-device
for i in $(seq 1 90); do
  if [[ "$(adb shell getprop sys.boot_completed | tr -d "\r")" == 1 ]]; then break; fi
  kill -0 "$EMU" || { tail -50 results/emulator.log; exit 1; }
  sleep 2
done
test "$(adb shell getprop sys.boot_completed | tr -d "\r")" = 1
adb shell getprop >results/android-properties.txt
test "$(adb shell getprop ro.build.version.sdk | tr -d "\r")" = 19
adb shell wm size 1280x800
adb shell wm density 160
adb shell input keyevent 82
(adb shell wm size; adb shell wm density; adb shell cat /proc/meminfo) >results/guest-profile.txt
BT=$(find "$SDK/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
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
python3 android/fixture.py >results/fixture.log 2>&1 &
FIX=$!
for i in $(seq 1 30); do if curl -fsS http://127.0.0.1:8765/ >/dev/null; then break; fi; sleep 1; done
curl -fsS http://127.0.0.1:8765/ >/dev/null
adb logcat -c
adb shell am start -n test.halab.panel/.Panel
sleep 45
adb logcat -d -s HALAB:I >results/halab.log
adb shell dumpsys meminfo test.halab.panel >results/panel-meminfo.txt
adb shell dumpsys cpuinfo >results/cpuinfo.txt
adb exec-out screencap -p >results/panel.png || true
cat results/halab.log
grep -q LAB_JPEG_PASS results/halab.log
grep -q LAB_H264_PASS results/halab.log
grep -q 'LAB_RELEASE_DOM 0' results/halab.log
