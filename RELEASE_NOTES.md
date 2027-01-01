# 0.39.1 — Tables desktop controls

- Expose dropdown commands in the desktop Tables toolbar and command palette.

# 0.39.0 — Pages, Dazzle and Tables

- Pages follows the caret across page breaks inside a long paragraph. Go to page moves the caret onto the target page when it can place it in text there.
- Dazzle inserts a duplicate immediately after the active slide and selects it. The copy preserves supported shapes, editable charts, images, formatting, speaker notes and timing.
- Tables creates and removes Excel-compatible dropdown lists on a cell or rectangular range. Use Choose value to select an allowed entry. Save as XLSX to retain the rules.

# 0.38.6 — Windows decoder flush

- Windows software decoding keeps reference frames out of VLC's display picture pool to prevent stalls when changing or stopping movies after seeking.

# 0.38.5 — Play shutdown freeze on Windows

- Keep the Play window responsive while VLC stops an active video. The native video surface stays alive until VLC finishes releasing it, including during track changes, closing the player, and subtitle renderer reloads.
- Verified playback, forward and backward seeking, pause, stop, restart, and close on local H.264 and HEVC movie files.

# 0.38.3 — Pages review, Explorer and Play reliability

- Edit in a live paginated view and jump to a page from the command palette.
- Add anchored Word comments, jump to their anchors, and remove comments. Review tracked formatting and whole-paragraph insertions and deletions in DOCX.
- Open PDFs in Pages from Explorer. Supported Office formats also have direct **Open in Drunk Peanuts** workspace commands in the classic context menu.
- Play uses software decoding by default on Windows and combines rapid seek requests. GPU decoding remains available in Playback options.
- Microsoft Word opened and resaved a sample with an anchored comment and formatting and paragraph revisions. Accept and reject produced the expected document. Source Play checks confirmed repeated 10-second seeks in synthetic H.264 MP4 and HEVC MKV clips.

# 0.37.0 — Pages Word interoperability

