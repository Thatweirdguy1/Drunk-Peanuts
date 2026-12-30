"""Pages' native Word style, section and revision operations."""
from copy import deepcopy
from datetime import datetime, timezone
from difflib import SequenceMatcher
from io import BytesIO

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION_START
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor, QTextFormat
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QComboBox, QDoubleSpinBox, QFormLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout

from office_editing import command


STYLE = QTextFormat.UserProperty + 1
SECTION = QTextFormat.UserProperty + 2
CURRENT_STYLE = QTextFormat.UserProperty + 3
REVISION_TAGS = {'ins', 'del', 'moveFrom', 'moveTo', 'pPrChange', 'rPrChange',
                 'sectPrChange', 'tblPrChange', 'trPrChange', 'tcPrChange',
                 'numberingChange', 'tblGridChange'}


def document_for(pages):
    if pages.native_pages_data:
        return Document(BytesIO(pages.native_pages_data))
    return Document(pages.imported_docx) if pages.imported_docx else Document()


def revisions(doc):
    return [node for node in doc.element.body.iter() if node.tag in {qn('w:' + kind) for kind in REVISION_TAGS}]


def resolve_revision(node, accept):
    kind = node.tag
    parent = node.getparent()
    if parent.tag != qn('w:p') or kind not in (qn('w:ins'), qn('w:del')) or any(
            run.tag != qn('w:r') or any(child.tag not in (qn('w:rPr'), qn('w:t'), qn('w:delText'))
                                        for child in run) for run in node):
        raise ValueError('This revision requires Word. Pages supports ordinary inline text insertions and deletions.')
    if accept == (kind == qn('w:ins')):
        for run in node:
            for item in run.findall(qn('w:delText')):
                item.tag = qn('w:t')
            node.addprevious(run)
    parent.remove(node)


