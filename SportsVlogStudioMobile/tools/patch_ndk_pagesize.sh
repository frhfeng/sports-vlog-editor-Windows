#!/usr/bin/env bash
# Wrap NDK clang launchers so every native link defaults to 16 KB ELF page alignment.
set -euo pipefail
NDK="${1:?usage: patch_ndk_pagesize.sh <ndk-dir>}"
BIN="$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin"
[ -d "$BIN" ] || { echo "NDK bin dir not found: $BIN"; exit 1; }
count=0
wrap() {
  local f="$1"
  [ -e "$f" ] || return 0
  [ -e "$f.real" ] && return 0
  mv "$f" "$f.real"
  cat > "$f" <<'WRAP'
#!/usr/bin/env bash
SELF="$0"
exec "${SELF}.real" "$@" -Wl,-z,max-page-size=16384 -Qunused-arguments
WRAP
  chmod +x "$f"
  count=$((count + 1))
}
for f in "$BIN"/aarch64-linux-android*-clang "$BIN"/aarch64-linux-android*-clang++; do
  wrap "$f"
done
wrap "$BIN/clang"
wrap "$BIN/clang++"
echo "[ndk] wrapped $count clang launcher(s) with -Wl,-z,max-page-size=16384 in $BIN"
