import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.oxml.ns import qn
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from office_pages_native import resolve_revision, revisions, section_break, set_paragraph_style
from office_suite import Pages

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


class NativePagesTest(unittest.TestCase):
    def test_style_sections_and_track_changes_round_trip_in_pages(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'original.docx'
            target = Path(folder) / 'styled.docx'
            revised = Path(folder) / 'revised.docx'
            original = Document()
            original.add_paragraph('Production notes')
            original.add_paragraph('The red train arrives.')
            original.save(source)
            pages = Pages()
            pages.open(source)
            pages.new_word_styles['Production heading'] = ('Heading 2', 21, True)
            set_paragraph_style(pages, 'Production heading')
            cursor = pages.editor.textCursor()
            cursor.movePosition(QTextCursor.End)
            pages.editor.setTextCursor(cursor)
            with patch('office_pages_native.QInputDialog.getItem', return_value=('Next page', True)):
                section_break(pages)
            pages.section_styles[1] = dict(paper='A4', orientation='Landscape', columns=2,
                                           top=18, bottom=20, left=22, right=24)
            pages._write(target)
            output = Document(target)
            self.assertEqual(output.paragraphs[0].style.name, 'Production heading')
            self.assertEqual(output.styles['Production heading'].base_style.name, 'Heading 2')
            self.assertEqual(len(output.sections), 2)
            self.assertGreater(output.sections[1].page_width, output.sections[1].page_height)
            self.assertAlmostEqual(output.sections[1].left_margin.mm, 22, places=1)
            self.assertEqual(output.sections[1]._sectPr.find(qn('w:cols')).get(qn('w:num')), '2')
            from office_pages_native import track
            with patch('office_pages_native.QInputDialog.getText', return_value=('Sample Editor', True)):
                track(pages)
            cursor = pages.editor.document().find('red')
            cursor.insertText('blue')
            pages._write(revised)
            self.assertIn('blue', pages.editor.toPlainText())
            result = Document(revised)
            self.assertTrue(revisions(result))
            self.assertEqual({n.get(qn('w:author')) for n in revisions(result)}, {'Sample Editor'})
            self.assertEqual(len(result.sections), 2)
            for node in revisions(result):
                resolve_revision(node, True)
            self.assertEqual(result.paragraphs[1].text, 'The blue train arrives.')
            self.assertEqual(Document(source).paragraphs[1].text, 'The red train arrives.')
            result = Document(revised)
            for node in revisions(result):
                resolve_revision(node, False)
            self.assertEqual(result.paragraphs[1].text, 'The red train arrives.')
            pages.close()
