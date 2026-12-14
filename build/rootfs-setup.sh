#!/bin/bash
# Runs INSIDE an ARM (armhf) Debian container during the GitHub build.
# Installs everything the jukebox needs into what becomes runtime.sqfs.
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y --no-install-recommends \
    python3 python3-pygame python3-mutagen python3-pip \
    mpv ffmpeg alsa-utils ca-certificates fonts-dejavu-core \
    procps iproute2
# QuickJS is a small backup JavaScript engine for YouTube (Node is the main one)
apt-get install -y --no-install-recommends quickjs || echo "quickjs not available, skipping"

# yt-dlp + its YouTube JavaScript helper, kept separate so the jukebox can
# put a newer copy on the USB stick ("Update YouTube engine" in Settings)
python3 -m pip install --no-cache-dir --break-system-packages --target /opt/ytdlp \
    yt-dlp yt-dlp-ejs certifi

# quick self-checks: fail the build early if something is broken
python3 -c "import pygame, mutagen; print('pygame', pygame.version.ver)"
PYTHONPATH=/opt/ytdlp python3 -m yt_dlp --version
mpv --version >/tmp/mpv-version.txt && head -n 1 /tmp/mpv-version.txt
ffmpeg -hide_banner -devices >/tmp/ff-devices.txt 2>&1 || true
grep -E "fbdev|alsa" /tmp/ff-devices.txt || echo "WARNING: ffmpeg fbdev/alsa output missing"

# slim it down
apt-get purge -y python3-pip || true
apt-get autoremove -y
apt-get clean
rm -rf /var/lib/apt/lists/* /usr/share/doc/* /usr/share/man/* /usr/share/info/* \
       /usr/share/locale/* /var/cache/* /usr/share/lintian
find / -xdev -name "__pycache__" -type d -prune -exec rm -rf {} + || true
