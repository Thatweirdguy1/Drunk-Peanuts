"""Native DOCX comments anchored to editable Pages paragraphs."""
from copy import deepcopy
from io import BytesIO

from docx.oxml.ns import qn
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QListWidget,
    QPlainTextEdit, QPushButton, QVBoxLayout,
)


def anchors(doc):
    for index, paragraph in enumerate(doc.paragraphs):
        position = 0
        for node in paragraph._p:
            if node.tag == qn('w:commentRangeStart'):
                yield node.get(qn('w:id')), index, position
            position += sum(len(text.text or '') for text in node.iter(qn('w:t')))


def split_run(paragraph, offset):
    """Split a plain text run at a comment boundary, retaining its formatting."""
    position = 0
    for run in paragraph.runs:
        following = position + len(run.text)
        if position < offset < following:
            if any(child.tag not in (qn('w:t'), qn('w:rPr')) for child in run._r):
                raise ValueError('The selection crosses a run with special content.')
            tail = deepcopy(run._r)
            run._r.addnext(tail)
            from docx.text.run import Run
            right = Run(tail, paragraph)
            relative = offset - position
            left_text, right_text = run.text[:relative], run.text[relative:]
            run.text = left_text
            right.text = right_text
            break
        position = following


def anchor_comment(doc, paragraph, start, end, author, message):
    if not 0 <= start < end <= len(paragraph.text):
        raise ValueError('Select text in a single paragraph.')
    eligible = {qn('w:pPr'), qn('w:r'), qn('w:commentRangeStart'), qn('w:commentRangeEnd')}
    if any(child.tag not in eligible for child in paragraph._p) or any(
            child.tag not in {qn('w:rPr'), qn('w:t'), qn('w:commentReference'), qn('w:tab'), qn('w:br')}
            for run in paragraph.runs for child in run._r):
        raise ValueError('Choose a text selection without fields, linked objects or pending revisions.')
    split_run(paragraph, end)
    split_run(paragraph, start)
    selected = []
    position = 0
    for run in paragraph.runs:
        following = position + len(run.text)
        if following > position and start <= position and following <= end:
            selected.append(run)
        position = following
    if not selected:
        raise ValueError('Select Word text to anchor the comment.')
    return doc.add_comment(selected, text=message, author=author)


def delete_comment(doc, comment):
    ident = str(comment.comment_id)
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    root = doc.part.part_related_by(RT.COMMENTS).element
    for node in list(root):
        if node.tag == qn('w:comment') and node.get(qn('w:id')) == ident:
            root.remove(node)
    for part in doc.part.package.parts:
        element = getattr(part, 'element', None)
        if element is None:
            continue
        for node in list(element.iter(qn('w:commentRangeStart'), qn('w:commentRangeEnd'), qn('w:commentReference'))):
            if node.get(qn('w:id')) == ident:
                node.getparent().remove(node)


def comment_source(pages):
    from office_pages_native import document_for, editor_blocks
    if not pages.imported_docx:
        raise ValueError('Save as DOCX to use Word comments.')
    if pages.editor.document().isModified() and not pages.native_pages_data:
        raise ValueError('Save the current edits before changing comments.')
    if pages.editor.toHtml() != pages.original_body_html:
        raise ValueError('Save the current edits before changing comments.')
    return document_for(pages), editor_blocks(pages)


def commit_comments(pages, doc):
    stream = BytesIO()
    doc.save(stream)
    pages.native_pages_data = stream.getvalue()
    pages.rich_changed = True
    pages.editor.document().setModified(True)


def add_comment(pages):
    doc, blocks = comment_source(pages)
    cursor = pages.editor.textCursor()
    block = pages.editor.document().findBlock(cursor.selectionStart())
    if (doc.tables or len(doc.paragraphs) != len(blocks) or not cursor.hasSelection() or
            cursor.selectionEnd() > block.position() + block.length() - 1):
        raise ValueError('Select text in one top-level paragraph to anchor a comment.')
    paragraph = doc.paragraphs[block.blockNumber()]
    if paragraph.text != block.text():
        raise ValueError('Resolve the paragraph’s tracked text before adding a comment there.')
    # Qt offsets are UTF-16 code units. Word text here is indexed by Python characters.
    encoded = block.text().encode('utf-16-le')
    start = len(encoded[:2 * (cursor.selectionStart() - block.position())].decode('utf-16-le'))
    end = len(encoded[:2 * (cursor.selectionEnd() - block.position())].decode('utf-16-le'))
    dialog = QDialog(pages)
    dialog.setWindowTitle('New Word comment')
    form = QFormLayout(dialog)
    author = QLineEdit(pages.comment_author)
    message = QPlainTextEdit()
    message.setPlaceholderText('Write a comment…')
    form.addRow('Selected text', QLabel(cursor.selectedText()[:100]))
    form.addRow('Author', author)
    form.addRow('Comment', message)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    form.addRow(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    if dialog.exec() != QDialog.Accepted:
        return
    if not author.text().strip() or not message.toPlainText().strip():
        raise ValueError('Enter an author and a comment.')
    anchor_comment(doc, paragraph, start, end, author.text().strip(), message.toPlainText())
    pages.comment_author = author.text().strip()
    commit_comments(pages, doc)


def show_comments(pages):
    doc, blocks = comment_source(pages)
    comments = list(doc.comments)
    if not comments:
        raise ValueError('This document has no comments.')
    dialog = QDialog(pages)
    dialog.setWindowTitle('Word comments')
    layout = QVBoxLayout(dialog)
    listing = QListWidget()
    layout.addWidget(listing)
    body = QPlainTextEdit()
    body.setReadOnly(True)
    layout.addWidget(body)
    locations = {str(ident): (index, offset) for ident, index, offset in anchors(doc)} if not doc.tables and len(doc.paragraphs) == len(blocks) else {}
    for item in comments:
        listing.addItem(f'{item.author} · {item.text.splitlines()[0][:90] if item.text else "Comment"}')
    changed = [False]

    def select(row):
        body.setPlainText(comments[row].text if 0 <= row < len(comments) else '')

    def jump():
        row = listing.currentRow()
        if row < 0:
            return
        location = locations.get(str(comments[row].comment_id))
        if location is None:
            return
        index, offset = location
        block = blocks[index]
        cursor = QTextCursor(block)
        utf16 = len(block.text()[:offset].encode('utf-16-le')) // 2
        cursor.setPosition(block.position() + utf16)
        pages.editor.setTextCursor(cursor)
        pages.editor.ensureCursorVisible()

    def remove():
        row = listing.currentRow()
        if row >= 0:
            delete_comment(doc, comments.pop(row))
            listing.takeItem(row)
            changed[0] = True

    listing.currentRowChanged.connect(select)
    listing.setCurrentRow(0)
    for label, callback in [('Go to anchor', jump), ('Remove selected comment', remove)]:
        button = QPushButton(label)
        button.clicked.connect(callback)
        layout.addWidget(button)
    buttons = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Apply).clicked.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(580, 420)
    if dialog.exec() == QDialog.Accepted and changed[0]:
        commit_comments(pages, doc)
