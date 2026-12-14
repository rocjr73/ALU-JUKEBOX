#!/bin/sh
# ALU Jukebox launcher — started by RetroFE (OneSauce) on the ALU.
# It mounts the jukebox's own little Linux (runtime.sqfs), runs the jukebox
# inside it, then cleans everything up and hands you back to OneSauce.

HERE=$(cd "$(dirname "$0")" && pwd)
LOG="$HERE/jukebox.log"
ROOT=/tmp/alu-jukebox-root
RUNFLAG=/tmp/alu-jukebox.running
MQ="$HERE/.marquee"
# the USB drive this folder lives on: <usb>/content/jukebox  ->  <usb>
USBROOT=$(cd "$HERE/../.." 2>/dev/null && pwd)

[ -f "$LOG" ] && mv -f "$LOG" "$LOG.1" 2>/dev/null
exec >>"$LOG" 2>&1
echo "=== ALU Jukebox launch $(date) ==="
echo "folder: $HERE   usb: $USBROOT   user: $(id 2>/dev/null)"

# First run: write a diagnostics file you can share if something doesn't work
if [ ! -f "$HERE/diagnostics.txt" ]; then
    sh "$HERE/diagnose.sh" >"$HERE/diagnostics.txt" 2>&1
fi

if [ ! -f "$HERE/runtime.sqfs" ]; then
    echo "ERROR: runtime.sqfs is missing next to launch.sh"
    exit 1
fi

cleanup() {
    rm -f "$RUNFLAG"
    for m in "$ROOT/host/media" "$ROOT/host/mnt" "$ROOT/media/usb" "$ROOT/jukebox" \
             "$ROOT/etc/asound.conf" "$ROOT/etc/resolv.conf" "$ROOT/tmp" "$ROOT/dev/pts" \
             "$ROOT/dev" "$ROOT/sys" "$ROOT/proc" "$ROOT/run" "$ROOT"; do
        if grep -q " $m " /proc/mounts 2>/dev/null; then
            umount "$m" 2>/dev/null || umount -l "$m" 2>/dev/null
        fi
    done
}

# leftovers from a crash
cleanup
mkdir -p "$ROOT"

if ! mount -t squashfs -o loop,ro "$HERE/runtime.sqfs" "$ROOT" 2>/dev/null; then
    # some busybox builds want an explicit loop device
    LOOPDEV=$(losetup -f 2>/dev/null)
    if [ -n "$LOOPDEV" ] && losetup "$LOOPDEV" "$HERE/runtime.sqfs" && mount -t squashfs -o ro "$LOOPDEV" "$ROOT"; then
        echo "mounted via $LOOPDEV"
    else
        echo "ERROR: could not mount runtime.sqfs (is this running as root? does the kernel have squashfs?)"
        exit 1
    fi
fi

mount -t proc proc "$ROOT/proc"
mount -t sysfs sys "$ROOT/sys"
mount -o bind /dev "$ROOT/dev"
[ -d /dev/pts ] && mount -o bind /dev/pts "$ROOT/dev/pts"
mount -t tmpfs -o size=96m tmpfs "$ROOT/tmp"
mount -t tmpfs -o size=8m tmpfs "$ROOT/run"
mount -o bind "$HERE" "$ROOT/jukebox"
[ -n "$USBROOT" ] && mount -o bind "$USBROOT" "$ROOT/media/usb"
# other USB sticks / drives the ALU has mounted
# (made "slave" so cleaning up our copy can never unmount the real drives)
if [ -d /mnt ] && mount -o rbind /mnt "$ROOT/host/mnt" 2>/dev/null; then
    mount --make-rslave "$ROOT/host/mnt" 2>/dev/null
fi
if [ -d /media ] && mount -o rbind /media "$ROOT/host/media" 2>/dev/null; then
    mount --make-rslave "$ROOT/host/media" 2>/dev/null
fi

# internet name lookups
if [ -s /etc/resolv.conf ]; then
    mount -o bind /etc/resolv.conf "$ROOT/etc/resolv.conf" 2>/dev/null
else
    printf 'nameserver 8.8.8.8\nnameserver 1.1.1.1\n' >"$ROOT/tmp/resolv.conf"
    mount -o bind "$ROOT/tmp/resolv.conf" "$ROOT/etc/resolv.conf"
fi
# the ALU's own sound setup, if it has one
[ -s /etc/asound.conf ] && mount -o bind /etc/asound.conf "$ROOT/etc/asound.conf" 2>/dev/null

# Marquee helper: the jukebox (inside) drops requests in .marquee/request.txt,
# this loop (outside, where OneSauce's tools live) runs marquee.sh for them.
mkdir -p "$MQ"
rm -f "$MQ/request.txt"
touch "$RUNFLAG"
(
    last=""
    while [ -f "$RUNFLAG" ]; do
        if [ -f "$MQ/request.txt" ]; then
            cur=$(head -n 1 "$MQ/request.txt")
            if [ "$cur" != "$last" ]; then
                last=$cur
                action=${cur%% *}
                text=$(sed -n 2p "$MQ/request.txt")
                sh "$HERE/marquee.sh" "$action" "$MQ/now.png" "$text"
            fi
        fi
        sleep 1
    done
) &
WATCHER=$!

echo "starting jukebox..."
chroot "$ROOT" /usr/bin/env -i \
    HOME=/tmp LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/opt/node/bin \
    JUKEBOX_DATA=/jukebox JUKEBOX_TMP=/tmp/jukebox \
    XDG_RUNTIME_DIR=/run \
    python3 -u /jukebox/app/jukebox.py
echo "jukebox exited with code $?"

rm -f "$RUNFLAG"
sleep 1
kill "$WATCHER" 2>/dev/null
sh "$HERE/marquee.sh" restore "" "" 2>/dev/null
# stop anything still running inside the sandbox
for p in /proc/[0-9]*; do
    [ "$(readlink "$p/root" 2>/dev/null)" = "$ROOT" ] && kill -9 "${p#/proc/}" 2>/dev/null
done
sleep 0.5
cleanup
[ -n "$LOOPDEV" ] && losetup -d "$LOOPDEV" 2>/dev/null
echo "=== done $(date) ==="
exit 0
