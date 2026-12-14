#!/bin/sh
# Collects facts about the ALU that matter for the jukebox.
# Output goes to jukebox/diagnostics.txt on the USB (written on first launch;
# delete that file to make it run again).
echo "ALU Jukebox diagnostics — $(date)"
echo; echo "## system";   uname -a; id; cat /proc/cpuinfo 2>/dev/null | grep -iE "model name|Hardware|CPU arch|Features" | sort -u
echo; echo "## memory";   free 2>/dev/null || cat /proc/meminfo | head -3
echo; echo "## kernel filesystems"; grep -E "squashfs|tmpfs" /proc/filesystems
echo; echo "## loop devices"; ls /dev/loop* 2>&1 | head
echo; echo "## screen"
ls -l /dev/fb* /dev/dri 2>&1
for f in /sys/class/graphics/fb*; do
    [ -d "$f" ] && echo "$f: size=$(cat $f/virtual_size 2>/dev/null) bpp=$(cat $f/bits_per_pixel 2>/dev/null) stride=$(cat $f/stride 2>/dev/null) name=$(cat $f/name 2>/dev/null)"
done
ls /sys/class/drm 2>&1
echo; echo "## input devices"; cat /proc/bus/input/devices 2>/dev/null | grep -E "^N:|^H:"
echo; echo "## sound"; cat /proc/asound/cards 2>&1; ls /dev/snd 2>&1; [ -f /etc/asound.conf ] && cat /etc/asound.conf
echo; echo "## mounts"; cat /proc/mounts
echo; echo "## network"; cat /etc/resolv.conf 2>&1; ip -4 addr 2>/dev/null || ifconfig 2>/dev/null
echo; echo "## tools"; for t in mount losetup chroot busybox; do printf "%s: " $t; command -v $t || echo missing; done
echo; echo "## marquee hints (files mentioning bitlcd under content/)"
HERE=$(cd "$(dirname "$0")" && pwd)
find "$HERE/.." -maxdepth 4 \( -name "*.sh" -o -name "*.conf" -o -name "*.txt" -o -name "*.ini" -o -name "*.xml" \) \
    -size -300k 2>/dev/null | grep -v "/jukebox/" | while read -r f; do grep -il "bitlcd" "$f" 2>/dev/null; done | head -20
echo; echo "## processes"; ps 2>/dev/null | head -40
