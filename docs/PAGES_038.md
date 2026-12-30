# Pages 0.38 · Editing and review

- Search **Toggle paginated editing** in **Commands** to show page boundaries and numbers as you edit. **Go to page** scrolls to a numbered page. Pages uses the first section's paper dimensions and Qt's own pagination. Word's precise multi-section and multi-column layout remains available through the saved DOCX and Word PDF export.
- Save a DOCX, select text in a top-level paragraph, and choose **New Word comment**. Use **Word comments** to read, jump to, or remove comments. Save again to persist the changes.
- Turn on **Track Changes** for a saved DOCX. It now records supported font and paragraph formatting changes and whole-paragraph insertions and deletions. Review with **Review Word revisions**. Edits to complex Word structures and simultaneous text and character formatting changes within one paragraph require separate workflows.

Synthetic Word testing confirmed an anchored comment, a bold-format revision and tracked paragraph insertion and deletion. Word resaved the file and retained the comment and revisions. Accept and reject produced the expected paragraphs and bold formatting.

[Editable Pages designs in Figma](https://www.figma.com/design/ndL8t4SGHu25HmLtNOc9e5?node-id=5-2) · [Pages concept in Stitch](https://stitch.withgoogle.com/projects/11149927256888480804)

## Open with on Windows

Right-click a PDF and choose **Open with → Pages · Drunk Peanuts**. If Windows omits it from the short list, choose **Choose another app**, or use **Show more options → Open in Drunk Peanuts Pages**. Text PDFs are reconstructed as editable copies. Scans or rotated pages can open as images. Save edits to a new DOCX. The source PDF stays intact.

Supported files for Dazzle, Tables, Sketch, Organize, Formulaic and Writer have equivalent workspace commands. Installer registration leaves existing default apps in place.

## Play on Windows

Windows defaults to software video decoding. To enable GPU decoding, use **Playback options → Video decoding** and reopen the media. Rapid 10-second jumps are combined and bounded to the active file. Synthetic H.264 MP4 and HEVC MKV playback and repeated ±10-second jumps passed on Windows.
