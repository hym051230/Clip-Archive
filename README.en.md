# Clip Archive

[简体中文](README.md) · **English**

Developed by **往事却寻** · Windows x64 · [MIT License](LICENSE)

Find, trim and combine **Apex Legends** and **Rainbow Six Siege** recordings from **Medal**, **Outplayed** and **NVIDIA Instant Replay**. Clip Archive runs as a local Windows desktop app with an optional browser view. Each installation indexes the player's own files. The Windows release and repository contain no personal recordings.

**[Download the Windows x64 installer](https://github.com/hym051230/Clip-Archive/releases/latest)** · [All releases](https://github.com/hym051230/Clip-Archive/releases)

**v2.4.0 stable** · [Montage Studio 3.0](#montage-studio-30) · [Smart Editing 6.0](#smart-editing-60) · [Ranked and unranked Apex edits](#ranked-and-unranked-apex-edits) · [Three-tier Apex editing](#three-tier-apex-editing) · [GPU acceleration](#gpu-acceleration) · [Smart Editing 5.0](#smart-editing-50) · [Auto Edit](#auto-edit-and-my-projects) · [Batch removal](#removing-originals-by-filter) · [Desktop workspace 2.0](#desktop-workspace-20) · [Kill-based highlights](#kill-based-highlights) · [Montage Studio 2.0](#montage-studio-20) · [Smart Editing 4.0](#smart-editing-40) · [Smart import and audio preview](#smart-import-and-audio-preview) · [Audio preferences](#audio-preferences) · [Upgrade](#upgrade-from-an-earlier-version) · [Updates](#updates) · [NVIDIA Instant Replay](#nvidia-instant-replay) · [Resource use](#resource-use) · [Feedback and contributions](#feedback-and-contributions)

### Montage Studio 3.0

**Check the kills before adding music.** Suppose an R6 recording opens with a single kill and ends with a double. If the review shows 2/3, jump to the missed time in the source and choose **Restore missing**. Keep both fights and trim the wait between them.

1. **Auto Edit review** counts confirmed, kept, missed and repeated kills by source time. Lock important cuts or compress gaps. If the timeline is too long, extend the budget or split it into separate projects at recording boundaries. Each episode supports 15 minutes and 180 cuts, with up to 20 episodes per batch. Open and export or queue each episode separately. Restore skips manual exclusions and unsafe ranges.
2. **Studio audit** covers recordings still on the main track. Review coverage after trimming, retiming or duplicating a cut. Replays never increase coverage. The audit compares confirmed event markers against the timeline. If a kill has no marker, correct it in the original battle timeline first.
3. **Sound → Smart beat sync** reads a local track you have permission to use. Inspect beats, accents and the high-energy section. Pick Competitive, Montage, Cinematic, Funny or Minimal, then choose **Apply style and sync**. The editor favors strong beats for key kills and can slow short highlights to 0.75× or 0.5×. Undo is available. Unclear rhythm, a tight budget or timed layers such as captions can restrict adjustments. No music account is required.
4. **Framing** can follow the first 4:3 recording or pad it with bars, blur, a local picture or a built-in theme. Stretch fills the canvas and changes proportions. In 9:16, **HUD protection** retains full-width strips at the top and bottom and enlarges the fight between them. The render follows motion near the reticle within a limited range. Pixels lost before import cannot be recovered.
5. **Sound → Audio workbench** shows per-track waveforms with short auditions, solo, mute, 0–150% levels, mic denoising and local presets by recorder and track count. All cuts of a recording share its mix. Optional leveling, peak limiting and music ducking apply during rendering. Any source activity, including gunfire, can trigger ducking. Voices already mixed into game audio cannot be isolated. Source playback uses the default track. Use a **rendered preview** to check the full mix, transitions and vertical framing.
6. **Delivery and recovery** let you pick a frame, edit a byline and chapters, and save a JPG cover and TXT description in Exports. Nothing is posted automatically. Auto Edit projects keep up to eight previous revisions. Reconnect music after reopening. Choose Quiet, Balanced or Performance and queue up to 12 waiting projects. No new queued item starts during gameplay. Closing the app clears waiting items. On retry, exports with more than five cuts can reuse valid, completed render blocks.

### Smart Editing 6.0

Open **Auto Edit**, choose a single recording or recent reel, enable **Analyze missing events** and preview your picks. A recent reel rechecks up to 12 candidates per run. To refresh a specific older recording, run analysis again in the player.

- **R6 kills and clutches**　The app cross-checks personal points, the friendly operator icon, ID shapes on both sides of the kill feed and recorder markers. Assist and round-win points alone cannot award a kill. One-to-one matching keeps simultaneous credits separate. With streak merging enabled, an opening kill and a later double kill in one round can stay as two cuts without the wait.
- **R6 tags**　Pre-aim, movement, headshots, penetration and 1v1 through 1v5 situations inform suggestions. Five kills within three minutes in one detected round need feed or manual confirmation for each kill and a win to qualify as an **Ace**. Otherwise they remain a **Possible ace**. The timer icon can indicate a plant. A **Post-plant retake** requires a subsequent kill, an explicit disable event and a win. The icon alone cannot identify who disabled the device.
- **Apex fights**　The planner traces knocks and eliminations back through damage changes, armor breaks, weapon swaps and movement. With safe retention enabled, a map obscuring a fight can block automatic trimming. Review the reason and original under **Excluded**.
- **Battle timeline**　Inspect cuts, results and cues on the original recording in review or in the player. Cycle through overlapping markers. **Replay** shows two seconds on either side. Add, remove or move markers and undo or redo edits. Preview again after correcting an event to rebuild the selection.
- **Local learning**　Turn on **Settings & updates → Cut preferences → Learn from trims and corrections**. Each game keeps 24 recent learning entries. The app groups corrections by Medal, Outplayed and NVIDIA. Consistently moving kill markers can extend future cuts by up to two seconds for that recorder. Repeatedly rejecting weak detections lowers their confidence. Learning cannot add or revoke confirmed kills. Inspect, undo or clear the history, or switch learning off to pause both training and its effects.
- **Highlight scoring**　Adjust weights per game in **Settings & updates → Highlight scoring**. Expand the recording score in the player for a breakdown out of 100. Cut scores compare suggestions within a clip. Confidence is shown separately.

| Default weights | Kills in clip | Damage gained | Confirmed wipe / Ace | Clutch | Streak | Technique |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Apex | 30 | 20 | 20 | 15 | 10 | 5 |
| R6 | 35 | — | 20 | 25 | 10 | 10 |

Feed matching runs in local memory without saving ID shapes. R6 tests used real English gameplay and simulated Chinese labels and 4:3 layouts. Occlusion, scaling, colors and HUD changes can affect results. Check the preview before exporting.

### Ranked and unranked Apex edits

Open **Auto Edit → Single clip** or **Recent reel**, enable **Analyze missing events** and choose **Review cuts**. Both modes support Chinese and English game HUDs independently of the app language. Each recent reel checks up to **12** of the newest candidates, including clips analyzed by older versions.

- **Ranked** · The upper-right feed must match two opponents’ knockdown IDs to their bleed-outs. To show **Knockdown → squad wipe**, Clip Archive also checks for a direct elimination of the last opponent, three personal RP awards and the squad wipe bonus.
- **Unranked** · No RP is required. Clip Archive matches your knockdowns to the same opponents’ bleed-outs or direct eliminations. Center-screen messages provide a cross-check. **Personal kill confirmed** indicates a verified elimination. **Squad wipe confirmed** requires an explicit wipe notification. **Teammate finish** keeps the closing exchange in the cut. Only your kills count.
- **Timing** · Damage changes help trace the opening shots before the first knockdown. The cut keeps the fight through the final confirmation. Compact and Fast trim only the padding. If the fight exceeds the limit, raise the maximum duration and review again. The kill, assist and participation counters play no part in confirming a wipe.

ID shapes are compared locally without saving player IDs or screenshots. Manual markers take priority. Tests cover real footage with a Chinese HUD and simulated English HUDs. Layout, scaling and obscured text can affect recognition. Inconclusive footage falls back to the three-tier rules below.

### Three-tier Apex editing

Open **Auto Edit → Single clip** or **Recent reel**, then choose **Review cuts**. With default protection enabled, Apex follows three rules.

1. **Clear fight boundaries.** Damage, armor breaks and other combat cues guide the edit using your existing preferences.
2. **Confirmed kills with an unclear opener.** With nearby knockdowns, **Knockdown lead-in** keeps the exchange from before the knockdown through the finish. Otherwise **Kill timing** keeps up to 8 seconds before and 3 seconds after each kill. Overlapping windows merge. Simultaneous credits count individually.
3. **No confirmed kill time.** Skip automatic selection. Knockdowns, assists, damage or a kill total alone do not qualify. You can add a kill on the player timeline and try again.

Cuts can skip downtime between separate fights. Shorter targets trim padding first. If the group still cannot fit, increase the duration and review again. Map interruptions and unreliable gaps remain protected by default. Manual ranges remain available. Background single-file export supports up to 16 ranges. For longer sequences, create a project in Auto Edit.

New-recording automation and automatic Montage Studio picks use the same rules. Regenerate after upgrading to apply the changes. Existing projects and MP4s stay intact.

### GPU acceleration

Enable **GPU acceleration** in **Auto Edit** or **Settings & updates → Performance**. Both controls share one local preference, off by default. The next Auto Edit analysis or new-recording task tries Windows D3D11VA decoding. Auto Edit shows the active decoder or CPU fallback in the progress bar. Recordings with verified events can go straight to selection unless they need a recheck.

- **Compatibility** depends on the adapter, driver and source codec. Windows can use compatible NVIDIA, AMD or Intel decoders. If hardware is unavailable, fails or stops early, software decoding takes over without counting earlier kills twice. Detection still runs on the CPU. MP4 exports use the separate **Video encoder** setting with automatic selection, NVENC, QSV, AMF or CPU.
- **Long recordings** in a recent reel share the same limit of 12 recent candidates per request. Shorter sources run first. Progress accounts for source duration and shows the position in the current recording. **Use ready clips** stops further analysis and opens review, even from Quick create. Completed results remain available. Unfinished recordings start from the beginning on a later run. To skip analysis entirely, clear **Analyze missing events** before starting.
- **Resource use** stays bounded to one analysis at a time. Interactive analysis slows down under system load. Background analysis keeps its queue profile and pauses during gameplay. The library reads candidate data on demand. Fixed audio tracks skip role detection. Multi-part cuts reuse encoded video when timing and stream parameters match, preserving music and audio mixing. Other projects use the regular renderer.

### Smart Editing 5.0

To make a ranked reel, open **Auto Edit → Recent reel**, choose **Last 30 days**, **Apex Legends**, **Ranked** and **3K+**, then select **Favorites only** and **Exclude used clips**. Under **Max length → Custom**, enter `8` and click **Review cuts**.

1. **Filter recordings.** Require confirmed kill timestamps, select a legend or operator and filter by highlight tags such as headshots, wallbangs, clutches, aces, streaks, close-range kills or squad wipes. Tags describe the recording. Review the exact moment in the player. The Apex damage filter uses in-clip gain. Unknown gains cannot meet a positive threshold.
2. **Review picks.** Choose best first, oldest first, newest first or shuffle. Check the recording count, segment count, kills and estimated duration. **Excluded** explains why in-scope clips were skipped. Check or uncheck candidates and drag or use the arrows to reorder. Deselecting keeps the original.
3. **Recut one clip.** Click a recording to replay it. Switch between Suggested, Compact and Fast when available. Shorter cuts keep the selected kills. **Play selected** follows your order and skips the gaps. Preview transitions and the final mix in Montage Studio.
4. **Create project.** Confirmation saves a new timeline in My projects. Review again if a source or kill timestamp has changed. **Quick create** skips the review. Starting another task or quitting the app clears the temporary review.

**Apex match type.** A normal scan uses explicit recorder metadata first, then title or filename labels and recognizable rank information. Insufficient evidence leaves the mode unknown. Filter or search for ranked and unranked games in the library, or override the mode in the player. Restore automatic detection to remove an override. R6 has no Apex mode field.

**Used clips.** A successful MP4 export counts, including single clips, background edits, Studio reels and overlays. Previews, drafts and failed exports do not count. Exclusion accounts for the file version and known exact duplicates. Removing a project keeps its usage history. Under **Used clips**, forget a recording or clear history without deleting files. Upgrading imports only older exports whose project sources can be verified.

**Learn from reel choices.** Enable this separately for each game in **Cut preferences**. It starts off. Only confirmed recent reels that you reviewed contribute feedback. Each project casts at most one vote per category. When exclusions exceed keeps by at least three of the last 12 votes, similar plays rank lower within the same kill and damage tier. Keeping them can reverse this. Inspect, pause or clear these counts independently of trim learning. Preferences stay local.

### Auto Edit and My projects

Open **Workspace → Auto Edit** in the sidebar, or click the wand in the single-clip player to start with the current recording.

1. **Single clip.** Choose a recording by game, character, tag or favorite status. Auto Edit selects fights with verified kill timestamps and orders them chronologically.
2. **Recent reel.** Pick today, the past 24 hours, 7 days, 30 days or a custom local date range. Limit the pool to a game or favorites. Multi-kills rank first, with in-clip damage gain breaking Apex ties. Known exact duplicates are skipped. A reel needs at least two eligible recordings and can contain up to 180 segments. An R6 recording can contribute multiple fights from the same round.
3. **Format.** For a landscape Bilibili reel, try 16:9, 1080p, a 60-second limit and a fade. Other options include 9:16, 4:3 and source aspect. Keep the 30s, 60s and 3 min presets or select **Custom** under **Max length** and enter 1–15 whole minutes. Enter `8` for an eight-minute cap. The app never repeats footage to fill time. Check **Also export MP4** to render immediately after the project is saved. Uploads stay manual.
4. **My projects.** Each generation creates its own editable timeline. Choose **Edit** to trim or **Audio** to add local music and adjust source and music levels. Edits save automatically. Play or locate the rendered MP4. Re-exporting creates a new file. Use **•••** to rename or remove the project. Originals and exported MP4s stay on disk.

**Analyze missing events** checks unprocessed recordings with missing kill times and rechecks ranked and unranked Apex clips analyzed by earlier versions. Processing runs locally and covers up to 12 of the newest candidates per recent reel. Analysis pauses during gameplay and can be canceled. Knockdowns alone, zero-kill overrides or missing kill timestamps do not qualify. Use the regular Studio for manual selections.

**v2.1.1 fixes missing R6 kills within a round.** With streak merging enabled by default, an opening kill and a later double kill stay in order as two segments with the idle gap removed. If time is tight, Auto Edit trims surrounding footage first and skips a round if it still cannot fit. It uses confirmed kills and respects detected boundaries such as death and round end. Generate a new reel to apply the fix. Existing projects and MP4s stay unchanged.

New background auto clips also appear here when they fit the Studio limits of 15 minutes and 180 segments. Projects need their original recordings. Reconnect local music when reopening a project. Insertion and start offsets are retained. The local project catalog, `auto-edits.sqlite3`, is separate from the current migration backup.

### Removing originals by filter

- **One or many.** Use the trash icon in Quick view or the player. For multiple clips, Ctrl-click or Shift-click and choose **Delete selected**. Or combine library search, game, recorder, duration and file size under **Filters → Delete filtered clips** to review matches across pages. Saved searches only store filter criteria.
- **Check your selection.** Review up to 500 files per batch. Search by name or path to narrow the list. Hidden rows are deselected. Favorites and originals used in Auto Edit projects start locked. Unlock and check them individually. Type the number to confirm 10 or more selections or any protected recording. No kills detected can include missed kills, so preview before deleting.
- **Impact and recovery.** Confirming moves originals to the Windows Recycle Bin. Recorders, projects and drafts may lose access. Existing exports stay on disk. Only verified regular recordings on local fixed drives qualify. Changed files, links and unsupported operations are skipped. The app has no permanent deletion fallback. Restore files to their original locations from the Recycle Bin, then rescan.

### Desktop workspace 2.0

- **Find clips and actions.** Press `Ctrl+K` to look up clips or jump to Drafts, Tasks and other tools. Use ↑ / ↓ to select, Enter to open and Esc to close. Press `/` to search the current library view. Quick find stores the last four opened clip IDs locally. Choose **Clear recent** to remove them.
- **Save filters.** In Favorites, try R6 with at least three kills and sort by kill count. Choose **Filters → Save current filters** and give this search a name. **Saved filters** in the sidebar runs it against the current library. Up to 20 sets of filters, keywords, tags and sort order stay in the current desktop or browser profile.
- **Quick view.** Focus a card and press Space, or use its preview button. Press ← / → to browse or Esc to close. Previews start muted and use the default source audio when unmuted. Open the full player for compatibility playback, audio audition or precise cuts.
- **Pick across views.** Choose **Select** or Ctrl-click a card. Shift-click selects a range. The bottom strip keeps your selection as you switch games, sources and filters. Click a thumbnail to remove it. Send up to 24 clips to **Montage Studio** in selection order. Handpicked clips can include zero-kill recordings. The target duration still limits the timeline. Leaving selection mode or reloading the page clears the selection.
- **Restore your workspace.** Collapse the sidebar to make room for clips. Normal startup restores window size, position and maximized state, adjusting to available displays. If the desktop view fails, retry it while the background service keeps running. Window placement stays in the local `desktop-window.json` file.

The first load creates a local library snapshot. Favorite and tag edits can then transfer only changed records and reuse unchanged cards. A service restart, a mismatched snapshot or a library above 32,768 records can trigger a full read. In a synthetic library of 3,000 entries, the compressed response for one edit was 578 bytes versus 85,139 bytes for the full list. These figures measure list transfer size only.

### Kill-based highlights

**Featured**, weekly picks, dashboard replays and automatic montages prioritize kills that occurred during the recording. A recent date, favorite or high score cannot promote a clip with no confirmed kills. The home carousel hides when no clip qualifies. The recordings stay in the library.

- **Apex**　Rank by in-clip kills, then by the change in the upper-right damage counter. With two kills each, a clip going from 300 to 780 (+480) beats one going from 2,000 to 2,090 (+90). At about four samples per second, three matching readings within a short window confirm a value. A hidden HUD never resets the counter. Sustained drops and unreadable counters leave the value blank. Occlusion, spectating or delayed updates can still cause missed damage.
- **Siege**　More kills in the recording rank higher. Recorder markers and visual confirmations are paired by time to avoid double counting. Your corrected timeline takes priority.
- **Automatic cuts**　A confirmed kill must fall inside the retained ranges. Damage, knockdowns, assists, filenames and total counts alone cannot qualify a cut. Add or remove kill markers on the timeline to correct mistakes. An explicitly cleared or zero kill count blocks automatic cuts. Manual trims, manual Studio picks and existing drafts remain available. Learning can adjust padding and weak cues while preserving confirmed kills.

**Updating an existing library**　An old peak cannot reconstruct the damage gain. Open **Analyze → Only analyze damage in Apex clips with kills → Analyze clip damage**. This local pass prioritizes multi-kills and skips clips already checked. The option hides when there is no eligible backlog. Reanalyze individual recordings or use the normal batch analysis to find missing kill times.

### Montage Studio 2.0

Pick clips in [Montage Studio](#montage-studio), start **Live preview** and scrub to check transitions, overlays and text. Open **FX** to try a camera move, type captions or place sound effects. Choose **Add** or **Apply edit** before switching panels. Choose **New** to add another item.

- **Keyframes K1**　To highlight a knockdown, add the original view at 2 seconds. At 3 seconds, choose **Use playhead**, zoom to 160% and adjust the center. At 4 seconds, reset the view and add another keyframe. The main picture interpolates linearly between keys and holds the nearest view at either end. Use up to 32 keys and 100%–300% zoom. Overlays, captions and the watermark keep their size.
- **Captions T1**　Set the start and end times and type up to three lines, 120 characters total. Pick a top, center or bottom position and an outlined, mint or boxed style. Use up to 48 captions lasting at least 0.1 seconds each. Captions in the same position cannot overlap. Text is burned into the video. Chinese text requires an installed Chinese font.
- **Sounds A3**　Place an impact, click, whoosh or chime at the playhead. Listen to each cue and set its level from 0% to 150%. Solo playback caps at 100%. Add up to 48 cues. You can still select a soundtrack from your own local files.

Times follow the finished montage, including the intro and transition overlaps, on a 60 fps grid. Lanes appear when populated. Drag an item or select it and press **Alt + ← / →** to move it half a second per press. Applied edits support undo, redo and local draft recovery. Generating a new selection resets the timeline and FX. Use **Undo** to go back.

**Check the mix**　Live preview helps with timing. Fonts, framing and audio levels can differ from the export. When the browser cannot match a recording’s audio selection, it mutes that clip’s source audio. Use **Render preview** to check the final mix, especially microphone and team chat, before sharing.

### Smart import and audio preview

1. **First launch**　An empty library checks Windows Videos, common locations and available recorder path settings. Review folders, games, counts and sizes for Medal, Outplayed and NVIDIA. Correct any recorder in the dropdown. Choose **Import selected** to index files locally or **Set up later** to skip. Existing libraries keep their folders and favorites on upgrade.
2. **Custom paths**　Open **Folders → Find folders → Deep search**. Pick a folder, an external drive or all local fixed drives. Cancel anytime to keep partial results. Choose **Add selected → Save and scan**. Searches skip network shares, directory links, system folders and configured export destinations. Search depth and item counts are bounded. Narrow the search or browse manually if something is missing. File or folder names must identify Apex or R6.
3. **Per recorder**　Select a recorder card under **Folders** to control change notifications, automatic analysis and clipping, and the destination, resolution and file size limits for individual exports. Automation also requires the global switches in **Settings & updates**. Periodic scans continue with notifications off. Mixed folders share a watcher. Keep input and output folders separate.
4. **Listen before exporting**　Open **Listen & denoise** in the single-clip editor. Seek to a conversation, then solo a track or adjust a custom mix while listening. Preview up to 8 seconds at a time. Meters show levels before adjustments. Save tracks and levels as the recorder default for future manual and automatic clips. Microphone noise reduction applies to the current clip and its draft only. Voices already mixed with game audio on one track cannot be adjusted separately.
5. **Large libraries and recovery**　The latest 48 clips appear first. Large grids and lists render visible rows and a small buffer. Use **Folders → Manage image cache** to review or clear thumbnails. Game detection pauses background searches, scans and automation. Use **Reset window position** in the tray menu to recover an off-screen window. Follow the repair prompt if a startup check detects damaged components. For troubleshooting, quit from the tray, then launch **Clip Archive (Safe Mode)** from Start to pause background work and new thumbnails.

### Tray restore fix

v1.1.2 fixes a Windows issue that could leave Clip Archive off-screen after minimizing to the system tray. Double-click the desktop shortcut or tray icon to bring back the running window. It keeps its previous size, position and maximized state. If the previous position is off-screen, Clip Archive brings the window back into view.

**Can’t reach the old window?** Let exports finish, then right-click the Clip Archive tray icon and select **Quit**. Run the [v2.4.0 installer](https://github.com/hym051230/Clip-Archive/releases/tag/v2.4.0) and choose **Upgrade**. The in-place upgrade preserves your library, favorites, audio preferences and **Minimize to tray on close** setting.

### Audio preferences

Open **Settings & updates → Audio preferences** to configure Medal, Outplayed and NVIDIA separately. If Medal records game audio, your microphone and team chat together on its first track, choose **Medal → Track 1 → Save preferences**. Listen to a short export to check what your recorder actually captured.

| Mode | Audio used for export |
| --- | --- |
| Recommended | The initial setting for all three recorders. Uses the recommended track when available, otherwise track 1. |
| Track 1 | Keeps the existing mix on the first audio track. |
| Game only | Prefers a labeled game track, then a likely game track. Mutes the clip if neither is found. In-game voice chat can still be audible. |
| Custom mix | Sets levels by track number from 0–150%. Skips missing tracks and mutes unconfigured ones. Recordings with more than 12 tracks are muted in this mode. |
| Mute | Silences the recording. Montage music has a separate volume control. |

Automatic clips, manual exports and each main timeline segment in a montage use the recording’s own preset. Picking a track in the player overrides it for that clip. Saved drafts keep their selections. Click **Use recorder default** to reapply the current preference. Changes leave your recordings and previous exports untouched.

### Smart Editing 4.0

1. **Open a clip → Analyze**. The existing sampling pass checks for brief flashes near the reticle and compares them with damage, armor breaks, knocks or kills. A flash alone never counts as a kill. Compression, visual effects and fast camera movements can affect detection.
2. **Inspect a suggestion**. Select a cut to see the fight type, timing and reasons for the boundaries. Click a timestamp to jump to that frame. Corrected events take priority. Try searching for “sustained fire” or “multi-stage fight” in the library.
3. **Apex Legends** keeps tactical pauses when reloads, weapon swaps, healing and movement form a continuous sequence. With default protection, a map obscuring combat or an unreliable gap still preserves the original. Auto Edit uses confirmed kills when only the opener is unclear.
4. **R6 Siege** adjusts the lead-in to the first encounter in a streak. Quick kills usually groups kills up to 8 seconds apart in the same round. Movement or pre-aim supported by fire cues can extend that gap to 12 seconds. Deaths and round endings separate plays.

Open **Settings & updates → Cut preferences**, or use **Cut preferences** in the player. Style and padding overrides in the player affect only the open clip. Saved profiles also apply to future suggestions, automatic exports and montage picks. Previous analyses remain available. Reanalyze a recording to collect the new cues.

| Defaults | Style | Before | After | Merge streaks | Keep original when uncertain |
| --- | --- | --- | --- | --- | --- |
| Apex Legends | Full fight | 5 s | 3 s | On | On |
| R6 Siege | Quick kills | 4 s | 1.5 s | On | Off |

- Set 0–20 seconds before and 0–15 seconds after. Movement, round boundaries and source length can affect the actual range. With the safety option enabled, an uncertain fight can get a **Keep original** suggestion. This manual suggestion remains available alongside three-tier automatic Apex selection. Trim manually if there are no reliable events.
- **Learn from trims and corrections** starts off. Enable it in **Cut preferences**, trim a continuous suggestion using the saved style and export successfully. Apex learns single fights, multi-knock or multi-kill plays, and extended fights separately. R6 learns single kills, streaks, and clutches or aces. Existing learned timing stays as the base style.
- **Track progress** for each edge and fight type. After at least three adjustments, the median of the latest 12 targets applies when at least 60% are within one second of that median. Moving the start one second earlier for three R6 streaks can change the lead-in from four to five seconds while single kills stay at four. Round boundaries, the approach and source length still constrain the final cut.
- **Compare and reset**. Choose **Compare base** to preview a suggestion without scene learning. Temporary styles, base comparisons, restored drafts, multi-range cuts and safety fallbacks do not train. Moves over five seconds, edges at the source limits and trims that change which kills or knocks are included are ignored. Repeated exports of the last 64 learned plays in this session are skipped. Only timing values are saved locally. Clear one category or disable learning and save to reset it.
- Hover over a card for a muted preview. After editing a range or Studio timeline, open **Drafts** in the sidebar to recover up to 40 clips and one montage. Changed source files require review. Drafts use site storage in the same browser or desktop profile. Clearing it removes them. Reselect local music when restoring a montage.
- View **What’s new** or **Settings & updates → Release notes** before downloading. **Export anonymous diagnostics** writes versions, encoders, task states and recent error counts to the local Exports folder. Review the report in the app. It excludes raw logs, account details and file paths. Nothing is submitted automatically.

[Smart Library](#smart-library) · [Similar clips](#similar-clips) · [Smart cleanup and recovery](#smart-cleanup-and-recovery) · [Backup and migration](#backup-and-migration)

[Montage Studio](#montage-studio) · [Multitrack editing and slow motion](#multitrack-editing-and-slow-motion) · [Transitions and music](#transitions-and-music) · [Preview and export](#preview-and-export)

[Statistics](#statistics) · [Year in review](#year-in-review) · [Themes](#themes)

[Quick start](#quick-start) · [Automation](#automate-new-recordings) · [Queues](#manage-tasks) · [Timeline](#review-the-timeline) · [HUD](#calibrate-the-hud) · [Search](#find-a-highlight) · [Tagging](#analyze-and-correct-tags) · [Single clips](#trim-one-recording) · [Privacy](#local-data-and-privacy) · [Development](#run-from-source)

## Quick start

1. On **Windows 10 or 11 x64** with .NET Framework 4.8, download `Clip-Archive-v2.4.0-windows-x64.exe` under **Assets** on the [v2.4.0 release page](https://github.com/hym051230/Clip-Archive/releases/tag/v2.4.0). The installer is unsigned. Run `Get-FileHash .\Clip-Archive-v2.4.0-windows-x64.exe` in PowerShell and compare the result with the accompanying `.sha256` file.
2. Run the installer, choose **English**, choose whether to create a desktop shortcut and click **Install**. Setup adds a Start menu entry for your Windows account. The first installation downloads about 127 MB from Python.org and PyPI and verifies the packages. Later installations can reuse verified packages. No separate Python installation or PATH change is needed.
3. Start **Clip Archive** from the Start menu. Click **EN** for English or **中文** for Chinese. Review detected folders and click **Import selected**. To add other paths later, open **Folders** and choose **Save and scan** after adding them. Once installed, the app can organize and export clips offline.

### Upgrade from an earlier version

**Already on v1.0.2, v1.0.3, v1.1.0, v1.1.1, v1.1.2, v1.2.0, v1.3.0, v1.4.0, v1.5.0, v2.0.0, v2.1.0, v2.1.1, v2.2.0, v2.2.1, v2.2.2, v2.2.3, v2.2.4 or v2.3.0?** Open **Settings & updates → Check now → Download installer**. Once verification finishes, save your edits and click **Upgrade now**. The app closes, upgrades in place and reopens automatically.

**Manual upgrade**

1. **From v1.0.0 or v1.0.1 to v2.4.0**　Choose **Settings & updates → Check now → Download installer**. After verification, choose **Show in folder**. These clients predate **Upgrade now**, so run the installer manually once. On v0.9.0, download from **Releases ↗**.
2. Wait for exports to finish, then finish or pause both queues under **Task manager**. For a separate copy of your edits, see [Backup and migration](#backup-and-migration). Quit the old version, including its tray icon. In browser mode, wait for the local service to stop.
3. Run the new installer and choose **Upgrade**. **No uninstall or manual removal is needed.** Setup updates the existing Start menu entry and remembers your desktop shortcut choice. The app reuses folders, favorites, edits, HUD profiles, queues and exports. Check a few familiar clips before resuming paused tasks. Use **Find folders** to add newly supported locations to an existing list. Use the Start menu entry from now on.
4. To uninstall, quit the app and remove Clip Archive under Windows **Installed apps** or **Apps & features**. This removes the current program, its installation cache and shortcuts. User data, exports and earlier versions' folders remain. Keep the shared `%LOCALAPPDATA%\ClipArchive` folder if you want to preserve your library.

### Feedback and contributions

Click the developer credit in the sidebar to open the [Clip Archive repository](https://github.com/hym051230/Clip-Archive). You can also open **Settings & updates → Feedback & contributions**.

- Browse [existing issues](https://github.com/hym051230/Clip-Archive/issues) first. To [report a bug](https://github.com/hym051230/Clip-Archive/issues/new?template=bug.yml), include the app version, steps to reproduce and error message.
- To [request a feature](https://github.com/hym051230/Clip-Archive/issues/new?template=feature.yml), describe your use case and the result you want.
- If you have code changes ready, use [Pull requests](https://github.com/hym051230/Clip-Archive/pulls) to propose them for review.

Links open in your browser. Clip Archive does not fill in or submit local information. Sign in to GitHub to submit public feedback. Leave out private videos, account information and full file paths.

### NVIDIA Instant Replay

- Choose **Folders → Add NVIDIA folder** for a dedicated recording directory. For mixed folders, use **Browse…** and leave the source on **Auto-detect**. Each row can also be assigned to NVIDIA, Medal or Outplayed. A separately added subfolder uses its own selection.
- **Find folders** checks Windows Videos for NVIDIA, ShadowPlay and supported game directories. Add custom locations manually. Common names such as `Apex Legends 2025.04.09 - 20.32.05.01.DVR.mp4` supply a recording date and time. Keep a game name in the path or filename when renaming clips.
- Choose **NVIDIA** in the sidebar, filters or Insights. Try searching `ShadowPlay R6` or `Instant Replay Apex`. Use HUD calibration, analysis, event corrections and smart cuts when recorder markers are missing. A timestamp alone cannot identify a kill or character.
- For two tracks, the app reads labels and estimates game and microphone roles from channel differences. Single-clip exports support individual levels for 1–12 tracks (0–150%). The recorder’s audio preference applies by default. Keep the source frame rate for high-fps clips if desired. A tight size limit may reduce picture quality. Playback uses the default audio track. Check the export for voice chat before sharing.
- When the single-clip player reports a decode error, the app tries a temporary local H.264 preview for formats such as HEVC and AV1. It keeps one preview and clears it on exit. Limits are two hours of source video, 384 MiB, 960×540 and 30 fps. Exports still read the original. Automatic HUD matching handles 10-bit and 12-bit footage. Calibrate manually for unusual stretching or obstructions.

### Resource use

Unchanged scans skip library reloads. The app encodes the list in batches, caches one compressed response up to 4 MiB and reuses search terms on demand. Minimizing to the tray requests a lower memory target on supported WebView2 versions.

In a local test with 3,000 synthetic entries, peak Python allocations measured by `tracemalloc` during list generation fell from 14.2 MiB in v0.9.0 to 0.76 MiB in v1.0.0. The response shrank from about 1.95 MB to 100 KB. These measurements cover list generation only and exclude video decoding, WebView2 and total process memory.

### Desktop and browser modes

- **Minimize** sends the window to the Windows notification area. Double-click the tray icon or choose **Open** to restore it. Leave it minimized to watch for recordings while you play.
- Under **Settings & updates**, just below **Appearance**, enable **Minimize to tray on close** to keep background jobs running when you click **×** or press **Alt+F4**. This desktop setting is off by default, takes effect immediately and persists across restarts.
- Right-click the tray icon and choose **Quit** to stop background work. A manual clip or montage export can finish after you quit. The next launch resumes unfinished batch and automatic jobs unless you paused their queue. **Upgrade now** still closes and restarts the app.
- The desktop view uses the Microsoft Edge WebView2 Runtime installed on the machine. The launcher includes the SDK bindings and loader. If the runtime is unavailable, choose Retry or Open in browser on the recovery screen. To choose browser mode directly, run `& "$env:LOCALAPPDATA\ClipArchive\Clip Archive.exe" --browser` in PowerShell.
- In browser mode, keep the [local library](http://127.0.0.1:17877/) open while working. Closing the tab leaves active jobs running. The service normally exits after about ten idle minutes without requests or jobs. With automatic tasks enabled, it keeps watching for recordings. Turn both switches off before closing the tab to let the service exit.

## Smart Library

Open **Smart Library** in the sidebar. To compare only your favorite Apex clips, first filter your library by game and favorites, then choose **Current results** as the scan scope. Opening the panel leaves all recordings in place.

### Similar clips

1. Select all clips or the current results and click **Start scan**. The local scanner compares up to 32 samples per recording from the same game, checking how the picture changes and how the timestamps line up. Pause, resume or cancel at any time. Closing the panel leaves the scan running. Game detection pauses it.
2. Jump to matching frames and play both clips together. A Medal clip might start several seconds into a longer Outplayed recording of the same R6 engagement. Check the lead-in, ending and each audio track before choosing which copy to keep.
3. Keep both recordings or manually move one to holding. A score ranks visual similarity. It cannot establish that the entire recording is identical. Static scenes, similar HUDs, short overlaps, speed changes and heavy edits can cause missed or false matches. The panel shows up to 300 top pairs.

The local `similarity.sqlite3` cache stores reusable frame fingerprints. A size or modification time change triggers a new read. After cancellation or a restart, start a new scan to reuse completed fingerprints. Byte-identical files appear separately in **Smart cleanup**.

### Smart cleanup and recovery

- **Exact copies** groups files by size and full SHA-256 hash. Each group keeps a favorite, an edited recording or the most recent file in that order. **Select suggested** skips favorites and manually edited copies. In groups without favorites, click **Keep this copy** to choose another file and review the group again.
- **Move to holding** handles up to 100 clips per action. Confirmation moves each file into a `.clip-archive-hold` subfolder beside the original. Your recording software may lose track of the old path. Favorites are protected. **Holding does not free disk space.**
- **Restore** one or more files from **Smart cleanup → Holding area**. The folder button locates a held file. Keep the original drive connected and its library folder configured. A held clip reserves its indexed path. If another file occupies the original location, restoration skips it. Save the new file elsewhere before restoring and rescanning.
- **Clear cache** removes generated thumbnails and posters. Review the estimated savings first. Images regenerate on demand. Originals, exports, library data and backups stay intact.

### Backup and migration

1. Connect the source drives and restore any held clips you want to include. Finish or pause background jobs and let scans and exports finish. Open **Smart Library → Backup & migration → Create local backup**.
2. Choose **Open backup folder** and copy the `.cliparchive` file from `%LOCALAPPDATA%\ClipArchive\backups` to a safe location. It carries favorites, edits, corrected events, analyses, HUD profiles and assignments. The backup is compressed and checksummed. It contains personal metadata in unencrypted form. Keep it private.
3. **Copy the original videos separately.** Add their folders to the destination library and scan. Choose **Choose backup file** to preview matches. The app uses game, size, duration and a digest of sampled file bytes. Path and filename digests help distinguish copies. Moved or renamed files can still match. Unavailable, ambiguous or re-encoded footage may be skipped.
4. Review matches, moved files, conflicts and skipped items. The default **Fill missing data** keeps existing local values. Replacing matched data overwrites the corresponding edits, corrected events, analyses and HUD bindings. **Empty backup fields can clear local values.** Conflicting HUD profiles and defaults are replaced in this mode. Extra global profiles remain.
5. Before applying changes, the app saves `Before-restore-*.cliparchive`. To revert data on matched entries, preview that file and choose replacement after review. A preview expires in 15 minutes or when the library changes.

Backups are limited to 64 MiB compressed and 128 MiB uncompressed. They exclude recordings, music, exports, holding records, montage drafts, caches, pending jobs and device settings. Check the new library and footage before retiring the original drive.

## Statistics

Open **Insights → Statistics** to explore the clips in your local library. You can start immediately with the labels you already have. The charts use the loaded index, so opening Insights does not trigger a video analysis pass.

1. **Choose a scope.** Select both games or just Apex or R6. Choose all time, the last 7, 30 or 90 days, a calendar year or **Custom dates → Apply**. Filter by recorder or select **Favorites only**. These controls work independently of library search.
2. **Read the trend.** Switch **Recording trend** between **Clips** and **Kills**. Hover over a bar or focus it with the keyboard for its date range and count. The chart groups longer intervals into larger time periods. **By game** shows the share of recordings for each game.
3. **Find the footage.** Click a total, a bar, a game or a **Most recorded** row to open the matching clips. Use **View clips** for the whole selection. Search or filter within those results, then choose **Back to insights** to return to the chart. The × button clears the selection.
4. **Replay a record.** Under **Highlights**, play the clip with the most kills, the best highlight score or the highest in-clip Apex damage gain. Click a combat tag such as **Headshot** to browse clips with that tag.
5. **Make a reel.** **Featured** lists up to five clips from the selected scope, ranked by confirmed in-clip kills, with Apex damage gains breaking ties. Clips without confirmed kill times stay out. Choose **Make a montage** to send those clips to [Montage Studio](#montage-studio). Check the sequence and time limit before exporting.

### How the counts work

| Metric | How to read it |
| --- | --- |
| Dates and comparisons | Dates use local recording time, falling back to the file modification time. Both endpoints count. Rolling ranges include today. Where earlier footage exists, **vs prior** compares with the preceding interval of equal length or the previous calendar year. |
| Clips and time | Each clip contributes its recorded duration and file size. After filtering, the app counts each known byte-identical set once. It prefers a favorite, then a more completely labeled copy, then a more recent one. All files stay intact. Re-encoded or overlapping recordings can still count separately. |
| Recorded kills | The total sums clips with a numeric kill count, including known zeroes. A dash means no counts are available. The card shows how many clips contributed. Two clips of the same fight can include the same kill, so use these figures as a summary of your footage. |
| Rankings | **Most recorded** shows up to six entries by clip count. Switch between characters, maps, weapons, combat tags, Apex ranks and recorders. Each weapon counts once per clip where it appeared, regardless of who scored a kill. Editing combat tags replaces automatic tags. A detected weapon removed from the list also leaves that clip's weapon ranking. |
| Analysis coverage | The bottom of the page shows how many clips have been analyzed and scored. Automatic detections can miss or misread a cue. [Review the evidence](#review-the-timeline) to correct it. Apex damage measures the change between stable HUD readings during the clip. |

## Year in review

Choose **Insights → Year in review** and select a recording year. The recap covers the whole library for that year, independent of Statistics filters. Revisit your busiest day, most recorded character, map or top combat tag when those labels are available. In **Recording calendar**, each colored square opens that day's clips. Brighter squares mean more recordings.

Use **Save recap image** to write the preview as a 1080 × 1440 PNG. Open **Exports folder** to find `Clip Archive-2026.png` for the 2026 recap, for example. Saving again adds a number such as ` (2)` to preserve the earlier image.

The image uses the current language and accent color. It includes clip and favorite counts, known kills and coverage, active days, footage duration, game mix and monthly totals. Clip titles, paths, footage, custom labels and individual dates stay out of the image. Saving is local. Review the PNG before sharing it yourself.

## Themes

Open **Insights → Themes** or **Settings & updates → Appearance**. Try one of six accents, including **Apex red** and **R6 blue**, or enter a six-digit hex color such as `#64F0C0`. Choose **Night**, **Carbon** or **Slate** for the background. Dark accents automatically brighten to keep text readable.

Changes preview immediately. Choose **Save theme** to remember the selection in the current desktop WebView or browser, or **Cancel** to undo the preview. **Reset defaults → Save theme** restores Mint on Carbon. The theme affects the interface and recap image accent. Video exports keep their original colors.

## Automate new recordings

Click the sliders button **Settings & updates** in the top bar. Under **New recordings**, both switches start off. You can enable either one independently. The panel shows progress, queued work, the most recent export or a pause reason.

| Switch | What happens |
| --- | --- |
| **Analyze automatically** | Checks new clips for combat events and fills missing tags. Manual edits take priority. |
| **Export automatically** | Saves the suggestion that retains the most confirmed kills, using score to break ties, at its original aspect ratio using the recorder’s size limit (25 MB by default). Clips with no suitable cut are skipped. The export uses the recorder’s audio preference with volume leveling. |
| **Export automatically** alone | Uses existing events when possible. If needed, it analyzes footage to choose a cut without saving that analysis to the library. |

Settings persist across launches. The app uses file modification times to consider only new recordings made while it is running and the relevant switch is on. Adding a folder establishes a new starting point. To process older recordings, use [batch analysis](#analyze-and-correct-tags) or open a clip manually.

Before starting an automatic job, the app waits until the file has been quiet for at least five seconds. It compares file size, modification time and recording metadata across two scans at least ten seconds apart. A change restarts the wait. This gives the recorder time to finish writing its event markers. Markers can still arrive late, so check the timeline if an export misses a kill.

## Manage tasks

Open **Task manager** from either **Analyze** or **Settings & updates**. Select **Batch analysis** for a library pass or **Automatic** for new recordings. Each queue has its own **Pause** and **Resume** buttons.

- **Track progress.** Review the current clip, task type, pending and failed counts, and approximate time left. The estimate needs a few progress samples. Waiting for files or a game to close can extend the actual time.
- **Recover after a restart.** The app saves progress at task boundaries. An unfinished task starts again from the beginning. A queue you paused stays paused across restarts. Completed automatic jobs are recorded by clip ID, file size and modification time to prevent repeat exports of the same version.
- **Resolve one problem.** Use **Cancel** to remove a pending or running task. For a failed task, check the source, rescan if it moved or changed, then use **Retry** or **Dismiss**. These controls leave original recordings intact. A quick HUD pass and a detailed combat pass can be separate tasks for the same clip.
- **Adjust resource use.** The **Load** menu applies to both queues. **Low** is the default. **Balanced** reduces pauses between frames. **Performance** removes the extra delay and allows more decoder threads. An individual clip requested from the player takes priority over background work.
- **Check disk space.** Analysis checks for at least 128 MiB free on the local data drive. Automatic exports check for 256 MiB. If a check fails, free space before resuming the batch or retrying an automatic job.

### What pauses during a match

The app checks Windows process names about once per second for Apex (`r5apex.exe`) and Siege (`RainbowSix.exe`), including known DirectX and Vulkan variants. While a game is running, periodic library scans, hardware tests and automatic update checks wait. Video analysis, including analysis you started yourself, pauses at a processing checkpoint. Automatic encoding stops and retries from the beginning after the game exits. **Manual exports continue** and can compete with the game for CPU or GPU time.

The automatic worker handles one recording at a time at low priority. Game detection applies in every load mode. Resource use varies with video format and resolution. If Windows cannot report process names, tasks pause until detection recovers. A renamed executable may go undetected.

## Choose an encoder

Go to **Settings & updates** → **Performance** → **Video encoder**. Clip Archive tests each hardware encoder with a short local H.264 encode. **Automatic** picks the first working option in this order.

1. **NVIDIA NVENC**
2. **Intel QSV**
3. **AMD AMF**
4. **CPU · x264**

Unavailable hardware options are disabled. You can select a working device or force software encoding. If hardware encoding fails, the app retries with the CPU. The setting applies to manual clips, automatic exports and montages. Decoding, filters, visual analysis and audio processing can still use the CPU. If you opened settings during a game, reopen the panel afterward to run the tests.

## Updates

- **Check automatically** is on by default. The app checks GitHub for the latest stable release at startup and daily while running. Restarts within a minute reuse a recent result. Automatic checks wait during gameplay. Turn them off or select **Check now** under **Settings & updates**.
- **Windows desktop, v1.0.2 or later**　When a newer stable version is available, choose **Download installer** on the home notice or in **Settings & updates**. After the size and SHA-256 checks pass, save any unfinished edits and click **Upgrade now**. Clip Archive rechecks the file, closes the old version, upgrades in place and reopens automatically.
- During gameplay, scans, analysis, exports, similarity checks or library maintenance, close the game and wait for tasks to finish. Pause supported analysis queues if needed. Only a click on **Upgrade now** starts the installer.
- Browser and source users can choose **Show in folder** for manual installation. Downloads are in `%LOCALAPPDATA%\ClipArchive\updates`. If registration fails, setup tries to restore and reopen the previous installation. Use Start if the app does not reopen.
- If the connection drops, the version changes or verification fails, check again or use [Releases](https://github.com/hym051230/Clip-Archive/releases). No GitHub login is required.

## Find a highlight

Along with [NVIDIA Instant Replay](#nvidia-instant-replay) locations, Clip Archive checks the Windows Videos folder and common `Medal/Clips`, `Overwolf/Outplayed` and `Outplayed` locations on local drives. It scans at startup and about every two minutes while the library is in use. It looks for MP4, M4V and MOV files whose paths or names identify either game. Removing a folder hides those recordings from the library and leaves the originals in place.

When available, the app reads recording metadata from Outplayed backups and the local Medal clip database. Imported favorites, tags and event times depend on what the recorder saved. Whole-match kills are never distributed across individual clips.

| What you want | Where to go |
| --- | --- |
| Search across games | Choose **All highlights** and press `/`. Enter multiple terms to require all of them. |
| Narrow the results | Choose **Filters** or click tags. Search works within the active sidebar section and filters. |
| Save a favorite | Click the heart. **Favorites** shows your saved clips. |
| Fix a label | Edit the title, map, legend or operator, kills, Apex rank or combat tags in the player. Click **Save changes**. |
| Find the source file | Select **Original** to locate it in File Explorer. |
| Compare copies | **Duplicates** compares file sizes and complete SHA-256 hashes. It leaves every copy intact. A re-encode will generally have a different hash. |
| Review the week | **Weekly picks** shows up to three clips with confirmed kill times per Monday–Sunday week, ranked by kills and Apex damage gained, by local recording date. Current filters apply. Exact duplicates within a week count once. |

Try `R6 Azami 1v3`, `Apex R99` or `R6 headshot 4K`. Here `4K` means four kills. `R99` and `R-99` match the same weapon. A weapon tag means the HUD showed that weapon during the clip. A `1v3` tag describes a situation the player faced. Review the footage to see who secured the kill or won the round.

## Montage Studio

Open **Montage Studio** from the sidebar, or filter **Favorites** by game or weapon and open the studio beside the results. The studio has five tabs for **Sources**, **Edit**, **Visuals**, **Audio** and **FX**. Open **Drafts** to resume the latest valid timeline edit.

Start with today's best, this week's kills, a legend or operator, a custom date range, the current results or a manual selection. You can limit the selection to favorites. Weeks start on Monday in local time. The weekly preset requires timed kill events.

Choose **30 seconds, 60 seconds, 3 minutes** or a **custom limit of 1–15 whole minutes**. Automatic selection, including filtered results, requires confirmed kills. By default, R6 keeps the selected round’s confirmed kills together. Shortened windows favor closely spaced kills. Manual picks follow list order and can use a centered interval without event times. If the footage runs short, the reel ends after the last selection. Changing the scope or target regenerates the timeline. Manual edits can exceed the target up to **15 minutes including the title**.

### Multitrack editing and slow motion

For example, to slow down a Siege headshot, select the shot on V1, use **Split at playhead** before and after the hit, then set just the middle second to **0.5×**. That second plays for two seconds. The surrounding action stays at its original speed. Each split defaults to a cut and needs at least 0.1 seconds of source footage on either side. Zoom in and use the waveform to check the timing of the shot. Use **Undo** and **Redo** to revisit edits.

| Track | How to edit it |
| --- | --- |
| **V1 · Video** | Click **＋ Video** to append a clip. Select a segment to trim its source in and out times, split, duplicate or remove it. Drag to reorder up to 180 segments. Choose 0.25×, 0.5×, 0.75×, 1×, 1.5× or 2×. Slow motion may repeat frames with low frame rate footage. |
| **V2 · Overlay** | Click **＋ Overlay** to add a second angle or another range of the same recording from the local library. Select the source range, corner and width (20%–50% of the canvas). Drag the overlay to position it in time. Up to six muted overlays can play at separate times. They must stay inside the reel and cannot overlap each other. |
| **A1 · Game** | The waveform follows the V1 trims, sequence and speed. Adjust each segment's volume or set it to zero. Use the overall game volume to balance the mix. |
| **A2 · Music** | Choose one local audio file. The waveform shows its peaks and detected beats. **Timeline start** controls when the music enters the reel. **Music in** sets the starting point within the file. |

Placement times on V2 and A2 count from the start of the reel, including the optional two-second title. Recheck them after changing the sequence, speed, transitions or title.

### Transitions and music

Choose a global transition template, framing, optional title and watermark. You can override the incoming transition on any individual segment. Cuts and fades leave the reel length unchanged. Crossfade, wipe left, slide right, circle open, dip to black and dip to white overlap adjacent segments by 150–1,000 ms, with a default of 350 ms. Each overlap is capped at half the shorter segment and reduces the total running time.

Select a local WAV, MP3, OGG, Opus, M4A, AAC or FLAC file you have permission to use and share. Music starts at the chosen source position, then loops from the beginning of the file. Beat analysis and the overview cover the first 15 minutes. The detailed waveform covers the first 180 seconds. Enable **Sync cuts to beats** and choose **Sources → Regenerate** to align cuts or transition midpoints with nearby beats. The editor skips adjustments if the rhythm is unclear or a change would alter a segment's kill count. Export preserves the times you edited.

### Preview and export

1. Choose **Play sources** to check the cuts quickly. This uses each recording's default audio track.
2. Choose **Render preview** to check speed, overlays, transitions, zoom, captions and the audio mix together. The studio creates a low-resolution MP4 in a local temporary directory outside the exports folder. Render again after making changes.
3. **Export montage** renders from the original files at 720p or 1080p, using 60 fps H.264 video and AAC audio. Keep the recordings and soundtrack in place until it finishes. Montages have no Discord size cap. Check the file size and listen for voices in the game audio before sharing.

You can use a 16:9, 9:16 or 4:3 canvas, or match the first segment. A blurred background or black bars preserve the whole image. Stretch and HUD protection are also available, with custom backgrounds in Studio. A center crop fills the canvas and can cut off HUD elements.

## Analyze and correct tags

1. Start with a few examples of each map and character. If the recorder supplied no labels, manually label several different recordings per map and character. The recognizer compares portraits, room names and minimap features against examples from your library.
2. Open **Analyze** in the top bar. Leave **Include combat tags and older analyses** checked to prioritize favorites. If you added reference clips, choose **Retry missing maps, characters and Apex ranks**. Start the batch with **Fill missing tags**.
3. Review **Auto-tagged**. Use **Accept** or **Undo** in the player. Strong matches can fill empty fields. Lower-confidence matches remain suggestions. Manual edits, including deliberately cleared fields, take priority. Separate combat tags with spaces or commas. Select **Restore auto** to return to generated tags.

The quick pass samples keyframes. Detailed analysis checks about four frames per second. One recording may enter both passes, so the progress count measures tasks. Large libraries can take hours. Pause and resume from completed tasks or prioritize a specific clip in the player.

## Review the timeline

1. **Find the moment.** Hover over the timeline to preview a source frame. Click to seek or use **Previous event**, **Next event** and the event list. Change playback speed from 0.25× to 2×. With focus in the player outside text fields and video controls, press `,` or `.` to step backward or forward. The step uses the reported frame rate and can be approximate on variable-frame-rate recordings.
2. **Read the audio.** The waveform shows the selected track. Purple ticks show **Clip beats** or **Music beats** from your selected montage music, aligned to zero. Choose **Hide beats** to clear the guide. This display leaves single-clip audio unchanged. Recordings longer than 15 minutes use a lower-resolution waveform and skip clip beat detection. A muted or unavailable track can leave the display empty.
3. **Check the evidence.** Choose **Review & edit** → **Evidence**. Select a detection to inspect its source, reason and confidence when available. Click the timestamp to seek or enlarge the frame for a closer look. Older labels may lack timestamps. A recorder marker or manual edit has no inferred confidence.
4. **Fix events.** Use **Add event** at the playhead or open **Review & edit** → **Events**. Adjust the event type and time in seconds. For a kill you can mark **Headshot**, **Wallbang** or **Long shot**. Choose **Save correction** or **Delete event** and preview the updated cuts.
5. **Return to automatic timing.** Saving an event edit stores the whole corrected list for that version of the recording. It takes priority over recorder and visual event times, even if you remove every event. **Restore events** removes the manual timeline and brings back automatic timing. Manual combat tags are separate and have their own **Restore auto** control.

## Calibrate the HUD

Use **Calibrate HUD** in the player if the portrait, kill counter or other overlays fall outside the detected boxes.

1. Scrub to a clear frame with the relevant elements visible. Start with **Detect layout** or choose **4:3 native / stretched**, **16:9**, **16:10** or **21:9** and click **Set layout**.
2. Choose a **Detection region**. Drag its box or corners and check the magnified preview. Use the arrow keys for one-pixel moves and **Shift + arrows** to resize. **Reset box** restores that region.
3. Under **Local profiles**, click **New** and enter a name. Start with **Just this recording**. Use **Save & analyze clip** to check the result. **Save & apply** stores the profile for future analysis and leaves existing detections in place.
4. If the alignment also fits your other clips, choose the default for that game, recorder and file aspect ratio. Two 16:9 files can contain differently stretched gameplay. Give those clips separate assignments. **Use matching default** removes a clip override. **Restore automatic** returns the selected scope to layout detection.

Profiles adjust the regions sampled during analysis. They leave playback and exported framing unchanged. The file aspect ratio may differ from the HUD layout, for example when a recorder stretches a 4:3 game to 16:9. Moving a box cannot recover a cropped or obscured HUD. Editing a shared profile under **Just this recording** creates a separate copy when needed. Updating the shared default affects its other assignments on their next analysis.

## Read the results

- **Apex** uses the lower-left player portrait, the upper-right ranked badge and RP panel, and the active weapon icon and ammo indicator. When the division is unclear the app may show only the tier. Damage is the increase from the first to the last reliable counter reading in the clip. Estimated health excludes shields.
- **Apex combat** can use a shield break as the first contact. The on-screen armor-break prompt has been verified only with the Traditional Chinese HUD. A reload cue requires an empty magazine followed by a refill on the same weapon. A reposition cue looks for retreat after a push. A knockdown followed by near-simultaneous kills can suggest a **Possible squad wipe**. Check the footage for confirmation.
- **Siege** uses operator icons, room captions, score notices and the round HUD. It looks for the player's headshot bonus and English WON or LOST banners. Remaining health is approximate. The default blue-versus-red HUD works best.
- **Siege kill details** depend on recorder metadata and visible rewards. The visual wallbang cue has been verified only on the English +10 penetration reward line. Automatic long-shot tagging requires an explicit long-shot flag or a distance of at least 30 metres in `distanceMeters` or `killDistanceMeters` (accepted range 30–1,000 m). The app cannot estimate that distance from the weapon or image alone.
- **Layout and accuracy** depend on visible HUD landmarks. The analyzer checks for black borders, stretched footage and edge-anchored layouts including 4:3, 16:10 and ultrawide recordings. It can inspect landscape gameplay inside a portrait canvas. A crop that removed part of the HUD cannot be reversed. Spectating, overlays, color settings, HUD scale and game updates can all affect results.
- **Combat tags** describe visual clues. For example, **Close range** combines movement, damage and a fast finish. It does not measure distance. **Low-health clutch** marks a finish shortly after a low-health signal. A high highlight score helps choose a clip and does not measure recognition accuracy.

## Trim one recording

Confirmed recorder kills can suggest ranges immediately. Run analysis to add visual evidence, then select a suggestion or drag the timeline handles. **Set in** and **Set out** set the start and end at the playhead. You can also type times in seconds.

| Mode | What it keeps |
| --- | --- |
| Apex · **Full fight** | Defaults to five seconds before first reliable damage and three after the exchange. Armor breaks, pushes, weapon changes, movement, knocks and kill credits help connect a fight. Audio peaks near combat can support a cut. Audio alone cannot award kills. |
| Apex · **Highlights** | Retains bursts of action around knockdowns and kills and skips longer gaps. Separate green ranges form one output file. |
| Apex · **Clutch** | Ranks suggestions by highlight score and allows extra buildup for low-health plays. |
| Rainbow Six Siege | Four seconds before and 1.5 seconds after by default. Possible pre-aim and movement can refine the start. The usual same-round gap is 8 seconds, up to 12 seconds with supporting cues or 14 seconds in Full fight. |

In Siege, five credited kills in a single detected round within three minutes can produce a **Possible ace**. A 1vN situation followed by a qualifying kill and a win can extend the cut through the result banner. Both cases can keep kills together across longer gaps. Missed round boundaries and delayed rewards can change these suggestions. **Suggested favorite** leaves the decision to you. Click the heart to save the clip.

A single export can join up to 16 ranges. Manual endpoint changes return to one continuous range. Reselect the suggestion to restore its ranges. Preview before exporting, especially near menus, deaths or round transitions.

Choose the original aspect ratio or reframe to 16:9, 9:16 or 4:3. You can override the default with a single track, a mix or silence. The recommended game track can still contain voices mixed in by the recorder. Optional volume leveling targets −16 LUFS.

Choose a size cap of 10, 25, 50, 100 or 500 MB for a single clip. If the bitrate would be too low, shorten the selection or raise the cap. The app writes H.264 MP4 with AAC when sound is enabled. Filenames include available details such as game, kills within the selection, character, Apex rank and recording date. A number such as `(2)` keeps repeated exports separate.

## Local data and privacy

- The service listens on the loopback interface. Both desktop and browser modes use a local interface at `127.0.0.1`, normally on port `17877`. No online game, recorder, GitHub or Discord login is required to use the library.
- Recordings stay in their original folders unless you confirm a move to or from holding. The index, thumbnails, recognition cache, logs and rendered exports live under `%LOCALAPPDATA%\ClipArchive` by default. Finished files are in `exports`. The app never posts them to a Discord channel.
- Edits are linked to file paths. Moving a recording can detach its labels. Use Smart Library to transfer annotations. Exit the service before manually copying the full data directory. Keep personal data, footage and soundtracks out of source control.
- `queue.sqlite3` holds pending tasks, failures, pause and load settings and completed automatic job records. `hud-profiles.json` contains local HUD boxes and assignments. Corrected event times are stored with the local library.
- `preferences.json` stores encoder and update preferences. `automation.json` stores the two automatic task switches. The desktop WebView profile lives under `WebView`. The logs and database can contain personal file paths.
- Game detection compares executable names locally. Release checks send the app version in the request to GitHub. Footage, audio, paths, tags and process names stay on your machine. The app needs no music service connection.
- Montage Studio uses a local file picker for music. The app keeps previews and audio on your machine. Choose the music again after restarting the local service. Keep previews, exports and music out of public repositories.
- If a source codec will not play in the desktop window or browser, open the original in a local media player or try exporting a compatible MP4.

## Run from source

Choose **Use this template** to create a repository, clone the project or download the source ZIP. Install [64-bit Python for Windows](https://www.python.org/downloads/windows/) with pip, venv and Tk support. Python 3.14 is recommended. Double-click **Start.cmd** to create a virtual environment, install dependencies and open the library in your browser. Source runs use browser mode by default on port `17877`. To run tests and start the service yourself, use PowerShell from the repository root.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app.py --no-browser --stay-open
```

With the flags above, open [the library](http://127.0.0.1:17877/) yourself and press **Ctrl+C** in PowerShell to stop the service. Use `--port` for a different port and `--data` for an isolated data directory. The browser interface uses plain HTML, CSS and JavaScript without a separate frontend build.

Run `node --test tests/insights.test.js tests/tracks.test.js tests/update-ui.test.js tests/drafts.test.js tests/playback.test.js tests/audio-profiles.test.js tests/audition.test.js tests/virtual.test.js tests/desktop.test.js tests/command.test.js tests/auto-edit.test.js tests/autoedit-studio.test.js tests/removal.test.js tests/live.test.js tests/layers.test.js tests/timeline.test.js tests/cut-corrections.test.js tests/edit-review.test.js` to check statistics, timeline, updates, drafts, playback and audio preferences. The Windows app does not require Node.js.

| Files | Responsibility |
| --- | --- |
| `management.py`, `similarity.py`, `cleanup.py`, `backup.py` | Scan jobs, visual fingerprints, reversible moves and portable backups |
| `web/manage.js`, `web/manage.css` | Comparison, cleanup review and import previews |
| `app.py`, `archive.py`, `metadata.py` | Local HTTP service, SQLite index, scanning and recorder metadata |
| `frames.py`, `hudlayout.py`, `recognition.py` | Decoding, HUD alignment and local reference matching |
| `apex*.py`, `r6vision.py`, `r6feed.py`, `siegeintel.py`, `weaponvision.py`, `fightvision.py` | Game-specific visual signals and event detection |
| `autoclip.py`, `cuts.py`, `highlights.py`, `battle_score.py`, `correction_learning.py` | Analysis queue, suggested cuts, scoring and search tags |
| `discovery.py`, `recorders.py` | Folder discovery, recorder settings and Windows change notifications |
| `audition.py`, `web/audition.js` | Local preview, denoising and level meters |
| `web/virtual.js` | Windowed grid and list rendering |
| `audio_profiles.py` | Stores recorder preferences and selects tracks or a mix for each clip |
| `media.py`, `montage.py`, `montage_render.py`, `music.py` | FFmpeg exports, montage planning, speed changes, multitrack rendering, local waveforms and beat detection |
| `web/montage.js`, `web/tracks.js`, `web/tracks.css` | Montage Studio, timeline controls and waveform drawing |
| `web/live.js`, `web/layers.js`, `studio.py`, `soundfx.py` | Live preview, FX lanes, rendering and sound generation |
| `calibration.py`, `timeline.py` | HUD profiles, source frames, waveforms, evidence and timeline edits |
| `automation.py`, `queue_store.py` | Game detection, background work, queue checkpoints and export history |
| `preferences.py`, `updater.py`, `acceleration.py` | Release checks and encoder tests |
| `web/insights.js`, `web/dashboard.js` | Statistics, recording calendar, rankings and links to the matching clips |
| `web/themes.js`, `web/themes.css` | Local appearance preferences and live theme preview |
| `web/poster.js`, `reports.py` | Annual recap image, PNG validation and local export |
| `web/` | Library, player, montage editor, language switch and settings |
| `tools/Launcher.cs`, `tools/Installation.cs`, `tools/Desktop.cs`, `tools/DesktopUpgrade.cs`, `tools/TrayWindow.cs` | Runtime setup, WebView2 window and tray controls |

### Build the Windows installer

On Windows x64 with .NET Framework 4.8, run `py -3 tools/build_windows.py`. The executable and SHA-256 file appear in `dist`. The build uses an explicit list of source files, interface assets, documentation and license files plus the [runtime manifest](tools/windows.lock). Use `--prepare` for an isolated temporary check or `--prepare <new-directory>` to keep a test runtime. Neither registers the app nor scans your recordings.

For a release, use a stable tag such as `v2.4.0`. Attach the matching `Clip-Archive-v2.4.0-windows-x64.exe` and its `.sha256`, verify the [GitHub asset](https://docs.github.com/en/rest/releases/assets) `digest` and publish as Latest. Drafts and prereleases are excluded. Fork maintainers should change the project URLs in `updater.py`, the web interface, the desktop client and tests.

For code signing, put the Windows SDK [SignTool](https://learn.microsoft.com/en-us/windows/win32/seccrypto/signtool) on PATH and set `CLIP_ARCHIVE_SIGN_CERT` to the certificate thumbprint from the current user’s personal store. Optionally set `CLIP_ARCHIVE_TIMESTAMP_URL` to an HTTPS timestamp server. Configured builds sign and verify before computing the checksum. Builds without a configured certificate are unsigned.

The build downloads Microsoft.Web.WebView2 `1.0.3405.78` from NuGet and verifies its pinned SHA-256. For an offline build, set `CLIP_ARCHIVE_WEBVIEW_SDK` to the local path of that exact `.nupkg` before running the build. The same checksum applies. The launcher embeds the two .NET bindings, x64 loader and license for offline extraction. The WebView2 Runtime is a separate system component. The first launch still needs the Python packages listed in the manifest.

## Author and license

**往事却寻** developed Clip Archive and releases it under the [MIT License](LICENSE). Python, NumPy, OpenCV, PyAV, imageio-ffmpeg, WebView2 and other bundled or downloaded components retain their own licenses. This independent player tool has no affiliation with the game publishers or recording software vendors.
