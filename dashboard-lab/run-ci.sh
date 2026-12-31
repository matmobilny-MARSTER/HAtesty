#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true && test "$(uname -m)" = x86_64
cd "$(dirname "$0")"
mkdir -p results
test -c /dev/kvm
sudo chmod 0666 /dev/kvm
SDK="${ANDROID_HOME:?}"
export PATH="$SDK/emulator:$SDK/platform-tools:$SDK/cmdline-tools/latest/bin:$PATH"
sdkmanager --install 'emulator' 'platform-tools' 'system-images;android-19;default;x86' >results/sdk-emulator.log 2>&1 || { tail -80 results/sdk-emulator.log; exit 1; }
python3 -m pip install --disable-pip-version-check Pillow==11.3.0
export ANDROID_AVD_HOME="$PWD/.avd"
mkdir -p "$ANDROID_AVD_HOME"
printf 'no\n' | avdmanager create avd --force --name dashboard_api19 --path "$ANDROID_AVD_HOME/dashboard_api19.avd" --package 'system-images;android-19;default;x86' --device 'Nexus 7'
CFG="$ANDROID_AVD_HOME/dashboard_api19.avd/config.ini"
python3 - "$CFG" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]); values={'hw.ramSize':'1024','hw.cpu.ncore':'4','hw.lcd.width':'1280','hw.lcd.height':'800','hw.lcd.density':'160','hw.initialOrientation':'landscape','hw.gpu.enabled':'yes','hw.gpu.mode':'swiftshader_indirect','disk.dataPartition.size':'1000M'}
p.write_text('\n'.join([x for x in p.read_text().splitlines() if x.split('=',1)[0] not in values]+[k+'='+v for k,v in values.items()])+'\n')
PY
cp "$CFG" results/avd-config.ini
adb start-server
export ANDROID_SERIAL=emulator-5554
UNIT="halab-dashboard-${GITHUB_RUN_ID}.scope"
sudo systemd-run --scope --unit="$UNIT" --quiet sudo -u "$(id -un)" env HOME="$HOME" ANDROID_HOME="$SDK" ANDROID_AVD_HOME="$ANDROID_AVD_HOME" "$SDK/emulator/emulator" -avd dashboard_api19 -port 5554 -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader_indirect -accel on -memory 1024 -cores 4 -skin 1280x800 >results/emulator.log 2>&1 &
EMU=$!
FIX=""
cleanup(){ if [[ -n "$FIX" ]]; then kill "$FIX" 2>/dev/null || true; fi; timeout 10 adb emu kill >/dev/null 2>&1 || true; sudo systemctl stop "$UNIT" >/dev/null 2>&1 || true; kill "$EMU" 2>/dev/null || true; }
trap cleanup EXIT
for i in $(seq 1 120); do
  kill -0 "$EMU"
  if [[ "$(timeout 5 adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)" == 1 ]]; then break; fi
  sleep 2
done
test "$(timeout 10 adb shell getprop sys.boot_completed | tr -d '\r')" = 1
adb shell wm size 1280x800
adb shell wm density 160
adb shell input keyevent 82
# KitKat's first-use immersive confirmation overlays all apps and consumes touch.
# Only this disposable CI emulator is modified, never the physical panel.
adb shell settings put secure immersive_mode_confirmations confirmed
adb shell settings get secure immersive_mode_confirmations | tr -d '\r' | tee results/immersive-confirmation.txt
grep -qx confirmed results/immersive-confirmation.txt
adb shell getprop >results/guest-properties.txt
adb shell cat /proc/meminfo >results/guest-memory.txt
python3 fixture.py >results/fixture.log 2>&1 &
FIX=$!
for i in $(seq 1 20); do if curl -fsS http://127.0.0.1:8767/health; then break; fi; sleep 1; done
curl -fsS http://127.0.0.1:8767/health
CG="/sys/fs/cgroup$(systemctl show "$UNIT" -p ControlGroup --value)"
if ! command -v ffmpeg >/dev/null; then sudo apt-get update -qq; sudo apt-get install -y --no-install-recommends ffmpeg; fi
mkdir -p .lab-tools
ln -sf "$(command -v ffmpeg)" .lab-tools/ffmpeg
ln -sf "$(command -v ffprobe)" .lab-tools/ffprobe
curl -fsSL --retry 2 --max-time 120 https://github.com/AlexxIT/go2rtc/releases/download/v1.11.0/go2rtc_linux_amd64 -o .lab-tools/go2rtc
chmod +x .lab-tools/go2rtc
curl -fsSL --retry 2 --max-time 120 https://github.com/bluenviron/mediamtx/releases/download/v1.11.3/mediamtx_v1.11.3_linux_amd64.tar.gz -o .lab-tools/mediamtx.tar.gz
tar -xzf .lab-tools/mediamtx.tar.gz -C .lab-tools mediamtx
sha256sum .lab-tools/go2rtc .lab-tools/mediamtx >results/integrated-live-tools-sha256.txt
status=0
for quota in 200 100; do
  sudo systemctl set-property --runtime "$UNIT" CPUQuota="$quota%"
  read -r q period < "$CG/cpu.max"
  test "$q" != max && test "$((q*100/period))" = "$quota"
  order=(gecko webview lite views canvas hybrid)
  if [[ "$quota" == 100 ]]; then order=(hybrid canvas views lite webview gecko); fi
  python3 measure.py --kind X86_API19_PROXY --serial emulator-5554 --base http://10.0.2.2:8767 --apks results/apks --out "results/quota-$quota" --quota "$quota" --cgroup "$CG" --modes "${order[@]}" || status=1
  python3 integrated_measure.py --out "results/integrated-$quota" --quota "$quota" --cgroup "$CG" || status=1
  # New renderer candidates: independent evidence; do not conflate output
  # submissions with optical display FPS. Short regression before full matrix.
  for renderer in surface isolated; do
    python3 integrated_measure.py --out "results/integrated-$quota-$renderer-720p15" --quota "$quota" --cgroup "$CG" --profile 720p15 --renderer "$renderer" --cycles 2 || status=1
  done
  # Same five H.264 profiles as native-engine qualification, 10 cycles each.
  for profile in 720p15 720p25 1080p15 1080p25; do
    python3 integrated_measure.py --out "results/integrated-$quota-$profile" --quota "$quota" --cgroup "$CG" --profile "$profile" || status=1
  done
  for scenario in cpu fault_hw recover fault_cpu normal; do
    cycles=1
    if [[ "$scenario" == fault_hw || "$scenario" == recover ]]; then cycles=3; fi
    python3 integrated_measure.py --out "results/fallback-$quota-$scenario" --quota "$quota" --cgroup "$CG" --scenario "$scenario" --cycles "$cycles" || status=1
  done
done
exit "$status"




