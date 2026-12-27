# Clip Archive

[简体中文](README.md) · **English**

Developed by **往事却寻** · Windows x64 · [MIT License](LICENSE)

Find, trim and combine **Apex Legends** and **Rainbow Six Siege** recordings from **Medal** and **Outplayed**. Clip Archive runs on your PC and opens in your browser. Each installation indexes the player's own files. The Windows release and repository contain no personal recordings.

**[Download the Windows launcher](https://github.com/hym051230/Clip-Archive/releases/latest)** · [All releases](https://github.com/hym051230/Clip-Archive/releases)

The v0.4.0 interface uses Simplified Chinese. This guide includes the on-screen labels so you can follow along.

[Quick start](#quick-start) · [Search](#find-a-highlight) · [Montages](#build-a-montage) · [Tagging](#analyze-and-correct-tags) · [Single clips](#trim-one-recording) · [Privacy](#local-data-and-privacy) · [Development](#run-from-source)

## Quick start

1. On the release page, expand **Assets** and download the file ending in `windows-x64.exe`. Keep it somewhere convenient. The launcher requires Windows 10 or 11 x64 and .NET Framework 4.8. It is unsigned. A matching SHA-256 checksum file is available with the release.
2. Double-click the launcher. The first run of this version downloads about 127 MB from Python.org and PyPI, verifies the packages and installs a private runtime under `%LOCALAPPDATA%\ClipArchive\runtime`. You can run it offline afterward. No separate Python installation or system PATH change is needed.
3. Wait for the [local library](http://127.0.0.1:17872/) to open. If your recordings are missing, open **录像目录** (Recording folders), choose **浏览…** (Browse) or paste a folder path and click **添加** (Add). Select **保存并扫描** (Save and scan).
4. Open a thumbnail, choose **分析画面** (Analyze video), then **预览选段** (Preview selection). Adjust the start and end if needed. **导出 Discord 版** (Export for Discord) saves a new MP4. Open **导出文件夹** (Exports) to find it.

**Upgrading from an earlier release?** Pause the old batch analysis, wait for any export to finish and close the old tab. Run the new launcher. Your local library, favorites and edits carry over. Choose **重新分析** (Reanalyze) on a clip to refresh older results. The first analysis may take longer while the app rebuilds its local HUD reference cache.

## Find a highlight

Clip Archive checks the Windows Videos folder and common `Medal/Clips`, `Overwolf/Outplayed` and `Outplayed` locations on local drives. It scans at startup and about every two minutes while the library is in use. It looks for MP4, M4V and MOV files whose paths or names identify either game. Removing a folder hides those recordings from the library and leaves the originals in place.

When available, the app reads recording metadata from Outplayed backups and the local Medal clip database. Imported favorites, tags and event times depend on what the recorder saved. Whole-match kills are never distributed across individual clips.

| What you want | Where to go |
| --- | --- |
| Search across games | Choose **全部高光** (All highlights) and press **Ctrl+K**. Enter multiple terms to require all of them. |
| Narrow the results | Choose **筛选** (Filter) or click tags. Search works within the active sidebar section and filters. |
| Save a favorite | Click the heart. **我的收藏** (Favorites) shows your saved clips. |
| Fix a label | Edit the title, map, legend or operator, kills, Apex rank or combat tags in the player. Click **保存信息** (Save). |
| Find the source file | Select **原文件** (Original file) to locate it in File Explorer. |
| Compare copies | **重复片段** (Duplicates) compares file sizes and complete SHA-256 hashes. It leaves every copy intact. A re-encode will generally have a different hash. |
| Review the week | **每周最佳高光** (Weekly highlights) shows up to three scored clips per Monday–Sunday week by local recording date. Current filters apply. Exact duplicates within a week count once. |

Try `R6 Azami 1v3`, `Apex R99` or `R6 headshot 4K`. Here `4K` means four kills. `R99` and `R-99` match the same weapon. A weapon tag means the HUD showed that weapon during the clip. A `1v3` tag describes a situation the player faced. Review the footage to see who secured the kill or won the round.

## Build a montage

To make a short reel of your favorite plays, start in **我的收藏** (Favorites), filter by game or weapon, then click **自动合集** (Auto montage) beside the results. The editor starts with the current selection. You can also open **自动合集** from the sidebar.

1. **Choose the footage.** Select today's best, this week's kills, one legend or operator, a date range, the current results or **手选片段** (Manual selection). Use **仅收藏** to restrict any selection to favorites. The weekly kills preset requires timed kill events. Other presets may use the middle of a recording when event times are missing.
2. **Set a time limit.** Choose 30 seconds, 60 seconds or 3 minutes. A montage can contain up to 24 selections. If the footage runs short, the export ends after the last selection.
3. **Review the sequence.** Drag selections to reorder them, remove unwanted shots and click **连播选段** (Play sequence). Use **撤销** to undo an edit or **重新选段** to generate a new selection.
4. **Choose the presentation.** Export at 720p or 1080p with a 16:9, 9:16 or 4:3 canvas, or use the first selection's aspect ratio. A blurred background or black bars preserve the whole image. A center crop fills the canvas and can cut off HUD elements. Choose hard cuts, fades or crossfades. Optional title text adds a two-second opening. Leave the watermark field blank for a clean frame.
5. **Add optional music.** Use **选择本地配乐** (Choose local music) to select a local WAV, MP3, OGG, Opus, M4A, AAC or FLAC file that you own or have permission to use. Adjust game audio and music separately. Short tracks loop during rendering. **自动踩点** (Beat sync) can move nearby joins when the app detects a clear rhythm. It skips adjustments that would change the detected kill count in either selection.
6. **Export and check the result.** Choose **导出合集** (Export montage). The player previews source footage and its original sound. The final render adds the opening, transitions and soundtrack. Listen to the finished MP4 before sharing.

Music selection and beat analysis run locally. The app looks for rhythm in the first three minutes of the file. Keep the file in place until export finishes. Music selections expire when the local service exits.

## Analyze and correct tags

1. Start with a few examples of each map and character. If the recorder supplied no labels, manually label several different recordings per map and character. The recognizer compares portraits, room names and minimap features against examples from your library.
2. Open **画面分析** (Video analysis) and select **补全缺失标签** (Fill missing labels). Leave **补全战斗标签** checked to include combat tags and older clips, with favorites prioritized. After adding reference clips, use the rematch option to revisit missing maps, characters and Apex ranks.
3. Review **画面补全** (Detected labels). Use **采用** (Accept) or **撤销** (Undo) in the player. Strong matches can fill empty fields. Lower-confidence matches remain suggestions. Manual edits, including deliberately cleared fields, take priority. Separate combat tags with spaces or commas. **恢复自动** restores generated tags.

The quick pass samples keyframes. Detailed analysis checks about four frames per second. One recording may enter both passes, so the progress count measures tasks. Large libraries can take hours. Pause and resume from completed tasks or prioritize a specific clip in the player.

### Reading the results

- **Apex** uses the lower-left player portrait, the upper-right ranked badge and RP panel, and the active weapon icon and ammo indicator. When the division is unclear the app may show only the tier. Damage is the highest stable cumulative reading visible in the clip and may include damage dealt before recording began. Estimated health excludes shields.
- **Siege** uses operator icons, room captions, score notices and the round HUD. It looks for the player's headshot bonus and English WON or LOST banners. Remaining health is approximate. The default blue-versus-red HUD works best.
- **Layout and accuracy** depend on visible HUD landmarks. The analyzer checks for black borders, stretched footage and edge-anchored layouts including 4:3, 16:10 and ultrawide recordings. It can inspect landscape gameplay inside a portrait canvas. A crop that removed part of the HUD cannot be reversed. Spectating, overlays, color settings, HUD scale and game updates can all affect results.
- **Combat tags** describe visual clues. For example, **贴脸秒人** combines movement, damage and a fast finish. It does not measure distance. **残血反杀** marks a finish shortly after a low-health signal. A high highlight score helps choose a clip and does not measure recognition accuracy.

## Trim one recording

Existing recorder events can suggest ranges immediately. Run analysis to add visual evidence, then select a suggestion or drag the timeline handles. **设起点** and **设终点** set the start and end at the playhead. You can also type times in seconds.

| Mode | What it keeps |
| --- | --- |
| Apex · **完整交战** (Full fight) | Starts about two seconds before first detected damage, with a nine-second lead-in when the opener is missing. Nearby hits, pushes and repositioning stay together. Opening the map alone does not end a fight. |
| Apex · **精彩瞬间** (Highlights) | Retains bursts of action around knockdowns and kills and skips longer gaps. Separate green ranges form one output file. |
| Apex · **极限操作** (Clutch) | Ranks suggestions by highlight score and allows extra buildup for low-health plays. |
| Rainbow Six Siege | Defaults to four seconds before a kill and 1.5 seconds after it. Choose 3–5 seconds before and 1–2 seconds after. Kills up to eight seconds apart can stay in one sequence within the same round. |

A single export can join up to 16 ranges. Manual endpoint changes return to one continuous range. Reselect the suggestion to restore its ranges. Preview before exporting, especially near menus, deaths or round transitions.

Choose the original aspect ratio or reframe to 16:9, 9:16 or 4:3. Select an audio track or mute it. The recommended game track can still contain voices mixed in by the recorder. Optional volume leveling targets −16 LUFS.

Choose a size cap of 10, 25, 50, 100 or 500 MB for a single clip. If the bitrate would be too low, shorten the selection or raise the cap. The app writes H.264 MP4 with AAC when sound is enabled. Filenames include available details such as game, kills within the selection, character, Apex rank and recording date. A number such as `(2)` keeps repeated exports separate.

## Local data and privacy

- The service listens on the loopback interface. The browser is the local control panel. No online game, recorder, GitHub or Discord login is required to use the library.
- Recordings stay in their original folders. The index, thumbnails, recognition cache, logs and rendered exports live under `%LOCALAPPDATA%\ClipArchive` by default. Finished files are in `exports`. The app never posts them to a Discord channel.
- Edits are linked to file paths. Moving a recording can detach its labels. To back up annotations, wait for the service to exit and copy `archive.sqlite3`. Keep personal data, footage and soundtracks out of source control.
- Closing a browser tab leaves active jobs running. The service normally exits after about ten idle minutes without requests or active jobs. Double-click the launcher to reopen it.
- If a source codec will not play in your browser, open the original in a local media player or try exporting a compatible MP4.

## Run from source

Choose **Use this template** to create a repository, clone the project or download the source ZIP. Install [64-bit Python for Windows](https://www.python.org/downloads/windows/) with pip, venv and Tk support. Python 3.14 is recommended. Double-click **Start.cmd** to create a virtual environment and install dependencies, or run the following in PowerShell from the repository root.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app.py --no-browser --stay-open
```

Use `--port` for a different port and `--data` for an isolated data directory. The browser interface uses plain HTML, CSS and JavaScript without a separate frontend build.

| Files | Responsibility |
| --- | --- |
| `app.py`, `archive.py`, `metadata.py` | Local HTTP service, SQLite index, scanning and recorder metadata |
| `frames.py`, `hudlayout.py`, `recognition.py` | Decoding, HUD alignment and local reference matching |
| `apex*.py`, `r6vision.py`, `siegeintel.py`, `weaponvision.py`, `fightvision.py` | Game-specific visual signals and event detection |
| `autoclip.py`, `cuts.py`, `highlights.py` | Analysis queue, suggested cuts, scoring and search tags |
| `media.py`, `montage.py`, `montage_render.py`, `music.py` | FFmpeg exports, montage planning, rendering and local soundtrack analysis |
| `web/` | Library, player and montage editor |

### Build the Windows launcher

On Windows x64 with .NET Framework 4.8, run `py -3 tools/build_windows.py`. The executable and SHA-256 file appear in `dist`. The build uses an explicit list of source files, interface assets, documentation and license files plus the [runtime manifest](tools/windows.lock). Use the launcher's `--prepare` option to provision and check the runtime without starting a library scan.

### Optional Discord developer activity

Developers can enable [VSCord](https://marketplace.visualstudio.com/items?itemName=LeonardSSH.vscord) in VS Code and merge the [example settings](tools/discord-presence.json) into their local `.vscode/settings.json`. Back up existing settings first. The example shows the version and author under Visual Studio Code and links to the public project. Change the link for your own fork. Running Clip Archive as a player does not enable this activity.

## Author and license

**往事却寻** developed Clip Archive and releases it under the [MIT License](LICENSE). Python, NumPy, OpenCV, PyAV, imageio-ffmpeg and other bundled or downloaded components retain their own licenses. This independent player tool has no affiliation with the game publishers or recording software vendors.
