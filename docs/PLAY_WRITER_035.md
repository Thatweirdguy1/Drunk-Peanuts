# Play and Writer 0.35.1

## Customize subtitles

In Play, reveal the bottom controls and select **Playback options**, then **Subtitle appearance**. The sample shows font, text size, colors, opacity and distance from the bottom as the settings change. Click either color swatch to choose a color. The preview text is editable and is used only in the settings dialog. Apply to playback recreates the VLC renderer, retaining playback state and the current external subtitle attachment when applicable.

VLC can honor text settings for ordinary text subtitles such as SRT. Styled ASS subtitles and image-based formats may retain their own appearance. The preview is a sample caption rather than a pixel-exact rendering of each subtitle format. Audio equalizer sliders apply changes as they move. Video sliders preview on the active video; closing the adjustments dialog without applying restores the previous values. Rotation applies the next time media opens.

## Writer

- **Characters** displays a graphical map. Select a character to highlight their shared-scene connections and use **Add or edit relationship** to annotate a link. Profiles remain stored with the script.
- **Shooting schedule** allows you to assign shooting dates, day numbers, location, call and wrap times, and notes per scene. Group unscheduled scenes by location as a starting point. Export the chronological schedule with cast, shots and production fields from **Production breakdown**.
- **Save** and **Open** support native JSON projects directly. Projects retain writing mode, Fountain source, page settings, relationships and scheduling notes. Fountain and existing export formats remain supported. New drafts can start as screenplay, theatre or general writing.
- **Page settings** controls title-page inclusion and PDF page numbering. The status shows the current page, total preview pages and timed-writing countdown. The editor distinguishes all eight selected element types in its own Fountain-based representation.
- The live Windows Wispr Flow test delivered the test sentence “The train arrives at sunrise.” into an isolated editable Writer draft. No private script was used.

## Verification

The 0.35.1 source regression run passed 127 tests with one skip, and all eight native workspaces passed the dashboard check. A synthetic video confirmed 2,511 red subtitle pixels after applying new styling, at a retained paused position of 5 seconds, with the external subtitle track restored. The new preview and schedule tests also passed.

The shooting schedule is an editable planning tool with location grouping. Complex resource availability, conflict optimization and exact Final Draft pagination have further development scope.
