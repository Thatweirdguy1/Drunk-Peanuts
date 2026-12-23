# Play and Writer 0.34

## Play

Open **Playback options** from the transport bar. Per-file playback position, selected tracks, speed, aspect ratio and sync offsets are saved locally. Reopening media restores saved preferences. The timeline asks FFmpeg for a local frame preview while you scrub. Chapter controls, EQ, video adjustments, frame capture, GIF capture, favourites, history, A–B repeat and sleep timer are in the same inspector.

- Subtitle appearance settings are applied when the medium is reopened. Embedded subtitle formats and VLC modules can interpret appearance settings differently.
- EQ has built-in profiles and one saved custom set. Rotation is applied on the next playback.
- Custom playback shortcuts use single unmodified keys. The default transport retains Ctrl+O, Ctrl+Shift+P and Escape.
- Finished media resets its saved position. History and preferences are stored locally in the app settings.

## Writer

Use **Commands** in the workspace header to access Scene cards, Characters, Beat map, Revisions, Writing mode, Project JSON, Production breakdown, Storyboard and Customize shortcuts. The direct editor toolbar exposes these commands when using the native window.

- Type `@` and start a character name, or start an INT./EXT. heading, to see matching names or locations. Ctrl+Space opens the suggestion picker. Ctrl+1–8 applies an element to selected lines.
- Scene cards reorder the text ranges associated with scene headings. Character profiles and shot notes are stored as Fountain notes. Shared-scene counts supply a basic relationship view. Beat map uses Fountain sections and synopses.
- The draft is autosaved locally and periodic revision snapshots retain up to 20 versions per draft identity. Revisions compares selected snapshots with the current text. Project JSON contains the writing mode and Fountain source. Storyboard image references are local file paths.
- The screenwriting PDF layout supplies page counts and highlights source lines that begin on subsequent pages. Long paragraphs may cross page boundaries within a single source line. Screen time is an estimate based on script pages.
- General and Theatre writing modes provide alternative previews and PDF layouts. Forward-writing sessions accept a custom duration and optional ten-second word-locking intensity. Existing Fountain, FDX, PDF, HTML, Markdown and TXT exports remain available.
- Production breakdown exports scene information or a character's dialogue. The schedule CSV is a starter for assigning shooting days. Image references and camera directions can be added to scene shot notes.

## Dictation and suite preferences

Click into Writer's editable draft surface before starting Wispr Flow. Flow inserts a transcript into the focused native text field. Other native editable fields can accept standard paste. Writer protects locked writing prefixes during multiline insertion. The local paste regression uses synthetic text; live Windows microphone dictation was subsequently confirmed in the 0.35.0 development build.

Home **Preferences** provides theme selection, recent workspace restoration, history clearing and update checks. Windows installed builds can download an official release installer and verify its SHA-256 checksum before launching it. macOS and portable source builds open the official release downloads.

## Verification and limits

- Local source Python suite and dashboard build passed. The dashboard/native bridge exercises all eight creative workspaces.
- Actual VLC playback verified resume, rate restoration and PNG timeline-frame extraction on synthetic media. Packaged Windows workspace, dashboard and OCR checks passed for 0.34.0 locally. Its Windows CI dashboard shortcut timeout led to the 0.34.1 playback initialization fix and new regression.
- Writer tests cover local autosave, multiline formatting and native clipboard insertion. Additional checks exercised JSON round trip, revisions, multipage PDFs and alternate writing mode PDFs.
- Full Final Draft layout equivalence, advanced production scheduling and graphical relationship mapping remain beyond these basic workflows. Requested live dictation, unusual subtitle styling, reverse-engineering coverage and every combination of codecs and track preferences have not been exhaustively verified.

[Stitch](https://stitch.withgoogle.com/projects/11149927256888480804) · [Figma](https://www.figma.com/design/ndL8t4SGHu25HmLtNOc9e5)
