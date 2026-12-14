#!/bin/sh
# ALU Jukebox -> BitLCD marquee hook. Runs on the ALU side (outside the
# jukebox sandbox), so it can use the same BitLCD tool OneSauce uses.
#
#   sh marquee.sh show    /path/to/now.png "Song — Artist"
#   sh marquee.sh restore "" ""             (jukebox closed: put art back)
#
# The jukebox already makes the picture (now.png, size set in config.ini
# [marquee] width/height). You only need to tell this script HOW to put a
# picture on your BitLCD. To find out how OneSauce does it, on a PC open
# your OneSauce USB and search the "content" folder for files containing
# "bitlcd" or "marquee" (launchers, .sh or .conf files). Copy the command
# it uses into MARQUEE_SHOW below, using "$IMG" for the picture.

ACTION="$1"
IMG="$2"
TEXT="$3"
HERE=$(cd "$(dirname "$0")" && pwd)

# ---------------------------------------------------------------- set me up
# Leave empty to do nothing. Examples (NOT tested on your cabinet):
#   MARQUEE_SHOW='/path/to/bitlcd_tool "$IMG"'
#   MARQUEE_SHOW='cp "$IMG" /path/the/bitlcd/watches/marquee.png'
MARQUEE_SHOW=''
#   What to show when the jukebox closes (e.g. your OneSauce default art)
MARQUEE_RESTORE=''
# ---------------------------------------------------------------------------

case "$ACTION" in
    show)
        if [ -n "$MARQUEE_SHOW" ] && [ -f "$IMG" ]; then
            eval "$MARQUEE_SHOW"
        fi
        ;;
    restore)
        if [ -n "$MARQUEE_RESTORE" ]; then
            eval "$MARQUEE_RESTORE"
        fi
        ;;
esac
exit 0