def add_revision_text(paragraph, before, after, author, next_id):
    """Write inline Word revision runs while retaining paragraph properties."""
    runs = paragraph.runs
    if any(node.tag not in (qn('w:pPr'), qn('w:r')) for node in paragraph._p) or any(
            child.tag not in (qn('w:rPr'), qn('w:t')) for run in runs for child in run._r):
        raise ValueError('Track Changes supports text-only paragraphs. This paragraph has embedded or special content.')
    props = [run._r.rPr for run in runs]
    if props and len({prop.xml if prop is not None else '' for prop in props}) > 1:
        raise ValueError('Track Changes currently requires uniform character formatting within an edited paragraph.')
    paragraph.clear()

    def add(value, kind=None):
        if not value:
            return
        run = paragraph.add_run(value)
        if props and props[0] is not None:
            run._r.insert(0, deepcopy(props[0]))
        if kind:
            wrapper = OxmlElement('w:' + kind)
            wrapper.set(qn('w:id'), str(next_id()))
            wrapper.set(qn('w:author'), author)
            wrapper.set(qn('w:date'), datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
            if kind == 'del':
                for child in run._r.findall(qn('w:t')):
                    child.tag = qn('w:delText')
            run._r.addprevious(wrapper)
            wrapper.append(run._r)

    for kind, start, end, new_start, new_end in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if kind == 'equal':
            add(before[start:end])
        else:
            add(before[start:end], 'del')
            add(after[new_start:new_end], 'ins')


def native_update(pages, doc):
    """Use native XML edits when the imported paragraph mapping is intact."""
    blocks = editor_blocks(pages)
    styles = [(index, block.blockFormat().property(STYLE)) for index, block in enumerate(blocks)
              if block.blockFormat().hasProperty(STYLE)]
    section_breaks = [(index, block.blockFormat().property(SECTION)) for index, block in enumerate(blocks)
                      if block.blockFormat().hasProperty(SECTION)]
    texts = [block.text() for block in blocks]
    before = pages.original_paragraphs
    if (styles and not pages.track_author) or section_breaks:
        if doc.tables or len(doc.paragraphs) != len(blocks):
            raise ValueError('Native style, section and tracking edits require an unchanged body paragraph structure in imported DOCX files.')
        if not pages.track_author and (texts != before or pages.editor.toHtml() != pages.original_body_html):
            raise ValueError('Save body edits before applying native styles or section breaks to this imported document.')
        if not pages.track_author:
            for index, name in styles:
                doc.paragraphs[index].style = name
        for index, mode in section_breaks:
            mark_section(doc, doc.paragraphs[index - 1], mode)
    if pages.track_author:
        if section_breaks or pages.section_styles:
            raise ValueError('Save section changes in a separate editing session.')
        from office_pages_revisions import export_tracked_pages
        export_tracked_pages(pages, doc, blocks)
        if doc.settings.element.find(qn('w:trackRevisions')) is None:
            marker = OxmlElement('w:trackRevisions')
            doc.settings.element.insert_element_before(marker, 'w:doNotTrackMoves', 'w:doNotTrackFormatting',
                                                       'w:documentProtection', 'w:defaultTabStop')
    elif pages.native_pages_data and pages.editor.toHtml() != pages.original_body_html:
        raise ValueError('Save the revision review before editing the document body.')
    return bool(styles or section_breaks or pages.track_author or pages.native_pages_data)


def editor_blocks(pages):
    block = pages.editor.document().begin()
    blocks = []
    while block.isValid():
        blocks.append(block)
        block = block.next()
    return blocks


def apply_style_markers(pages, doc):
    blocks = editor_blocks(pages)
    if doc.tables or len(doc.paragraphs) != len(blocks):
        return
    for paragraph, block in zip(doc.paragraphs, blocks):
        fmt = block.blockFormat()
        fmt.setProperty(CURRENT_STYLE, paragraph.style.name)
        QTextCursor(block).setBlockFormat(fmt)


def mark_section(doc, previous, mode):
    if previous._p.get_or_add_pPr().find(qn('w:sectPr')) is not None:
        raise ValueError('A section break already exists here.')
    following = next((node.find('./' + qn('w:pPr') + '/' + qn('w:sectPr'))
                      for node in previous._p.itersiblings()
                      if node.find('./' + qn('w:pPr') + '/' + qn('w:sectPr')) is not None),
                     doc.sections[-1]._sectPr)
    previous._p.get_or_add_pPr().append(deepcopy(following))
    following.start_type = WD_SECTION_START.CONTINUOUS if mode == 'Continuous' else WD_SECTION_START.NEW_PAGE


def apply_layout(section, settings):
    landscape = settings['orientation'] == 'Landscape'
    width, height = {'Letter': (215.9, 279.4), 'A4': (210, 297), 'Legal': (215.9, 355.6)}[settings['paper']]
    section.orientation = WD_ORIENT.LANDSCAPE if landscape else WD_ORIENT.PORTRAIT
    section.page_width, section.page_height = (Mm(height), Mm(width)) if landscape else (Mm(width), Mm(height))
    for side in ('top', 'bottom', 'left', 'right'):
        setattr(section, side + '_margin', Mm(settings[side]))
    columns = section._sectPr.find(qn('w:cols'))
    if columns is None:
        columns = OxmlElement('w:cols')
        section._sectPr.insert_element_before(columns, 'w:formProt', 'w:vAlign', 'w:titlePg', 'w:docGrid', 'w:sectPrChange')
    for child in list(columns):
        columns.remove(child)
    columns.set(qn('w:num'), str(settings['columns']))
    columns.set(qn('w:equalWidth'), '1')


def section_layout(pages):
    doc = document_for(pages)
    dialog = QDialog(pages)
    dialog.setWindowTitle('Section layout')
    form = QFormLayout(dialog)
    selector = QComboBox()
    pending_count = sum(block.blockFormat().hasProperty(SECTION) for block in editor_blocks(pages))
    selector.addItems([f'Section {i + 1}' for i in range(len(doc.sections) + pending_count)])
    paper = QComboBox()
    paper.addItems(['A4', 'Letter', 'Legal'])
    orientation = QComboBox()
    orientation.addItems(['Portrait', 'Landscape'])
    form.addRow('Apply to', selector)
    form.addRow('Paper size', paper)
    form.addRow('Orientation', orientation)
    margins = {}
    for side in ('top', 'bottom', 'left', 'right'):
        field = QDoubleSpinBox()
        field.setRange(0, 100)
        field.setSuffix(' mm')
        margins[side] = field
        form.addRow(side.title() + ' margin', field)
    columns = QComboBox()
    columns.addItems(['1', '2', '3'])
    form.addRow('Columns', columns)
    form.addRow(QLabel('Word reads the saved section layout. The Pages editor remains a continuous view.'))

    def load(index):
        current = doc.sections[min(index, len(doc.sections) - 1)]
        height = max(value.mm if value else 0 for value in (current.page_width, current.page_height))
        default_paper = 'Legal' if height > 320 else 'A4' if height > 290 else 'Letter'
        pending = pages.section_styles.get(index, {})
        paper.setCurrentText(pending.get('paper', default_paper))
        orientation.setCurrentText(pending.get('orientation', 'Landscape' if current.orientation == WD_ORIENT.LANDSCAPE else 'Portrait'))
        for side, field in margins.items():
            margin = getattr(current, side + '_margin')
            field.setValue(pending.get(side, margin.mm if margin is not None else 25.4))
        existing = current._sectPr.find(qn('w:cols'))
        columns.setCurrentText(str(pending.get('columns', existing.get(qn('w:num'), '1') if existing is not None else '1')))

    selector.currentIndexChanged.connect(load)
    load(0)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() == QDialog.Accepted:
        pages.section_styles[selector.currentIndex()] = dict(paper=paper.currentText(), orientation=orientation.currentText(),
            columns=int(columns.currentText()), **{side: field.value() for side, field in margins.items()})
        pages.rich_changed = True
        pages.editor.document().setModified(True)


def section_break(pages):
    cursor = pages.editor.textCursor()
    if cursor.blockNumber() == 0 or cursor.currentTable():
        raise ValueError('Put the cursor in the top-level paragraph that begins the new section.')
    mode, ok = QInputDialog.getItem(pages, 'Section break', 'Start the section', ['Next page', 'Continuous'], 0, False)
    if ok:
        fmt = cursor.blockFormat()
        fmt.setProperty(SECTION, mode)
        cursor.setBlockFormat(fmt)
        pages.rich_changed = True


def paragraph_styles(pages):
    doc = document_for(pages)
    names = [style.name for style in doc.styles if style.type == WD_STYLE_TYPE.PARAGRAPH]
    cursor = pages.editor.textCursor()
    current = cursor.blockFormat().property(STYLE) or cursor.blockFormat().property(CURRENT_STYLE)
    dialog = QDialog(pages)
    dialog.setWindowTitle('Paragraph styles')
    form = QFormLayout(dialog)
    picker = QComboBox()
    picker.addItems(names + list(pages.new_word_styles))
    if current:
        picker.setCurrentText(current)
    form.addRow('Apply to selected paragraphs', picker)
    custom = QLineEdit()
    custom.setPlaceholderText('Optional')
    form.addRow('New style name', custom)
    size = QDoubleSpinBox()
    size.setRange(6, 96)
    size.setValue(12)
    size.setSuffix(' pt')
    form.addRow('New style font size', size)
    bold = QCheckBox('Bold')
    form.addRow('New style emphasis', bold)
    hint = QLabel('A new style inherits the selected Word style.')
    form.addRow(hint)
    buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Apply).clicked.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec() != QDialog.Accepted:
        return
    name = custom.text().strip()
    if name:
        if picker.findText(name, Qt.MatchFixedString) != -1:
            raise ValueError('Choose a new name. That paragraph style already exists.')
        pages.new_word_styles[name] = (picker.currentText(), size.value(), bold.isChecked())
    else:
        name = picker.currentText()
    set_paragraph_style(pages, name)


