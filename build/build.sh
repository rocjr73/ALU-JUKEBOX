#!/bin/bash
# Builds the ready-to-copy ALU Jukebox package. Meant for GitHub Actions
# (see .github/workflows/build.yml) but also works on any Linux PC with
# Docker + QEMU (binfmt) set up for ARM.
set -euxo pipefail

TOP=$(cd "$(dirname "$0")/.." && pwd)
WORK="$TOP/work"
DIST="$TOP/dist/package"
NODE_MAJOR=22
IMAGE=debian:bookworm-slim

sudo rm -rf "$WORK" "$TOP/dist"
mkdir -p "$WORK" "$DIST/content"

# 1) ARM Linux with python, pygame, mpv, ffmpeg, yt-dlp
docker rm -f jbx-build 2>/dev/null || true
docker run --platform linux/arm/v7 --name jbx-build \
    -v "$TOP/build:/build:ro" "$IMAGE" bash /build/rootfs-setup.sh
mkdir -p "$WORK/rootfs"
docker export jbx-build | sudo tar -x -C "$WORK/rootfs"
docker rm -f jbx-build

R="$WORK/rootfs"

# 2) Node.js for ARMv7 — the JavaScript engine yt-dlp needs for YouTube
NODE_VER=$(curl -fsSL https://nodejs.org/dist/index.json | python3 -c "
import json,sys
for r in json.load(sys.stdin):
    if r['version'].startswith('v$NODE_MAJOR.') and 'linux-armv7l' in r['files']:
        print(r['version']); break")
curl -fsSL "https://nodejs.org/dist/$NODE_VER/node-$NODE_VER-linux-armv7l.tar.xz" -o "$WORK/node.tar.xz"
sudo mkdir -p "$R/opt/node"
sudo tar -xJf "$WORK/node.tar.xz" -C "$R/opt/node" --strip-components=1
sudo rm -rf "$R/opt/node/include" "$R/opt/node/share" "$R/opt/node/lib/node_modules/npm" "$R/opt/node/lib/node_modules/corepack"
echo "node $NODE_VER"

# 3) yt-dlp wrapper (prefers an updated copy on the USB stick)
sudo tee "$R/usr/local/bin/yt-dlp" >/dev/null <<'EOF'
#!/bin/sh
# YTDLP_EXTRA comes from config.ini [youtube] ytdlp_args
export PYTHONPATH=/jukebox/ytdlp:/opt/ytdlp
export XDG_CACHE_HOME=/tmp/yt-dlp-cache
exec python3 -m yt_dlp $YTDLP_EXTRA "$@"
EOF
sudo chmod 755 "$R/usr/local/bin/yt-dlp"

# 4) mount points launch.sh uses, and files it binds over
sudo mkdir -p "$R/jukebox" "$R/media/usb" "$R/host/mnt" "$R/host/media" "$R/run" "$R/tmp" "$R/dev/pts" "$R/proc" "$R/sys"
sudo rm -f "$R/etc/resolv.conf" "$R/etc/hostname" "$R/etc/hosts"
sudo touch "$R/etc/resolv.conf" "$R/etc/asound.conf"
printf '127.0.0.1 localhost\n' | sudo tee "$R/etc/hosts" >/dev/null
sudo rm -f "$R/.dockerenv"

# 5) squash it (gzip: every squashfs-capable kernel can read it)
sudo mksquashfs "$R" "$DIST/content/jukebox-runtime.sqfs" -comp gzip -noappend -all-root -no-progress
du -h "$DIST/content/jukebox-runtime.sqfs"

# 6) lay out the USB package
cp -r "$TOP/package/jukebox" "$DIST/content/jukebox"
mv "$DIST/content/jukebox-runtime.sqfs" "$DIST/content/jukebox/runtime.sqfs"
cp -r "$TOP/app" "$DIST/content/jukebox/app"
find "$DIST/content/jukebox/app" -name "__pycache__" -prune -exec rm -rf {} +
cp -r "$TOP/package/retrofe" "$DIST/content/retrofe"
cp "$TOP/README.md" "$DIST/content/jukebox/README.md"
# Windows-friendly: make sure scripts have Linux line endings
find "$DIST" -name "*.sh" -exec sed -i 's/\r$//' {} +
sudo chown -R "$(id -u):$(id -g)" "$DIST"
echo "Package ready in $DIST"
ls -la "$DIST/content" "$DIST/content/jukebox"
