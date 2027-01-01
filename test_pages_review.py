import tempfile
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.oxml.ns import qn
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import QApplication
from reportlab.pdfgen.canvas import Canvas

from office_pages_comments import anchor_comment, delete_comment
from office_pages_native import editor_blocks, revisions, track
from office_pages_revisions import resolve_extended_revision, review_items
from office_suite import Pages
from windows_integration import WORKSPACE_EXTENSIONS

import unittest


def create_review_fixture(folder):
    source = folder / 'source.docx'
    document = Document()
    for value in ('Field notes', 'The retained paragraph.', 'Remove this whole paragraph.', 'This closing paragraph stays.'):
        document.add_paragraph(value)
    document.save(source)
    pages = Pages()
    pages.open(source)
    with patch('office_pages_native.QInputDialog.getText', return_value=('Sample Editor', True)):
        track(pages)
    selected = pages.editor.document().find('retained')
    pages.editor.setTextCursor(selected)
    pages.editor.setFontWeight(QFont.Bold)
    erase = QTextCursor(editor_blocks(pages)[2])
    position = erase.block().position()
    erase.setPosition(position + erase.block().length(), QTextCursor.KeepAnchor)
    erase.removeSelectedText()
    # Make insertion and deletion distinct by retaining an intervening paragraph.
    last = QTextCursor(editor_blocks(pages)[-1])
    last.movePosition(QTextCursor.End)
    last.insertText('\nAn extra paragraph follows.')
    revised = folder / 'review.docx'
    pages._write(revised)
    pages.close()
    return revised


class PagesReviewTest(unittest.TestCase):
    def test_page_indicator_follows_caret_in_a_wrapped_paragraph(self):
        from office_pages_view import PagesEditor

        app = QApplication.instance() or QApplication([])
        editor = PagesEditor()
        self.addCleanup(editor.close)
        editor.resize(420, 320)
        editor.show()
        editor.set_pagination((360, 360, 30))
        editor.setPlainText("A line of sample text. " * 220)
        app.processEvents()

        editor.moveCursor(QTextCursor.Start)
        self.assertEqual(editor.selection_page(), 1)
        editor.moveCursor(QTextCursor.End)
        self.assertGreater(editor.document().pageCount(), 1)
        self.assertEqual(editor.selection_page(), editor.document().pageCount())

        editor.go_to_page(2)
        self.assertEqual(editor.selection_page(), 2)
        editor.go_to_page(1)
        self.assertEqual(editor.selection_page(), 1)

    def test_live_pages_and_pdf_open_with(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'Open With fixture.pdf'
            canvas = Canvas(str(path))
            canvas.drawString(80, 700, 'Editable PDF sample')
            canvas.showPage()
            canvas.drawString(80, 700, 'Second sample page')
            canvas.save()
            window = Pages()
            window.open(path)
            self.assertIn('.pdf', WORKSPACE_EXTENSIONS['Pages'])
            self.assertIn('Editable PDF sample', window.editor.toPlainText())
            window.show()
            app.processEvents()
            window.toggle_pagination()
            window.editor.append('\n'.join(f'Line {i}' for i in range(140)))
            app.processEvents()
            self.assertGreater(window.editor.document().pageCount(), 1)
            self.assertIn('Line 139', window.editor.toPlainText())
            window.editor.document().setModified(False)
            window.close()

    def test_word_comment_range_and_cleanup(self):
        doc = Document()
        p = doc.add_paragraph('Choose these words.')
        comment = anchor_comment(doc, p, 7, 12, 'Reviewer', 'Check this phrase.')
        self.assertEqual(p.text, 'Choose these words.')
        self.assertEqual(comment.text, 'Check this phrase.')
        start = p._p.find(qn('w:commentRangeStart'))
        self.assertEqual(start.getnext().find(qn('w:t')).text, 'these')
        delete_comment(doc, comment)
        self.assertFalse(list(doc.comments))
        self.assertFalse(p._p.xpath('.//w:commentReference'))

    def test_native_formatting_and_added_deleted_paragraphs(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            target = create_review_fixture(Path(temp))
            doc = Document(target)
            items = review_items(doc, revisions(doc))
            self.assertTrue(any(node.tag == qn('w:rPrChange') for node in items))
            self.assertTrue(any(node.tag == qn('w:ins') and node.getparent().tag == qn('w:rPr') for node in items))
            self.assertTrue(any(node.tag == qn('w:del') and node.getparent().tag == qn('w:rPr') for node in items))
            for node in items:
                if node.getparent() is not None:
                    from office_pages_native import resolve_revision
                    if not resolve_extended_revision(node, False):
                        resolve_revision(node, False)
            self.assertEqual([p.text for p in doc.paragraphs],
                             ['Field notes', 'The retained paragraph.', 'Remove this whole paragraph.', 'This closing paragraph stays.'])
            self.assertFalse(any(run.bold for run in doc.paragraphs[1].runs))
