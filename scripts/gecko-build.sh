#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
export JAVA_HOME="${JAVA_HOME_17_X64:?Java 17 missing}"
export PATH="$JAVA_HOME/bin:$PATH"
mkdir -p .build/gradle results
dist=https://services.gradle.org/distributions/gradle-7.4-bin.zip
curl -fsSL --retry 3 "$dist" -o .build/gradle/gradle.zip
curl -fsSL --retry 3 "$dist.sha256" -o .build/gradle/gradle.sha256
printf '%s  %s\n' "$(cat .build/gradle/gradle.sha256)" .build/gradle/gradle.zip | sha256sum -c
unzip -q .build/gradle/gradle.zip -d .build/gradle
.build/gradle/gradle-7.4/bin/gradle --no-daemon -p android/gecko assembleDebug >results/gecko-build.log 2>&1 || { tail -100 results/gecko-build.log; exit 1; }
mapfile -t apks < <(find android/gecko/build/outputs/apk/debug -maxdepth 1 -name '*.apk' -type f)
test "${#apks[@]}" -eq 1
APK="${apks[0]}"
cp "$APK" .build/gecko.apk
test -s "$APK"
unzip -Z1 "$APK" | grep '^lib/x86/.*\.so$' | tee results/gecko-native-libs.txt
grep -q libxul results/gecko-native-libs.txt
sha256sum "$APK" | tee results/gecko-apk.sha256
