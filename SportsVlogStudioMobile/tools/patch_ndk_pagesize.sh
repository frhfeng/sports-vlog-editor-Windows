#!/usr/bin/env bash
# Wrap NDK target clang launchers so every native link defaults to 16 KB ELF page alignment.
# - symlinks: keep a same-basename link under <bin>/_page16_real so clang's basename-based
#   target detection still works; wrapper execs it and appends the linker flag.
# - regular files/scripts: rename in place to <name>.orig (same directory, keeps dirname logic)
#   and exec that from the wrapper, so there is never a self-referencing symlink loop.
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
  if [ -e "$f.orig" ] || [ -d "$REAL/$name" ] || [ -e "$REAL/$name" ] || [ -L "$REAL/$name" ]; then
    return 0
  fi
  if [ -L "$f" ]; then
    abs="$(readlink -f "$f" || true)"
    if [ -z "$abs" ] || [ ! -e "$abs" ] || [ "$abs" = "$f" ]; then
      echo "[ndk] skip symlink $name"
      return 0
    fi
    mkdir -p "$REAL"
    ln -s "$abs" "$REAL/$name"
    rm -f "$f"
    cat > "$f" <<WRAP
#!/usr/bin/env bash
exec "$REAL/$name" "\$@" -Wl,-z,max-page-size=16384 -Qunused-arguments
WRAP
  else
    mv "$f" "$f.orig"
    cat > "$f" <<WRAP
#!/usr/bin/env bash
SELF="\$0"
exec "\${SELF}.orig" "\$@" -Wl,-z,max-page-size=16384 -Qunused-arguments
WRAP
  fi
  chmod +x "$f"
  count=$((count + 1))
}

for f in "$BIN"/aarch64-linux-android*-clang "$BIN"/aarch64-linux-android*-clang++; do
  wrap "$f"
done
echo "[ndk] wrapped $count target clang launcher(s) with -Wl,-z,max-page-size=16384 in $BIN"
