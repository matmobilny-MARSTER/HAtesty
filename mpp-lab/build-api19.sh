#!/usr/bin/env bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${GITHUB_REPOSITORY:-}" = matmobilny-MARSTER/HAtesty
ROOT="$PWD"
OUT="$ROOT/mpp-results"
WORK="$ROOT/.build/mpp-api19"
PIN=9b56348cc61393c84662e6d6dd78feae67773a36
mkdir -p "$OUT" "$WORK"
exec > >(tee "$OUT/build.log") 2>&1
stage=source
trap 'rc=$?; printf "MPP_LAB_STATUS stage=%s exit=%d physical_panel=NOT_TESTED hardware_decode=NOT_TESTED\n" "$stage" "$rc" | tee "$OUT/status.txt"' EXIT
git init -q "$WORK/source"
git -C "$WORK/source" remote add origin https://github.com/rockchip-linux/mpp.git
git -C "$WORK/source" fetch --depth 1 origin "$PIN"
git -C "$WORK/source" checkout -q --detach FETCH_HEAD
test "$(git -C "$WORK/source" rev-parse HEAD)" = "$PIN"
SRC="$WORK/source"
printf '%s\n' "$PIN" > "$OUT/upstream-commit.txt"
# Evidence for legacy chipset, driver device and source-documented kernel support.
grep -n -A3 'add_soc_config("RK3066, RK3188"' "$SRC/mpp/soc.cmake" | tee "$OUT/soc.txt"
grep -n -A5 -B2 'ROCKCHIP_SOC_RK3188\|/dev/vpu_service' "$SRC/osal/driver/vcodec_service.c" > "$OUT/legacy-device.txt"
grep -n -i -E '3\.10|RK3188|legacy' "$SRC/doc/Rockchip_Developer_Guide_MPP_EN.md" > "$OUT/upstream-compatibility.txt" || true
cp mpp-lab/README.md mpp-lab/Inspect-Philips.ps1 "$OUT/"
stage=ndk
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$PATH"
sdkmanager --install 'ndk;25.2.9519653'
NDK="$ANDROID_HOME/ndk/25.2.9519653"
TOOLS="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
test -x "$TOOLS/armv7a-linux-androideabi19-clang"
stage=configure
cmake -S "$SRC" -B "$WORK/build" -G Ninja \
  -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=armeabi-v7a -DANDROID_PLATFORM=android-19 \
  -DANDROID_ARM_NEON=ON -DANDROID_STL=c++_static \
  -DCMAKE_BUILD_TYPE=Release -DMPP_SOC=RK3188 \
  -DMPP_PROJECT_NAME=rockchip_mpp -DBUILD_TEST=ON \
  2>&1 | tee "$OUT/configure.log"
cp "$WORK/build/CMakeCache.txt" "$OUT/"
grep -E 'ANDROID_PLATFORM:|ANDROID_ABI:|MPP_SOC:' "$WORK/build/CMakeCache.txt"
stage=compile
cmake --build "$WORK/build" --target mpi_dec_test --parallel 2 2>&1 | tee "$OUT/compile.log"
stage=elf
LIB=$(find "$WORK/build" -type f -name 'librockchip_mpp.so*' -print -quit)
BIN=$(find "$WORK/build" -type f -name mpi_dec_test -print -quit)
test -n "$LIB" && test -n "$BIN"
"$TOOLS/llvm-readelf" -h -d -n "$LIB" | tee "$OUT/library-elf.txt"
"$TOOLS/llvm-readelf" -h -d -n "$BIN" | tee "$OUT/test-elf.txt"
grep -E 'Machine:.*ARM' "$OUT/library-elf.txt" "$OUT/test-elf.txt"
# Compilation is not runtime compatibility; shell permission != Android app permission.
mkdir -p "$OUT/probe"
cp "$BIN" "$OUT/probe/"
for f in "$(dirname "$LIB")"/librockchip_mpp.so*; do
  cp -L "$f" "$OUT/probe/$(basename "$f")"
done
find "$SRC" -maxdepth 2 -type f \( -iname 'license*' -o -iname 'notice*' -o -iname 'copying*' \) -exec cp {} "$OUT/probe/" \;
stage=fixture
ffmpeg -hide_banner -loglevel error -f lavfi -i testsrc2=size=1280x720:rate=15 -t 10 -an -c:v libx264 -preset ultrafast -profile:v baseline -pix_fmt yuv420p -g 15 -bf 0 -f h264 "$OUT/probe/test-720p15.h264"
(cd "$OUT/probe" && sha256sum * > ../probe-sha256.txt)
stage=compile_pass
echo 'MPP_API19_BUILD=PASS; RK3188 hardware and Android application permissions: NOT_TESTED'
