#!/usr/bin/env bash
# Build static ffmpeg + ffprobe CLI binaries for Android arm64 (API 26+).
# Usage: tools/build_ffmpeg_android.sh <out_dir>
# Outputs: <out_dir>/libffmpeg.so, <out_dir>/libffprobe.so
set -euo pipefail

OUT_DIR="${1:-$PWD/out_libs}"

curl_retry() {
  # curl_retry <url> <outfile>
  curl -fsSL --retry 6 --retry-delay 2 --retry-all-errors --connect-timeout 20 --max-time 420 -o "$2" "$1"
}
mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
WORK="$(mktemp -d)"
echo "[ff] work dir: $WORK"

API=26
NDK="${ANDROID_NDK_HOME:-${ANDROID_NDK_ROOT:-}}"
if [ -z "$NDK" ] || [ ! -d "$NDK" ]; then
  NDK="$(ls -d /usr/local/lib/android/sdk/ndk/* 2>/dev/null | sort -V | tail -1 || true)"
fi
if [ -z "$NDK" ] || [ ! -d "$NDK" ]; then
  echo "[ff] NDK not found, downloading r27c"
  curl -fsSL -o "$WORK/ndk.zip" https://dl.google.com/android/repository/android-ndk-r27c-linux.zip
  unzip -q "$WORK/ndk.zip" -d "$WORK"
  NDK="$WORK/android-ndk-r27c"
fi
echo "[ff] NDK: $NDK"
TOOLCHAIN="$NDK/toolchains/llvm/prebuilt/linux-x86_64"
CC="$TOOLCHAIN/bin/aarch64-linux-android${API}-clang"
CXX="$TOOLCHAIN/bin/aarch64-linux-android${API}-clang++"
AR="$TOOLCHAIN/bin/llvm-ar"
RANLIB="$TOOLCHAIN/bin/llvm-ranlib"
NM="$TOOLCHAIN/bin/llvm-nm"
STRIP="$TOOLCHAIN/bin/llvm-strip"
SYSROOT="$TOOLCHAIN/sysroot"

# ---------------------------------------------------------------- x264
cd "$WORK"
curl_retry https://github.com/mirror/x264/archive/refs/heads/master.tar.gz x264.tar.gz \
  || curl_retry https://code.videolan.org/videolan/x264/-/archive/master/x264-master.tar.gz x264.tar.gz
tar xzf x264.tar.gz
if [ -d x264-master ]; then cd x264-master; else cd x264-*; fi
export CC CXX AR RANLIB NM STRIP
./configure \
  --prefix="$WORK/prefix" \
  --host=aarch64-linux-android \
  --cross-prefix="$TOOLCHAIN/bin/llvm-" \
  --sysroot="$SYSROOT" \
  --enable-static --enable-pic --disable-cli --disable-opencl
make -j"$(nproc)"
make install
echo "[ff] x264 done"

# ---------------------------------------------------------------- ffmpeg
cd "$WORK"
if curl_retry https://ffmpeg.org/releases/ffmpeg-7.1.tar.xz ffmpeg.tar.xz; then
  tar xf ffmpeg.tar.xz
  cd ffmpeg-7.1
else
  curl_retry https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n7.1.tar.gz ffmpeg.tar.gz
  tar xzf ffmpeg.tar.gz
  cd FFmpeg-n7.1
fi
export PKG_CONFIG_PATH="$WORK/prefix/lib/pkgconfig"
export PKG_CONFIG_LIBDIR="$WORK/prefix/lib/pkgconfig"
./configure \
  --prefix="$WORK/ffprefix" \
  --target-os=android --arch=aarch64 --cpu=armv8-a \
  --enable-cross-compile \
  --cross-prefix="$TOOLCHAIN/bin/llvm-" \
  --cc="$CC" --cxx="$CXX" \
  --pkg-config=pkg-config \
  --sysroot="$SYSROOT" \
  --enable-gpl --enable-libx264 --enable-small \
  --enable-zlib \
  --disable-autodetect --disable-mediacodec --disable-jni \
  --disable-indevs --enable-indev=lavfi --disable-outdevs --disable-network \
  --disable-doc --disable-debug --disable-symver --disable-ffplay \
  --enable-static --disable-shared \
  --extra-cflags="-O2 -fPIC" \
  --extra-ldflags="-Wl,-z,max-page-size=16384" \
  --extra-libs="-lm"
make -j"$(nproc)" ffmpeg ffprobe
"$STRIP" --strip-all ffmpeg ffprobe
echo "[ff] key components:"
grep -E "CONFIG_(LAVFI_INDEV|BMP_ENCODER|PNG_ENCODER|LIBX264_ENCODER|AAC_ENCODER|ZLIB) " ffbuild/config_components.h || true
cp -f ffmpeg "$OUT_DIR/libffmpeg.so"
cp -f ffprobe "$OUT_DIR/libffprobe.so"
if [ -x "$TOOLCHAIN/bin/llvm-readelf" ]; then
  echo "[ff] ffmpeg NEEDED:"; "$TOOLCHAIN/bin/llvm-readelf" -d ffmpeg | grep NEEDED || true
  echo "[ff] ffprobe NEEDED:"; "$TOOLCHAIN/bin/llvm-readelf" -d ffprobe | grep NEEDED || true
fi
ls -la "$OUT_DIR"
echo "[ff] done"
