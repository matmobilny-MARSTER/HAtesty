#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${GITHUB_REPOSITORY:-}" = matmobilny-MARSTER/HAtesty
cd "$(dirname "$0")/.."
root="$PWD"; mkdir -p .build/ffmpeg results
sdkmanager --install 'ndk;25.2.9519653'
NDK="$ANDROID_HOME/ndk/25.2.9519653/toolchains/llvm/prebuilt/linux-x86_64"
SRC="$root/.build/ffmpeg/ffmpeg-6.1.2"
curl -fL --retry 2 --max-time 120 https://ffmpeg.org/releases/ffmpeg-6.1.2.tar.xz -o .build/ffmpeg/source.tar.xz
sha256sum .build/ffmpeg/source.tar.xz | tee results/ffmpeg-source-sha256.txt
tar -xf .build/ffmpeg/source.tar.xz -C .build/ffmpeg
for abi in x86 armeabi-v7a; do
  if [[ "$abi" == x86 ]]; then arch=x86; triple=i686-linux-android; extra=(--disable-asm); else arch=arm; triple=armv7a-linux-androideabi; extra=(--enable-asm --enable-neon --enable-runtime-cpudetect); fi
  out="$root/.build/ffmpeg/$abi"; dest="$root/app/src/integrated/jniLibs/$abi"; mkdir -p "$out" "$dest"
  (
  cd "$out"
  "$SRC/configure" --target-os=android --arch="$arch" --enable-cross-compile --cc="$NDK/bin/${triple}19-clang" --ar="$NDK/bin/llvm-ar" --ranlib="$NDK/bin/llvm-ranlib" --nm="$NDK/bin/llvm-nm" --strip="$NDK/bin/llvm-strip" --sysroot="$NDK/sysroot" --disable-programs --disable-doc --disable-debug --disable-autodetect --disable-avdevice --disable-avfilter --enable-swscale --disable-swresample --disable-everything --enable-avformat --enable-avcodec --enable-avutil --enable-network --enable-demuxer=rtsp,sdp,rtp --enable-protocol=tcp,udp,rtp --enable-parser=h264 --enable-decoder=h264 --enable-bsf=h264_mp4toannexb --disable-gpl --disable-nonfree --enable-pic --enable-static --disable-shared "${extra[@]}"
  if [[ "$abi" == armeabi-v7a ]]; then
    grep -qx "#define HAVE_NEON 1" config.h
    grep -qx "#define CONFIG_RUNTIME_CPUDETECT 1" config.h
  fi
  make -j2
  "$NDK/bin/${triple}19-clang" -shared -fPIC -I"$SRC" -I"$out" "$root/native/demux.c" -L"$out/libavformat" -L"$out/libavcodec" -L"$out/libavutil" -L"$out/libswscale" -lavformat -lavcodec -lswscale -lavutil -lm -lz -landroid -llog -o "$dest/libhalabdemux.so"
  "$NDK/bin/llvm-readelf" -h -d "$dest/libhalabdemux.so" > "$root/results/integrated-${abi}-elf.txt"
  cp config.h "$root/results/integrated-${abi}-config.h"
  )
done
