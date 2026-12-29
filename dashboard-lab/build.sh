#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true && test "$(uname -m)" = x86_64
cd "$(dirname "$0")"
mkdir -p results/apks .build
export JAVA_HOME="${JAVA_HOME_17_X64:?}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH"
sdkmanager --install 'platforms;android-33' 'build-tools;33.0.1' >results/sdk-build.log 2>&1 || { tail -80 results/sdk-build.log; exit 1; }
dist=https://services.gradle.org/distributions/gradle-7.4-bin.zip
curl -fsSL --retry 3 "$dist" -o .build/gradle.zip
curl -fsSL --retry 3 "$dist.sha256" -o .build/gradle.sha256
printf '%s  %s\n' "$(cat .build/gradle.sha256)" .build/gradle.zip | sha256sum -c
unzip -qo .build/gradle.zip -d .build
bash native/build.sh >results/integrated-native-build.log 2>&1 || { tail -100 results/integrated-native-build.log; exit 1; }
.build/gradle-7.4/bin/gradle --no-daemon assembleDebug >results/gradle.log 2>&1 || { tail -120 results/gradle.log; exit 1; }
BT="$ANDROID_HOME/build-tools/33.0.1"
for m in gecko webview lite views canvas hybrid integrated; do
  apk="app/build/outputs/apk/$m/debug/app-$m-debug.apk"
  cp "$apk" "results/apks/dashboard-$m.apk"
  "$BT/aapt" dump badging "$apk" >"results/$m-badging.txt"
  grep -q "sdkVersion:'19'" "results/$m-badging.txt"
  "$BT/apksigner" verify --min-sdk-version 19 "$apk"
  unzip -Z1 "$apk" >"results/$m-entries.txt"
  if [[ "$m" == gecko ]]; then
    grep -q '^lib/armeabi-v7a/libxul.so$' "results/$m-entries.txt"
    grep -q '^lib/x86/libxul.so$' "results/$m-entries.txt"
  elif [[ "$m" == integrated ]]; then
    grep -Fxq "lib/armeabi-v7a/libhalabdemux.so" "results/$m-entries.txt"
    grep -Fxq "lib/x86/libhalabdemux.so" "results/$m-entries.txt"
  else
    if grep -q '^lib/[^/]*\/.*\.so$' "results/$m-entries.txt"; then echo "Unexpected native lib: $m"; exit 1; fi
  fi
done
sha256sum results/apks/*.apk | tee results/apk-sha256.txt


