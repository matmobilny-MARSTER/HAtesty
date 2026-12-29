#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${ANDROID_HOME:?}"
NDK="$ANDROID_HOME/ndk/25.2.9519653"
TC="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
WORK="$PWD/.native"; PREFIX="$WORK/install"; OUT="$PWD/app/src/ffmpeg/jniLibs/armeabi-v7a"
mkdir -p "$WORK" "$OUT"; cd "$WORK"
curl -fL --retry 2 https://ffmpeg.org/releases/ffmpeg-6.1.2.tar.xz -o ffmpeg-6.1.2.tar.xz
tar -xf ffmpeg-6.1.2.tar.xz; cd ffmpeg-6.1.2
./configure --prefix="$PREFIX" --target-os=android --arch=arm --cpu=armv7-a --enable-cross-compile --cc="$TC/armv7a-linux-androideabi19-clang" --cxx="$TC/armv7a-linux-androideabi19-clang++" --ar="$TC/llvm-ar" --nm="$TC/llvm-nm" --ranlib="$TC/llvm-ranlib" --strip="$TC/llvm-strip" --enable-shared --disable-static --disable-programs --disable-doc --disable-debug --disable-avdevice --disable-avfilter --disable-swscale --disable-swresample --disable-encoders --disable-muxers --disable-decoders --enable-decoder=h264 --disable-demuxers --enable-demuxer=rtsp,sdp,rtp --disable-protocols --enable-protocol=tcp,udp,rtp --disable-bsfs --enable-bsf=h264_mp4toannexb --disable-autodetect --enable-pic
make -j2; make install
for l in avformat avcodec avutil; do cp -L "$PREFIX/lib/lib$l.so" "$OUT/"; done
"$TC/armv7a-linux-androideabi19-clang" -shared -fPIC -I"$PREFIX/include" "$WORK/../native/demux.c" -L"$PREFIX/lib" -lavformat -lavcodec -lavutil -o "$OUT/libmatdemux.so"
for so in "$OUT"/*.so; do "$TC/llvm-readelf" -d "$so"; done | tee "$WORK/elf.txt"
# Record source and exact build config for LGPL audit. Source archive retained with build artifact.
cp ffbuild/config.log "$WORK/config.log"