- Apply existing Word paragraph styles or create a named style based on one already in the file.
- Insert continuous and next-page section breaks. Set each section's paper size, orientation, margins and columns.
- Track inline text edits under a revision author and review saved insertions and deletions. Pages writes native DOCX revisions that Word can accept or reject.
- Verified in installed Microsoft Word 16 with a synthetic DOCX that Word opened and resaved, including a custom style, two mixed-layout sections and tracked text edits.
- [Pages scope and usage](https://github.com/Thatweirdguy1/Drunk-Peanuts/blob/main/docs/PAGES_037.md)

# 0.36.0 — Writer print and production planning

- Preview the actual Writer PDF before exporting. Supported FDX page geometry, paragraph formatting, line spacing and page numbering carry through, including when the draft is saved as a Writer project.
- Keep dialogue cues with their speeches, continue long speeches across pages, and use explicit Fountain page breaks.
- Fill unscheduled scenes from cast availability and a daily scene limit, retain existing dates, see conflicts and export the schedule. Enter additional non-speaking cast directly in the scene table.
- Right-click a file in Windows Explorer and choose **Convert with Drunk Peanuts** to queue it for conversion. Use **Show more options** on Windows 11.
- See the [suite feature inventory and proposals](https://github.com/Thatweirdguy1/Drunk-Peanuts/blob/main/docs/SUITE_FEATURES.md). Exact pagination against the Final Draft application remains unverified.

# 0.35.1 — Visual playback controls

- Subtitle appearance with a live sample, font list, color pickers, and labeled size, background opacity and positioning sliders.
- Apply directly to the active medium while restoring playback time, external subtitles and paused state. Text rendering preferences are applied to the VLC instance.
- Graphical equalizer and real-time preview of video adjustments with cancel restoring previous settings.
- VLC tests confirmed colored rendered subtitles and preserved playback at 5 seconds while changing appearance; external subtitle track 2 remained attached.

# 0.35.0 — Writer production and writing workflows

- Graphical character relationship maps with shared-scene connections and editable relationship labels.
- Editable scene schedules with day, date, location, cast, call/wrap, notes, suggested location grouping and CSV export.
- Native JSON project save/open, page numbering and title-page controls, improved screenplay/theatre/general formatting, current page reporting, and forward-writing recovery.
- Live Wispr Flow dictation verified on Windows using an isolated draft and the transcript “The train arrives at sunrise.”

The editor uses its own Fountain-based representation and deterministic PDF layout. Some production operations, including scheduling around cast availability and detailed continuity management, remain manual.

# 0.34.1 — Play startup and custom keyboard shortcuts

Apply saved speed and aspect preferences immediately when opening a file and avoid resetting newly selected playback controls during delayed track initialization. Route customized keys from the embedded workspace to the native player. Includes the 0.34.0 feature expansion below.

# 0.34.0 — Play and Writer expansion

Play adds local per-file resume and preferences, timeline previews, custom equalizer settings, shortcuts, chapters, subtitle styling, frame/GIF capture, video adjustments, favourites, A–B repeat and sleep timer. Writer adds planning tools, character profiles and shared-scene relationships, revision snapshots and comparison, dialogue/production exports, scene cards, writing modes, project JSON and focus timers. Suite preferences include themes, keyboard command customization, restoration, history management and release checks with checksum-verified Windows installer downloads.

Live VLC verification covered resume, rate restoration and thumbnail extraction. Writer's native paste path supports external dictation workflows, with a regression for preserving protected text during paste. Live Wispr Flow microphone dictation and full Vom Draft parity still require verification. Theatre layout, storyboarding and shooting schedules are basic local workflows rather than complete professional production systems.

# 0.33.6 — Compact Play controls

Compact icon menus for speed, audio and subtitles; cursor hides on mouse inactivity and returns with pointer movement. Includes top-right playback shortcut notifications.

# 0.33.5 — Playback notifications

Volume, speed and aspect-ratio keyboard shortcuts display a compact top-right notification for about two seconds without revealing the transport bar.

# 0.33.4 — External subtitle loading

Replaced VLC's deprecated subtitle-file method with the supported media-player slave API, using encoded local-file URIs. Correctly handles VLC's zero-on-success return code and updates the subtitle menu on track-added events, avoiding timing-dependent missing entries. Verified SRT, VTT, Unicode/reserved filename characters, loading while paused, and V-key subtitle/Off cycling with real playback. Unavailable files and rejected loads retain an actionable error.

# 0.33.3 — Playback shortcuts, five-second controls and manual hide

Play now supports F/F11 for fullscreen, C/A to cycle aspect ratios, V to cycle subtitles including Off, B to cycle audio tracks, H/G for ±0.5× speed (0.25–4×), ↑/↓ for ±5% volume (0–200%), and ←/→ for ±10 seconds. Space, M, Escape and Ctrl+Shift+P remain available. Shortcuts work over the video and React controls; focused inputs and dropdowns keep their standard keyboard behavior. Playback options includes the shortcut reference.

Play now hides the bottom bar after five idle seconds, including paused playback, fullscreen and PiP. Focused controls and an open options panel no longer pin it. A visible Hide bar button hides controls immediately; mouse movement in the active player or keyboard input reveals them. Video geometry remains unchanged.

# 0.33.1 — Play controls and fullscreen fix

Play's React bottom bar now auto-hides after 15 seconds without activity during playback and in fullscreen. Mouse movement or keyboard input reveals it. Keyboard navigation and an open playback-options panel keep controls available. The bar overlays a fixed-size native video surface, avoiding aspect-ratio changes when controls appear or disappear. PiP retains its compact controls.

Speed, audio tracks and subtitles are directly accessible on the bottom bar, including loading a local subtitle file. Customize bar saves which selectors are shown. Existing playback options remain available.

# 0.33.0 — Dazzle authoring and presenter update

Imported timing edits/reordering, shaped masks and indefinite repeats; native freeform/boolean shapes and snapping; merged-table structure edits; eleven chart types and chart options; local comments, alt text and basic accessibility/reading-order checks; notes/handout printing; POTX/PPSX and optional LibreOffice ODP/PPT imports; synchronized presenter/audience windows, custom sequences, timed/kiosk looping, blackout, zoom and temporary ink.

PowerPoint and LibreOffice interoperability checks use synthetic files. Full PowerPoint parity remains incomplete; see docs/DAZZLE_033.md for exact limits. Physical dual-monitor operation has not been verified on this single-monitor laptop.

# 0.32.0 — Dazzle animation and authoring update

Animation pane, 25 effect types, native PPTX timing export, simultaneous playback, easing, triggers and motion paths; Fade/Push/Wipe/object Morph transitions; inline text, paragraph/frame controls, preset geometry, table grid editing and master/theme properties. DeckCraft and Apache POI notices are bundled.

This is an incremental independent-editor release, not full PowerPoint parity. See docs/DAZZLE_032.md for exact support and remaining work.

## Drunk Peanuts 0.31.2

Dazzle expands as an independent local presentation editor. Office is not required. File, Home, Text, Insert, Design, Arrange and Present tabs connect to the native PPTX model.

- Multi-selection, cut/copy/paste, independent duplication, grouping/ungrouping, align/distribute, keyboard nudge, picture crop and flips.
- Rich text, paragraph alignment, lists, connectors, safe hyperlinks, slide layouts and hidden slides.
- Notes/rehearsal presenter view with current/next previews and elapsed clock; PNG slide batches alongside PPTX/Dazzle/PDF.
- General rendering of cached SmartArt/icons, themes, master/layout artwork, gradients, groups, crops/flips and improved text inheritance/overflow.
- Independent chart/diagram copies; read-only previews; imported originals initially require Save as.

This is not full PowerPoint parity. Morph, arbitrary imported animation timelines, SmartArt layout generation, OLE/ActiveX, macros, 3D, recording, full master editing and some advanced styles/effects remain unsupported. See docs/DAZZLE_031.md. Private compatibility-check documents/images are not distributed.

### Validation

98 Python regression tests, frontend Node checks and real React/native suite checks. Release builds verify Windows x64 and macOS Intel/Apple Silicon, including native grouping and text formatting commands.

### Downloads

- DrunkPeanuts-0.31.2-Setup.exe — Windows installer.
- DrunkPeanuts-Windows-x64.zip — portable folder.
- DrunkPeanuts-macOS-Apple-Silicon.zip and DrunkPeanuts-macOS-Intel.zip.
- SHA256SUMS.txt — checksums.

Windows binaries remain unsigned and macOS builds unnotarized.
