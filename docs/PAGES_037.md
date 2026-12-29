# Pages 0.37 · Word styles, sections and revisions

- **Home → Paragraph styles** applies an existing Word paragraph style to the current paragraph or selection. Enter a new style name, choose its base, size and emphasis to create a named style. Save as DOCX to write the style definition and references.
- **Layout → Section break** starts a section at the current top-level paragraph. Choose continuous or next page. **Layout → Section layout** sets Letter, A4 or Legal paper, orientation, four margins and one to three equal-width columns for a selected section.
- **Review → Track Changes** starts an inline text editing session on a saved DOCX. Enter the revision author, edit text within existing paragraphs and save. **Review → Review Word revisions** lists saved changes and provides accept or reject for supported text revisions. Apply the review and save the DOCX.

[Editable Pages controls in Figma](https://www.figma.com/design/ndL8t4SGHu25HmLtNOc9e5?node-id=4-2) · [Pages concept in Stitch](https://stitch.withgoogle.com/projects/11149927256888480804)

## Word round trip

The test fixture used a named style based on Heading 2, a portrait first section, a landscape A4 second section with two columns, and an inline replacement. Installed Word 16 recognized the style, both sections and all three revision runs. Word resaved the DOCX and reopened it with those settings intact. Accepting all revisions produced the revised sentence. Rejecting all revisions restored the original.

Pages shows a continuous editor. Print layout for a saved multi-section file uses installed Word or LibreOffice. Tracking covers inline text in existing top-level paragraphs with uniform character formatting. Save ends the tracking session, and saved revisions can be reviewed in Pages or Word. Paragraph insertion/deletion, tracked formatting, table revisions, comments and live paginated editing are future Office parity work. Pages blocks unsupported rich rebuilds of complex imports that contain revisions, multiple sections or certain advanced structures.
