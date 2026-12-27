# Clip Archive

[简体中文](README.md) · **English**

Developed by **往事却寻** · Windows x64 · [MIT License](LICENSE)

Find, trim and combine **Apex Legends** and **Rainbow Six Siege** recordings from **Medal** and **Outplayed**. Clip Archive runs as a local Windows desktop app with an optional browser view. Each installation indexes the player's own files. The Windows release and repository contain no personal recordings.

**[Download the Windows launcher](https://github.com/hym051230/Clip-Archive/releases/latest)** · [All releases](https://github.com/hym051230/Clip-Archive/releases)

**New in v0.5.0** · English and Simplified Chinese · Minimize to tray · Automatic analysis and export · Pause while gaming · Hardware encoding

[Quick start](#quick-start) · [Background tasks](#automate-new-recordings) · [Encoding](#choose-an-encoder) · [Search](#find-a-highlight) · [Montages](#build-a-montage) · [Tagging](#analyze-and-correct-tags) · [Single clips](#trim-one-recording) · [Privacy](#local-data-and-privacy) · [Development](#run-from-source)

## Quick start

1. On the release page, open **Assets** and download `Clip-Archive-v0.5.0-windows-x64.exe`. Keep it somewhere convenient. The launcher requires Windows 10 or 11 x64 and .NET Framework 4.8. It is unsigned. You can compare the result of `Get-FileHash .\Clip-Archive-v0.5.0-windows-x64.exe` in PowerShell with the accompanying `.sha256` file.
2. Double-click the launcher. On the first run of this version it downloads about 127 MB from Python.org and PyPI, verifies the packages and unpacks a private runtime under `%LOCALAPPDATA%\ClipArchive\runtime\0.5.0`. You can use the library offline afterward. No separate Python installation or system PATH change is needed.
3. In the desktop window, click **EN** in the top bar for English. Click **中文** to switch back. The app remembers the choice in that WebView or browser profile. Recording titles and your own labels keep their original text.
4. If your videos are missing, choose **Folders** → **Browse…** or paste a path and click **Add**. Select **Save and scan**. If Apex or Siege is running, the initial automatic scan waits until you exit the game.
5. Open a thumbnail and click **Analyze** in the player. Choose a suggested cut, click **Preview** and adjust the endpoints. **Export for Discord** saves an MP4 on your PC. Open **Exports folder** to review it before sharing.

**Upgrading?** Pause any batch analysis, let exports finish and close the old version. The new launcher uses a separate runtime and keeps your index, favorites and edits. Choose **Reanalyze** in the player to update older results. The first analysis may take longer while the app builds its local HUD reference cache.

### Desktop and browser modes

- **Minimize** sends the window to the Windows notification area. Double-click the tray icon or choose **Open** to restore it. Leave it minimized to watch for recordings while you play.
- **Close** or **Quit** stops background work. A clip or montage export you started manually can finish after the window closes. Pending automatic jobs last only for the current session.
- The desktop view uses the Microsoft Edge WebView2 Runtime installed on the machine. The launcher includes the SDK bindings and loader. If the runtime is unavailable, the app opens in your default browser. To choose browser mode directly, run `.\Clip-Archive-v0.5.0-windows-x64.exe --browser` in PowerShell.
- In browser mode, keep the [local library](http://127.0.0.1:17873/) open while working. Closing the tab leaves active jobs running. The service normally exits after about ten idle minutes without requests or jobs. With automatic tasks enabled, it keeps watching for recordings. Turn both switches off before closing the tab to let the service exit.

## Automate new recordings

Click the sliders button **Settings & updates** in the top bar. Under **New recordings**, both switches start off. You can enable either one independently. The panel shows progress, queued work, the most recent export or a pause reason.

| Switch | What happens |
| --- | --- |
| **Analyze automatically** | Checks new clips for combat events and fills missing tags. Manual edits take priority. |
| **Export automatically** | Saves the highest-rated suggested play from each new clip at its original aspect ratio, up to 25 MB. Clips with no suitable cut are skipped. The export uses the suggested audio track or the first available track, with volume leveling. |
| **Export automatically** alone | Uses existing events when possible. If needed, it analyzes footage to choose a cut without saving that analysis to the library. |

Settings persist across launches. The app uses file modification times to consider only new recordings made while it is running and the relevant switch is on. Adding a folder establishes a new starting point. To process older recordings, use [batch analysis](#analyze-and-correct-tags) or open a clip manually.

### What pauses during a match

The app checks Windows process names about once per second for Apex (`r5apex.exe`) and Siege (`RainbowSix.exe`), including known DirectX and Vulkan variants. While a game is running, periodic library scans, hardware tests and automatic update checks wait. Video analysis, including analysis you started yourself, pauses at a processing checkpoint. Automatic encoding stops and retries from the beginning after the game exits. **Manual exports continue** and can compete with the game for CPU or GPU time.

The automatic worker handles one recording at a time at low priority. Batch analysis also limits decoder threads and yields between frames. Resource use varies with video format and resolution. If Windows cannot report process names, tasks pause until detection recovers. A renamed executable may go undetected.

## Choose an encoder

Go to **Settings & updates** → **Performance** → **Video encoder**. Clip Archive tests each hardware encoder with a short local H.264 encode. **Automatic** picks the first working option in this order.

1. **NVIDIA NVENC**
2. **Intel QSV**
3. **AMD AMF**
4. **CPU · x264**

Unavailable hardware options are disabled. You can select a working device or force software encoding. If hardware encoding fails, the app retries with the CPU. The setting applies to manual clips, automatic exports and montages. Decoding, filters, visual analysis and audio processing can still use the CPU. If you opened settings during a game, reopen the panel afterward to run the tests.

## Updates

**Settings & updates** → **Updates** → **Check automatically** is on by default. While running, the app checks GitHub for the latest stable release about once a day. A failed request may be retried later. Turn the switch off to disable scheduled checks. **Check now** requests a one-time check. Use **Releases ↗** to review changes and download a new launcher yourself. The app never installs an update automatically.

## Find a highlight

Clip Archive checks the Windows Videos folder and common `Medal/Clips`, `Overwolf/Outplayed` and `Outplayed` locations on local drives. It scans at startup and about every two minutes while the library is in use. It looks for MP4, M4V and MOV files whose paths or names identify either game. Removing a folder hides those recordings from the library and leaves the originals in place.

When available, the app reads recording metadata from Outplayed backups and the local Medal clip database. Imported favorites, tags and event times depend on what the recorder saved. Whole-match kills are never distributed across individual clips.

| What you want | Where to go |
| --- | --- |
| Search across games | Choose **All highlights** and press **Ctrl+K**. Enter multiple terms to require all of them. |
| Narrow the results | Choose **Filters** or click tags. Search works within the active sidebar section and filters. |
| Save a favorite | Click the heart. **Favorites** shows your saved clips. |
| Fix a label | Edit the title, map, legend or operator, kills, Apex rank or combat tags in the player. Click **Save changes**. |
| Find the source file | Select **Original** to locate it in File Explorer. |
| Compare copies | **Duplicates** compares file sizes and complete SHA-256 hashes. It leaves every copy intact. A re-encode will generally have a different hash. |
| Review the week | **Weekly picks** shows up to three scored clips per Monday–Sunday week by local recording date. Current filters apply. Exact duplicates within a week count once. |

Try `R6 Azami 1v3`, `Apex R99` or `R6 headshot 4K`. Here `4K` means four kills. `R99` and `R-99` match the same weapon. A weapon tag means the HUD showed that weapon during the clip. A `1v3` tag describes a situation the player faced. Review the footage to see who secured the kill or won the round.

## Build a montage

To make a short reel of your favorite plays, start in **Favorites**, filter by game or weapon, then click **Montage** beside the results. The editor starts with the current selection. You can also open **Montage** from the sidebar.

1. **Choose the footage.** Select today's best, this week's kills, one legend or operator, a date range, the current results or **Pick clips**. Use **Favorites only** to restrict any selection to favorites. The weekly kills preset requires timed kill events. Other presets may use the middle of a recording when event times are missing.
2. **Set a time limit.** Choose 30 seconds, 60 seconds or 3 minutes. A montage can contain up to 24 selections. If the footage runs short, the export ends after the last selection.
3. **Review the sequence.** Drag selections to reorder them, remove unwanted shots and click **Play all**. Choose **Undo** to restore a removed shot or **Regenerate** for a new selection.
4. **Choose the presentation.** Export at 720p or 1080p with a 16:9, 9:16 or 4:3 canvas, or use the first selection's aspect ratio. A blurred background or black bars preserve the whole image. A center crop fills the canvas and can cut off HUD elements. Choose hard cuts, fades or crossfades. Optional title text adds a two-second opening. Leave the watermark field blank for a clean frame.
5. **Add optional music.** Use **Choose local music** to select a local WAV, MP3, OGG, Opus, M4A, AAC or FLAC file that you own or have permission to use. Adjust game audio and music separately. Short tracks loop during rendering. **Sync cuts to beats** can move nearby joins when the app detects a clear rhythm. It skips adjustments that would change the detected kill count in either selection.
6. **Export and check the result.** Choose **Export montage**. The player previews source footage and its original sound. The final render adds the opening, transitions and soundtrack. Montages use 60 fps H.264 and AAC without a Discord size cap. Listen to the finished MP4 before sharing.

Music selection and beat analysis run locally. The app looks for rhythm in the first three minutes of the file. Keep the file in place until export finishes. Music selections expire when the local service exits.

## Analyze and correct tags

1. Start with a few examples of each map and character. If the recorder supplied no labels, manually label several different recordings per map and character. The recognizer compares portraits, room names and minimap features against examples from your library.
2. Open **Analyze** in the top bar. Leave **Include combat tags and older analyses** checked to prioritize favorites. If you added reference clips, choose **Retry missing maps, characters and Apex ranks**. Start the batch with **Fill missing tags**.
3. Review **Auto-tagged**. Use **Accept** or **Undo** in the player. Strong matches can fill empty fields. Lower-confidence matches remain suggestions. Manual edits, including deliberately cleared fields, take priority. Separate combat tags with spaces or commas. Select **Restore auto** to return to generated tags.

The quick pass samples keyframes. Detailed analysis checks about four frames per second. One recording may enter both passes, so the progress count measures tasks. Large libraries can take hours. Pause and resume from completed tasks or prioritize a specific clip in the player.

### Reading the results

- **Apex** uses the lower-left player portrait, the upper-right ranked badge and RP panel, and the active weapon icon and ammo indicator. When the division is unclear the app may show only the tier. Damage is the highest stable cumulative reading visible in the clip and may include damage dealt before recording began. Estimated health excludes shields.
- **Siege** uses operator icons, room captions, score notices and the round HUD. It looks for the player's headshot bonus and English WON or LOST banners. Remaining health is approximate. The default blue-versus-red HUD works best.
- **Layout and accuracy** depend on visible HUD landmarks. The analyzer checks for black borders, stretched footage and edge-anchored layouts including 4:3, 16:10 and ultrawide recordings. It can inspect landscape gameplay inside a portrait canvas. A crop that removed part of the HUD cannot be reversed. Spectating, overlays, color settings, HUD scale and game updates can all affect results.
- **Combat tags** describe visual clues. For example, **Close range** combines movement, damage and a fast finish. It does not measure distance. **Low-health clutch** marks a finish shortly after a low-health signal. A high highlight score helps choose a clip and does not measure recognition accuracy.

## Trim one recording

Existing recorder events can suggest ranges immediately. Run analysis to add visual evidence, then select a suggestion or drag the timeline handles. **Set in** and **Set out** set the start and end at the playhead. You can also type times in seconds.

| Mode | What it keeps |
| --- | --- |
| Apex · **Full fight** | Starts about two seconds before first detected damage, with a nine-second lead-in when the opener is missing. Nearby hits, pushes and repositioning stay together. Opening the map alone does not end a fight. |
| Apex · **Highlights** | Retains bursts of action around knockdowns and kills and skips longer gaps. Separate green ranges form one output file. |
| Apex · **Clutch** | Ranks suggestions by highlight score and allows extra buildup for low-health plays. |
| Rainbow Six Siege | Defaults to four seconds before a kill and 1.5 seconds after it. Choose 3–5 seconds before and 1–2 seconds after. Kills up to eight seconds apart can stay in one sequence within the same round. |

A single export can join up to 16 ranges. Manual endpoint changes return to one continuous range. Reselect the suggestion to restore its ranges. Preview before exporting, especially near menus, deaths or round transitions.

Choose the original aspect ratio or reframe to 16:9, 9:16 or 4:3. Select an audio track or mute it. The recommended game track can still contain voices mixed in by the recorder. Optional volume leveling targets −16 LUFS.

Choose a size cap of 10, 25, 50, 100 or 500 MB for a single clip. If the bitrate would be too low, shorten the selection or raise the cap. The app writes H.264 MP4 with AAC when sound is enabled. Filenames include available details such as game, kills within the selection, character, Apex rank and recording date. A number such as `(2)` keeps repeated exports separate.

## Local data and privacy

- The service listens on the loopback interface. Both desktop and browser modes use a local interface at `127.0.0.1`, normally on port `17873`. No online game, recorder, GitHub or Discord login is required to use the library.
- Recordings stay in their original folders. The index, thumbnails, recognition cache, logs and rendered exports live under `%LOCALAPPDATA%\ClipArchive` by default. Finished files are in `exports`. The app never posts them to a Discord channel.
- Edits are linked to file paths. Moving a recording can detach its labels. To back up annotations, wait for the service to exit and copy `archive.sqlite3`. Keep personal data, footage and soundtracks out of source control.
- `preferences.json` stores encoder and update preferences. `automation.json` stores the two automatic task switches. The desktop WebView profile lives under `WebView`. The logs and database can contain personal file paths.
- Game detection compares executable names locally. Release checks send the app version in the request to GitHub. Footage, audio, paths, tags and process names stay on your machine. The app needs no music service connection.
- If a source codec will not play in the desktop window or browser, open the original in a local media player or try exporting a compatible MP4.

## Run from source

Choose **Use this template** to create a repository, clone the project or download the source ZIP. Install [64-bit Python for Windows](https://www.python.org/downloads/windows/) with pip, venv and Tk support. Python 3.14 is recommended. Double-click **Start.cmd** to create a virtual environment, install dependencies and open the library in your browser. Source runs use browser mode by default on port `17873`. To run tests and start the service yourself, use PowerShell from the repository root.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app.py --no-browser --stay-open
```

With the flags above, open [the library](http://127.0.0.1:17873/) yourself and press **Ctrl+C** in PowerShell to stop the service. Use `--port` for a different port and `--data` for an isolated data directory. The browser interface uses plain HTML, CSS and JavaScript without a separate frontend build.

| Files | Responsibility |
| --- | --- |
| `app.py`, `archive.py`, `metadata.py` | Local HTTP service, SQLite index, scanning and recorder metadata |
| `frames.py`, `hudlayout.py`, `recognition.py` | Decoding, HUD alignment and local reference matching |
| `apex*.py`, `r6vision.py`, `siegeintel.py`, `weaponvision.py`, `fightvision.py` | Game-specific visual signals and event detection |
| `autoclip.py`, `cuts.py`, `highlights.py` | Analysis queue, suggested cuts, scoring and search tags |
| `media.py`, `montage.py`, `montage_render.py`, `music.py` | FFmpeg exports, montage planning, rendering and local soundtrack analysis |
| `automation.py`, `preferences.py`, `acceleration.py` | Background jobs, game detection, update checks and encoder tests |
| `web/` | Library, player, montage editor, language switch and settings |
| `tools/Launcher.cs`, `tools/Desktop.cs` | Runtime setup, WebView2 window and tray controls |

### Build the Windows launcher

On Windows x64 with .NET Framework 4.8, run `py -3 tools/build_windows.py`. The executable and SHA-256 file appear in `dist`. The build uses an explicit list of source files, interface assets, documentation and license files plus the [runtime manifest](tools/windows.lock). Use the launcher's `--prepare` option to provision and check the runtime without starting a library scan.

The build downloads Microsoft.Web.WebView2 `1.0.3405.78` from NuGet and verifies its pinned SHA-256. For an offline build, set `CLIP_ARCHIVE_WEBVIEW_SDK` to the local path of that exact `.nupkg` before running the build. The same checksum applies. The launcher embeds the two .NET bindings, x64 loader and license for offline extraction. The WebView2 Runtime is a separate system component. The first launch still needs the Python packages listed in the manifest.

### Optional Discord developer activity

Developers can enable [VSCord](https://marketplace.visualstudio.com/items?itemName=LeonardSSH.vscord) in VS Code and merge the [example settings](tools/discord-presence.json) into their local `.vscode/settings.json`. Back up existing settings first. The example shows the version and author under Visual Studio Code and links to the public project. Change the link for your own fork. Running Clip Archive as a player does not enable this activity.

## Author and license

**往事却寻** developed Clip Archive and releases it under the [MIT License](LICENSE). Python, NumPy, OpenCV, PyAV, imageio-ffmpeg, WebView2 and other bundled or downloaded components retain their own licenses. This independent player tool has no affiliation with the game publishers or recording software vendors.
