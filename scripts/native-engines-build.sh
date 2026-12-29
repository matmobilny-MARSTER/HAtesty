#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${GITHUB_REPOSITORY:-}" = matmobilny-MARSTER/HAtesty
export JAVA_HOME="${JAVA_HOME_17_X64:?}"
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
mkdir -p results/native-build .build/ffmpeg
# Build the demuxer rather than use an opaque prebuilt JNI binary.
build_ffmpeg() (
 set -euo pipefail
 sdkmanager --install 'ndk;25.2.9519653'
 NDK="$ANDROID_HOME/ndk/25.2.9519653/toolchains/llvm/prebuilt/linux-x86_64"
 SRC="$PWD/.build/ffmpeg/ffmpeg-6.1.2"
 curl -fL --retry 2 --max-time 120 https://ffmpeg.org/releases/ffmpeg-6.1.2.tar.xz -o .build/ffmpeg/source.tar.xz
 sha256sum .build/ffmpeg/source.tar.xz
 tar -xf .build/ffmpeg/source.tar.xz -C .build/ffmpeg
 for abi in x86 armeabi-v7a; do
   if [[ "$abi" == x86 ]]; then arch=x86; triple=i686-linux-android; extra=--disable-asm; else arch=arm; triple=armv7a-linux-androideabi; extra=--disable-asm; fi
   root="$PWD"; out="$root/.build/ffmpeg/$abi"; mkdir -p "$out" "$root/android/native-engines/src/codec/jniLibs/$abi"
   (
   cd "$out"
   "$SRC/configure" --target-os=android --arch="$arch" --enable-cross-compile --cc="$NDK/bin/${triple}19-clang" --ar="$NDK/bin/llvm-ar" --ranlib="$NDK/bin/llvm-ranlib" --nm="$NDK/bin/llvm-nm" --strip="$NDK/bin/llvm-strip" --sysroot="$NDK/sysroot" --disable-programs --disable-doc --disable-debug --disable-autodetect --disable-avdevice --disable-avfilter --disable-swscale --disable-swresample --disable-everything --enable-avformat --enable-avcodec --enable-avutil --enable-network --enable-demuxer=rtsp,sdp,rtp --enable-protocol=tcp,udp,rtp --enable-parser=h264 --enable-bsf=h264_mp4toannexb --disable-gpl --disable-nonfree --enable-pic --enable-static --disable-shared "$extra"
   make -j2
   "$NDK/bin/${triple}19-clang" -shared -fPIC -I"$SRC" -I"$out" "$root/android/native-engines/demux.c" -L"$out/libavformat" -L"$out/libavcodec" -L"$out/libavutil" -lavformat -lavcodec -lavutil -lm -lz -landroid -llog -o "$root/android/native-engines/src/codec/jniLibs/$abi/libhalabdemux.so"
   "$NDK/bin/llvm-readelf" -h -d "$root/android/native-engines/src/codec/jniLibs/$abi/libhalabdemux.so"
   cp config.h "$root/results/native-build/ffmpeg-config-$abi.h"
   )
 done
)
status=0
# Run in a separate shell so a failed toolchain does not stop independent LibVLC and MediaCodec builds.
export -f build_ffmpeg
bash -c 'build_ffmpeg' >results/native-build/ffmpeg.log 2>&1 || status=1
echo "$status" >results/native-build/ffmpeg-status.txt
GRADLE="$PWD/.build/gradle/gradle-7.4/bin/gradle"
for flavor in Codec Vlc; do
  low="${flavor,,}"
  if "$GRADLE" --no-daemon -p android/native-engines "assemble${flavor}Debug" >"results/native-build/$low.log" 2>&1; then
    apk=$(find "android/native-engines/build/outputs/apk/$low/debug" -name '*.apk' -print -quit)
    cp "$apk" ".build/$low.apk"
    unzip -Z1 "$apk" | grep -E '^lib/(x86|armeabi-v7a)/' >"results/native-build/$low-abi.txt" || true
    "$ANDROID_HOME/build-tools/35.0.0/aapt" dump badging "$apk" >"results/native-build/$low-manifest.txt"
    if [[ "$low" == codec ]]; then
      for abi in x86 armeabi-v7a; do
        if ! grep -Fxq "lib/$abi/libhalabdemux.so" "results/native-build/$low-abi.txt"; then
          echo "BLOCKED: missing libhalabdemux.so for $abi" | tee -a results/native-build/ffmpeg-blocked.txt
          status=1
        fi
      done
    fi
    grep -F "sdkVersion:'19'" "results/native-build/$low-manifest.txt" || status=1
    sha256sum "$apk" >"results/native-build/$low-sha256.txt"
    adb install "$apk" >"results/native-build/$low-install.txt" 2>&1 || status=1
  else status=1; tail -60 "results/native-build/$low.log"; fi
done
# No private sources and no compiled APKs included in artifacts.
exit "$status"
