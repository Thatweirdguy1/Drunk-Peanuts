# Drunk Peanuts workspace guide

## Current capabilities

| Workspace | Authoring and editing | Files and output |
| --- | --- | --- |
| Pages | Rich text, fonts and paragraph alignment, lists, images, tables, rendered charts and shapes, local video links, page breaks, headers and footers with Word page fields | DOCX, HTML, TXT, PDF export |
| Tables | Cell editing, formulas and formula bar, selected-cell calculations, row and column insertion, native charts, anchored images and local video links | XLSX and CSV. CSV stores plain tabular data |
| Dazzle | Slide thumbnails and ordering, text and media, freeform and boolean shapes, grouping and alignment, tables, charts, animation timeline, transitions, speaker notes, comments, alt text and presenter view | PPTX, Dazzle projects, templates, slideshows, PDF and PNG. Legacy imports can use LibreOffice |
| Sketch | Freehand raster drawing, pen size and color, eraser, clear canvas and image editing | PNG, JPEG and BMP |
| Organize | Create SQLite tables, edit records, inspect table fields and exchange tabular data with CSV | SQLite and CSV |
| Formulaic | Equation source and rendered preview, fractions, roots, scripts, Greek symbols and MathML | Formulaic source, MathML, OpenDocument Formula, PDF and PNG |
| Writer | Screenplay, theatre and general modes, scene cards, beats, characters and relationships, revisions, focus timers, draft recovery, production breakdown, shots, cast-aware schedules and dictation through Wispr Flow | Writer JSON, Fountain, Final Draft FDX, PDF, HTML, TXT, Markdown and production CSV |
| Play | Local playlists, resume and per-file settings, thumbnail seek, chapters, speed, track selection, subtitles and sync, equalizer, video adjustments, fullscreen, PiP, frame/GIF capture, history and favourites | Local audio/video via VLC, external captions and M3U playlists |
| Convert | Batch conversion and compression, folder destination, PDF arrangement, OCR, image tools, media trim, ZIP creation/extraction and per-file output format | Images, documents, spreadsheets, slides, PDFs, audio, video and ZIP. Some legacy Office formats require Office or LibreOffice |
| Suite | Local templates, command palette, themes, keyboard shortcuts, recent files, workspace restoration and update checks | Windows installer, portable Windows build and macOS packages |

[Workspace screenshots](WORKSPACE_GALLERY_0302.md) · [Dazzle compatibility](DAZZLE_033.md) · [Play and Writer controls](PLAY_WRITER_035.md)

## Writer workflows

[Editable Writer design frames](https://www.figma.com/design/ndL8t4SGHu25HmLtNOc9e5?node-id=3-2) · [Writer concepts in Stitch](https://stitch.withgoogle.com/projects/11149927256888480804)

**Print layout.** Open **Page settings → Preview printed pages**. The preview renders the same PDF generator as Export. The first script page is unnumbered by default. For imported FDX, Writer reads supported paper dimensions, margins, document leading, indents, paragraph alignment and spacing, font styles, starts-new-page options, page numbering and dialogue continuation settings. The Writer JSON project retains the imported FDX so that reopening the project retains those settings. Enter `===` on its own line for a forced break. Exact comparison with Final Draft requires a matching FDX and reference PDF from Final Draft. Writer uses Courier metrics and its own line and page breaking. Long dual dialogue, custom headers and proprietary font metrics can produce different pagination.

**Shooting schedule.** In Writer, choose **Shooting schedule → Plan by cast availability**. Choose the shooting date range and maximum scenes per day. Enter the days or inclusive ranges each cast member can work, such as `2027-01-12, 2027-01-15..2027-01-17`. Blank means available throughout the range. Enter `None` for unavailable. Assign non-speaking roles in **Additional cast** before opening the planner. It fills undated scenes and reports scenes without feasible slots and existing dates that conflict. Save the schedule to keep the assignments and availability in the draft. Clear a scene's date to make it eligible for replanning.

The planner uses whole-day availability and counts scenes rather than estimating hours. Use the schedule table for call/wrap times. It prefers a matching location where a fixed scene already occupies a day. Crew/equipment availability, travel, work-hour rules and location time windows remain manual.

**Windows Explorer.** Right-click a file and choose **Convert with Drunk Peanuts**. On Windows 11, open **Show more options** to see the command. The file is queued directly in Convert, including media and Office documents.

## Proposed additions

| Priority | Workspace | Next improvement |
| --- | --- | --- |
| High | Writer | Compare page break positions against paired FDX/PDF exports from Final Draft. Add locked production pages and scene continuation marks |
| High | Writer | Add time windows, scene duration estimates, location availability, cast call sheets and a conflict calendar |
| High | Convert | Save named output recipes and preview the output size or quality before starting a batch |
| High | Suite | Add an activity history showing exports, output locations and failed jobs with a retry action |
| Medium | Pages | Outline navigation, comments and revision review, page styles and a broader DOCX fidelity test corpus |
| Medium | Tables | Filter/sort, frozen panes, validation rules, pivot summaries and clearer formula error inspection |
| Medium | Dazzle | Editable slide masters, alignment guides and typography diagnostics for missing fonts |
| Medium | Sketch | Layers, selections, shape and text tools, transforms and undo history |
| Medium | Organize | Typed schema editor, filters, saved views and a parameterized query builder |
| Medium | Formulaic | Symbol palette, reusable equation blocks, LaTeX import/export and accessible equation text |
| Medium | Suite | A local project bundle linking a script, storyboard, production schedule, reference media and generated assets while retaining their native formats |