def set_paragraph_style(pages, name):
    cursor = pages.editor.textCursor()
    first = cursor.selectionStart()
    last = max(first, cursor.selectionEnd() - 1)
    block = pages.editor.document().findBlock(first)
    cursor.beginEditBlock()
    while block.isValid() and block.position() <= last:
        part = QTextCursor(block)
        fmt = part.blockFormat()
        fmt.setProperty(STYLE, name)
        part.setBlockFormat(fmt)
        block = block.next()
    cursor.endEditBlock()
    pages.rich_changed = True
    pages.statusBar().showMessage(f'Style applied: {name}', 3500)


def define_styles(doc, definitions):
    for name, (base, size, bold) in definitions.items():
        style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = doc.styles[base]
        style.font.size = Pt(size)
        style.font.bold = bold


def track(pages):
    if pages.track_author:
        if pages.editor.document().isModified():
            raise ValueError('Save the tracked edits before turning tracking off.')
        pages.track_author = ''
        pages.track_button.setText('Track Changes…')
        return
    if not pages.imported_docx or pages.editor.document().isModified():
        raise ValueError('Save the document as DOCX before turning on Track Changes.')
    doc = document_for(pages)
    if doc.tables or revisions(doc) or len(doc.paragraphs) != len(editor_blocks(pages)):
        raise ValueError('Track Changes requires an unrevised document with top-level paragraphs.')
    author, ok = QInputDialog.getText(pages, 'Track Changes', 'Revision author')
    if ok and author.strip():
        from office_pages_revisions import format_snapshot
        pages.track_author = author.strip()
        pages.tracked_formats = [format_snapshot(block) for block in editor_blocks(pages)]
        pages.track_button.setText(f'Track Changes: {pages.track_author}')
        pages.rich_changed = True


