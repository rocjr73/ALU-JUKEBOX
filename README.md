# ALU Jukebox for OneSauce

A jukebox for the AtGames Legends Ultimate (ALU) running OneSauce v2. It does four things:

- **Local Radio**: stations from your state, plus your own list in `stations.txt`.
- **Internet Radio**: the top stations worldwide, or browse by genre, by country or by name.
- **YouTube**: search with the on-screen keyboard (or a USB keyboard). Videos play full screen and the next result plays when one ends.
- **USB Music**: MP3, FLAC, OGG, M4A and WAV files from the OneSauce USB or any other USB drive. You can play a single song, a whole folder, or shuffle everything.

It looks like a 1950s jukebox: a wood cabinet, glowing bubble tubes with rising bubbles, chrome trim, title-strip song cards (A1, A2…) and a spinning record on the Now Playing screen. It also has Favorites and a play queue. After 90 seconds without input, the jukebox switches to Now Playing on its own. It can show what's playing on the BitLCD marquee.

---

## 1. Build it (GitHub does this for you)

1. Create a new GitHub repository, for example `alu-jukebox`.
2. Upload everything in this folder to it, including the hidden `.github` folder.
3. Open the repository's **Actions** tab. The "Build ALU Jukebox" run starts by itself and takes about 20–40 minutes. To start it by hand, click **Run workflow**.
4. When the run turns green, open it and download **alu-jukebox** under *Artifacts*.

## 2. Copy it to the OneSauce USB

Unzip the download. It contains a `content` folder. Copy that folder onto the root of your OneSauce USB so it merges with the `content` folder that's already there. You should end up with:

```
<USB>/content/jukebox/            ← the jukebox (launch.sh, runtime.sqfs, app/ …)
<USB>/content/retrofe/launchers.linux/jukebox.conf
<USB>/content/retrofe/collections/Jukebox/…
```

## 3. Add it to the OneSauce menu

Open `content/retrofe/collections/Main/menu.txt` on the USB in a text editor. In some themes this file is in another collection's folder. Add this line where you want the jukebox to appear:

```
Jukebox
```

The format matches the other collections listed in that file. If your OneSauce build has an "Apps" or "Tools" collection, you could put the jukebox there instead. To do that, copy `ALU Jukebox.jukebox` into that collection's folder and give it the `jukebox` launcher.

For your music, put songs in a `Music` folder on any USB drive. Subfolders like `Artist/Album` work fine.

## 4. First start

- The jukebox asks you to press each control once: joystick directions, OK, Back, and so on. Steps marked optional can be skipped by pressing BACK.
- Pick your state the first time you open Local Radio.
- On the first launch it also writes `content/jukebox/diagnostics.txt`. **If anything doesn't work, send me that file and `jukebox.log`.**

## Controls

| Button | What it does |
|---|---|
| Joystick | Move. Left/Right jumps a page in long lists |
| OK | Play or open |
| MENU | Options: play next, add to queue, add to favorites, play YouTube as audio only |
| BACK | Go back. Hold it to jump to the home screen |
| During a video | OK pauses, Left/Right skip 10 s, Up/Down change the volume, BACK stops |
| Now Playing | OK pauses, Left/Right go to the previous/next song, Up/Down change the volume |

## The BitLCD marquee

The jukebox makes a "Now Playing" picture: the album, station or video art plus the title. I don't know exactly how OneSauce sends pictures to the BitLCD, so you set that up once in `content/jukebox/marquee.sh`:

1. On a PC, look in `diagnostics.txt` under *marquee hints*. It lists the OneSauce files that mention bitlcd.
2. Open one of those files and find the command that shows a picture.
3. Put that command into `MARQUEE_SHOW` in `marquee.sh`, using `"$IMG"` where the picture goes.
4. Match the picture size to your BitLCD art under `[marquee]` in `config.ini` (`width` and `height`).

Then use **Settings → Test the marquee**. If your BitLCD shows up as a second screen (`/dev/fb1` in diagnostics), set `method = framebuffer` in `config.ini` and you can skip `marquee.sh`.

## Settings and files (all in `content/jukebox/` on the USB)

- `config.ini`: every setting. It's created on the first run and you can edit it on a PC.
- `stations.txt`: your own stations, one per line as `Name | stream URL`.
- `favorites.json`, `recent_searches.json`: saved by the jukebox.
- `[ui] bubbles = no` in `config.ini` turns off the moving bubbles if the cabinet feels slow.
- `jukebox.log`: what happened on the last run. `jukebox.log.1` is the run before that.

## When something goes wrong

- **The screen stays on OneSauce, or goes black:** in Settings, change **Screen mode** to `fbdev` or `sdl`. You can also set `[display] backend` in `config.ini`. If you can't see the screen at all, edit `config.ini` on a PC.
- **YouTube videos don't show:** the jukebox tries `mpv-drm`, then `mpv-gpu`, then `ffmpeg-fbdev`, and remembers the first one that works. You can pick one under **Settings → Video player**. Setting **YouTube plays: Audio only** always works.
- **YouTube stops working one day:** YouTube changes often. Use **Settings → Update YouTube engine**, which needs internet.
- **No sound:** go to **Settings → Audio output** and try each device.
- **Nothing happens at all:** check `jukebox.log`. It says whether `runtime.sqfs` mounted.

## How it works (for the curious)

OneSauce's own Linux doesn't include Python, mpv or yt-dlp. So `runtime.sqfs` is a small ARM Debian system (Python + pygame, mpv, ffmpeg, yt-dlp, Node.js) that `launch.sh` mounts read-only and runs the jukebox inside. Nothing on the ALU itself is changed. The jukebox code is plain Python in `app/`, so you can tweak it without rebuilding.

Test on a PC (Linux, needs pygame and mpv): `JUKEBOX_WINDOW=1 JUKEBOX_DATA=/tmp/jbx python3 app/jukebox.py`
