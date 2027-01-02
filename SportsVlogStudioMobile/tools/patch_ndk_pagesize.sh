#!/usr/bin/env bash
# Wrap NDK target clang launchers so every native link defaults to 16 KB ELF page alignment.
# Real launchers live in <bin>/_page16_real (same basename, so clang's basename-based target
# detection keeps working); the wrapper only appends the linker flag.
set -euo pipefail
NDK="${1:?usage: patch_ndk_pagesize.sh <ndk-dir>}"
BIN="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
[ -d "$BIN" ] || { echo "NDK bin dir not found: $BIN"; exit 1; }
REAL="$BIN/_page16_real"
count=0

wrap() {
  local f="$1"
  local name abs
  name="$(basename "$f")"
  if [ ! -e "$f" ] && [ ! -L "$f" ]; then
    return 0
  fi
  if [ -e "$REAL/$name" ] || [ -L "$REAL/$name" ]; then
    return 0
  fi
  abs="$(readlink -f "$f" || true)"
  if [ -z "$abs" ] || [ ! -e "$abs" ]; then
    echo "[ndk] skip $name (cannot resolve target)"
    return 0
  fi
  mkdir -p "$REAL"
  ln -sf "$abs" "$REAL/$name"
  rm -f "$f"
  cat > "$f" <<WRAP
#!/usr/bin/env bash
exec "$REAL/$name" "\$@" -Wl,-z,max-page-size=16384 -Qunused-arguments
WRAP
  chmod +x "$f"
  count=$((count + 1))
}

for f in "$BIN"/aarch64-linux-android*-clang "$BIN"/aarch64-linux-android*-clang++; do
  wrap "$f"
done
echo "[ndk] wrapped $count target clang launcher(s) with -Wl,-z,max-page-size=16384 in $BIN"