def review(pages):
    if pages.editor.document().isModified():
        raise ValueError('Save current edits before opening the revision review.')
    doc = document_for(pages)
    from office_pages_revisions import resolve_extended_revision, review_items
    changes = review_items(doc, revisions(doc))
    if not changes:
        raise ValueError('This document has no saved revisions to review.')
    dialog = QDialog(pages)
    dialog.setWindowTitle('Review Word revisions')
    layout = QVBoxLayout(dialog)
    listing = QListWidget()
    for node in changes:
        kind = node.tag.split('}')[-1]
        paragraph = node
        while paragraph is not None and paragraph.tag != qn('w:p'):
            paragraph = paragraph.getparent()
        paragraph_mark = node.getparent().tag == qn('w:rPr') and kind in {'ins', 'del'}
        content = paragraph if paragraph is not None and (paragraph_mark or kind.endswith('PrChange')) else node
        snippet = ''.join(child.text or '' for child in content.iter() if child.tag in (qn('w:t'), qn('w:delText')))[:100]
        label = {'ins': 'Inserted paragraph' if paragraph_mark else 'Inserted text',
                 'del': 'Deleted paragraph' if paragraph_mark else 'Deleted text',
                 'rPrChange': 'Character formatting', 'pPrChange': 'Paragraph formatting'}.get(kind, kind)
        listing.addItem(f"{label} · {node.get(qn('w:author'), 'Unknown author')} · {snippet}")
    layout.addWidget(listing)
    status = QLabel()
    status.setWordWrap(True)
    layout.addWidget(status)
    listing.setCurrentRow(0)
    resolved = [False]

    def decide(accept):
        row = listing.currentRow()
        if row < 0:
            return
        try:
            if not resolve_extended_revision(changes[row], accept):
                resolve_revision(changes[row], accept)
        except ValueError as error:
            status.setText(str(error))
            return
        changes.pop(row)
        listing.takeItem(row)
        resolved[0] = True

    for title, accept in [('Accept selected', True), ('Reject selected', False)]:
        control = QPushButton(title)
        control.clicked.connect(lambda checked=False, value=accept: decide(value))
        layout.addWidget(control)
    buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Apply).clicked.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(650, 390)
    if dialog.exec() != QDialog.Accepted or not resolved[0]:
        return
    stream = BytesIO()
    doc.save(stream)
    pages.native_pages_data = stream.getvalue()
    from office_documents import docx_html
    pages.editor.setHtml(docx_html(doc))
    pages.original_body_html = pages.editor.toHtml()
    pages.original_paragraphs = [p.text for p in doc.paragraphs]
    pages.track_author = ''
    pages.track_button.setText('Track Changes…')
    pages.rich_changed = True
    pages.editor.document().setModified(True)


def setup_native_pages(pages):
    from office_pages_comments import add_comment, show_comments
    pages.native_pages_data = None
    pages.section_styles = {}
    pages.new_word_styles = {}
    pages.track_author = ''
    pages.tracked_formats = []
    pages.comment_author = ''
    command(pages, 'Home', 'Paragraph styles…', lambda: paragraph_styles(pages), 'title')
    command(pages, 'Layout', 'Section break…', lambda: section_break(pages))
    command(pages, 'Layout', 'Section layout…', lambda: section_layout(pages))
    pages.track_button = command(pages, 'Review', 'Track Changes…', lambda: track(pages))
    command(pages, 'Review', 'Review Word revisions…', lambda: review(pages))
    command(pages, 'Review', 'New Word comment…', lambda: add_comment(pages), shortcut='Ctrl+Alt+M')
    command(pages, 'Review', 'Word comments…', lambda: show_comments(pages))
    command(pages, 'View', 'Toggle paginated editing', pages.toggle_pagination)
    command(pages, 'View', 'Go to page…', pages.go_to_page)
