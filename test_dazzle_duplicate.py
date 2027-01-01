"""Tests for Dazzle's user-facing Duplicate Slide command."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Inches, Pt
from PySide6.QtCore import QByteArray, QBuffer, QCoreApplication, QEvent, QIODevice
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QMessageBox

from dazzle import Dazzle, effects
from office_ribbon import install_ribbon
from slide_transitions import settings as transition_settings, write as write_transition

NS_R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
NS_A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
NS_P = 'http://schemas.openxmlformats.org/presentationml/2006/main'


def _png_bytes(color_name='#3366cc', width=64, height=48):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(color_name))
    buffer = QByteArray()
    io_buf = QBuffer(buffer)
    io_buf.open(QIODevice.WriteOnly)
    image.save(io_buf, 'PNG')
    io_buf.close()
    return bytes(buffer)


def _slide_action(editor, label):
    return next(a for a in editor.slide_menu.actions() if a.text().replace('&', '') == label)


def _arrange_action(editor, label):
    return next(a for a in editor.arrange_menu.actions() if a.text().replace('&', '') == label)


class DuplicateSlideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        for widget in self.app.topLevelWidgets():
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_command_wiring_and_duplicate_object_preserved(self):
        editor = Dazzle()
        dup_actions = [a for a in editor.slide_menu.actions() if a.text().replace('&', '') == 'Duplicate slide']
        self.assertEqual(len(dup_actions), 1)
        self.assertEqual(dup_actions[0].shortcut().toString(), 'Ctrl+Shift+D')

        obj_action = _arrange_action(editor, 'Duplicate object')
        self.assertEqual(obj_action.shortcut().toString(), 'Ctrl+D')

        install_ribbon(editor)
        self.assertIn('Duplicate slide', editor.ribbon_buttons)
        self.assertEqual(editor.ribbon_buttons['Duplicate slide'].defaultAction(), dup_actions[0])

        # Verify Duplicate Object still duplicates a selected shape on the same slide.
        shape = editor.insert_text('Object to copy')
        count_before = len(editor.deck.slides[0].shapes)
        editor.choose(shape)
        obj_action.trigger()
        self.assertEqual(len(editor.deck.slides), 1)
        self.assertEqual(len(editor.deck.slides[0].shapes), count_before + 1)

        editor.dirty = False
        editor.close()

    def test_duplicate_middle_slide_full_roundtrip_and_undo_redo(self):
        png_data = _png_bytes('#2a7f62', 80, 60)
        with tempfile.TemporaryDirectory() as folder:
            source_path = Path(folder) / 'source.pptx'
            saved_path = Path(folder) / 'duplicated.pptx'

            deck = Presentation()
            deck.slide_width = Inches(13.333333)
            deck.slide_height = Inches(7.5)

            # Slide 0: Intro
            s0 = deck.slides.add_slide(deck.slide_layouts[1])
            s0.shapes.title.text = 'Intro'
            s0.placeholders[1].text = 'First slide'

            # Slide 1: Rich supported slide (active slide to duplicate)
            s1 = deck.slides.add_slide(deck.slide_layouts[1])
            s1.shapes.title.text = 'Source Title'
            s1.placeholders[1].text = 'Source Body'
            fill = s1.background.fill
            fill.solid()
            fill.fore_color.rgb = RGBColor.from_string('1E2A3A')

            box = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Pt(80), Pt(220), Pt(240), Pt(90))
            box.name = 'Link Box'
            box.text = 'Visit Example'
            box.fill.solid()
            box.fill.fore_color.rgb = RGBColor.from_string('FFDD22')
            box.click_action.hyperlink.address = 'https://example.com/shape'

            txt = s1.shapes.add_textbox(Pt(360), Pt(220), Pt(260), Pt(80))
            txt.name = 'Linked Text'
            p = txt.text_frame.paragraphs[0]
            r = p.add_run()
            r.text = 'Docs link'
            r.hyperlink.address = 'https://example.org/docs?a=1&b=2'

            pic = s1.shapes.add_picture(io.BytesIO(png_data), Pt(660), Pt(210), width=Pt(120))
            pic.name = 'Generated Image'

            write_transition(s1, 'Push', duration=0.8, direction='Right', advance=3.5)
            s1._element.set('show', '0')

            notes_tf = s1.notes_slide.notes_text_frame
            np0 = notes_tf.paragraphs[0]
            nr0 = np0.add_run()
            nr0.text = 'Speaker cue: '
            nr0.font.bold = True
            nr0.font.color.rgb = RGBColor.from_string('CC3300')
            nr1 = np0.add_run()
            nr1.text = 'keep formatting'
            nr1.font.italic = True
            np1 = notes_tf.add_paragraph()
            np1.text = 'Second notes line'

            # Slide 2: Trailing slide to prove insertion is immediately after Slide 1
            s2 = deck.slides.add_slide(deck.slide_layouts[1])
            s2.shapes.title.text = 'Outro'
            s2.placeholders[1].text = 'Last slide'

            deck.save(source_path)

            editor = Dazzle()
            editor.open(source_path)
            editor.select(1)

            # Add an object fade timing to the source shape via Dazzle's existing API.
            target_box = next(s for s in editor.deck.slides[1].shapes if s.name == 'Link Box')
            editor.animate_object(target_box, 0.7)

            orig_shapes = [(s.shape_id, s.name) for s in editor.deck.slides[1].shapes]
            orig_layout = editor.deck.slides[1].slide_layout
            orig_notes_part = editor.deck.slides[1].notes_slide.part

            # Duplicate through the Slide menu action.
            _slide_action(editor, 'Duplicate slide').trigger()

            self.assertEqual(len(editor.deck.slides), 4)
            self.assertEqual(editor.index, 2)
            self.assertEqual(editor.list.currentRow(), 2)
            self.assertEqual(
                [editor.deck.slides[i].shapes.title.text for i in range(4)],
                ['Intro', 'Source Title', 'Source Title', 'Outro'],
            )

            src = editor.deck.slides[1]
            dup = editor.deck.slides[2]
            self.assertIsNot(src.part, dup.part)
            self.assertEqual(dup.slide_layout, orig_layout)
            self.assertEqual([(s.shape_id, s.name) for s in dup.shapes], orig_shapes)
            self.assertEqual(dup._element.get('show'), '0')
            self.assertTrue(editor.list.item(2).text().startswith('Hidden · '))
            self.assertEqual(str(dup.background.fill.fore_color.rgb), '1E2A3A')
            self.assertEqual(
                transition_settings(dup),
                {'kind': 'Push', 'duration': 0.8, 'direction': 'Right', 'advance': 3.5},
            )
            self.assertEqual(effects(dup), {target_box.shape_id: 0.7})

            # Verify slide-local image and hyperlink rels point to valid entries in dup.part.rels.
            for node in dup._element.iter():
                for key, val in node.attrib.items():
                    if key.startswith('{' + NS_R + '}'):
                        self.assertIn(val, dup.part.rels)

            dup_pic = next(s for s in dup.shapes if s.name == 'Generated Image')
            self.assertEqual(dup_pic.image.blob, png_data)
            dup_box = next(s for s in dup.shapes if s.name == 'Link Box')
            self.assertEqual(dup_box.click_action.hyperlink.address, 'https://example.com/shape')
            dup_txt = next(s for s in dup.shapes if s.name == 'Linked Text')
            self.assertEqual(
                dup_txt.text_frame.paragraphs[0].runs[0].hyperlink.address,
                'https://example.org/docs?a=1&b=2',
            )

            # Verify formatted notes are independent and preserved.
            self.assertIsNot(dup.notes_slide.part, orig_notes_part)
            self.assertEqual(dup.notes_slide.notes_text_frame.text, 'Speaker cue: keep formatting\nSecond notes line')
            dup_runs = dup.notes_slide.notes_text_frame.paragraphs[0].runs
            self.assertTrue(dup_runs[0].font.bold)
            self.assertEqual(str(dup_runs[0].font.color.rgb), 'CC3300')
            self.assertTrue(dup_runs[1].font.italic)

            # Edit the copy and confirm source slide stays untouched.
            editor.change(lambda: setattr(dup.shapes.title, 'text', 'Copied Title'))
            editor.change(lambda: setattr(dup.placeholders[1], 'text', 'Copied Body'))
            editor.change(lambda: setattr(next(s for s in dup.shapes if s.name == 'Link Box'), 'text', 'Edited Box'))
            editor.change(lambda: setattr(next(s for s in dup.shapes if s.name == 'Link Box').click_action.hyperlink, 'address', 'https://example.com/edited'))
            editor.set_notes('Edited duplicate notes')
            editor.change(lambda: dup._element.set('show', '1'))
            editor.set_transition('Fade')
            editor.background_color('#442266')

            # Confirm source slide untouched.
            src = editor.deck.slides[1]
            self.assertEqual(src.shapes.title.text, 'Source Title')
            self.assertEqual(src.placeholders[1].text, 'Source Body')
            self.assertEqual(next(s for s in src.shapes if s.name == 'Link Box').text, 'Visit Example')
            self.assertEqual(
                next(s for s in src.shapes if s.name == 'Link Box').click_action.hyperlink.address,
                'https://example.com/shape',
            )
            self.assertEqual(src.notes_slide.notes_text_frame.text, 'Speaker cue: keep formatting\nSecond notes line')
            self.assertEqual(src._element.get('show'), '0')
            self.assertEqual(str(src.background.fill.fore_color.rgb), '1E2A3A')
            self.assertEqual(transition_settings(src)['kind'], 'Push')

            # Save and reopen (both Dazzle and python-pptx).
            editor._write(saved_path)
            reopened = Dazzle()
            reopened.open(saved_path)
            self.assertEqual(len(reopened.deck.slides), 4)
            self.assertEqual(
                [reopened.deck.slides[i].shapes.title.text for i in range(4)],
                ['Intro', 'Source Title', 'Copied Title', 'Outro'],
            )
            re_src = reopened.deck.slides[1]
            re_dup = reopened.deck.slides[2]
            self.assertEqual(re_src.shapes.title.text, 'Source Title')
            self.assertEqual(re_src._element.get('show'), '0')
            self.assertEqual(re_src.notes_slide.notes_text_frame.text, 'Speaker cue: keep formatting\nSecond notes line')
            self.assertEqual(re_dup.shapes.title.text, 'Copied Title')
            self.assertEqual(re_dup.placeholders[1].text, 'Copied Body')
            self.assertEqual(re_dup._element.get('show'), '1')
            self.assertEqual(str(re_dup.background.fill.fore_color.rgb), '442266')
            self.assertEqual(transition_settings(re_dup)['kind'], 'Fade')
            self.assertEqual(re_dup.notes_slide.notes_text_frame.text, 'Edited duplicate notes')
            self.assertEqual(
                next(s for s in re_dup.shapes if s.name == 'Generated Image').image.blob,
                png_data,
            )
            self.assertEqual(
                next(s for s in re_dup.shapes if s.name == 'Link Box').click_action.hyperlink.address,
                'https://example.com/edited',
            )
            self.assertEqual(
                next(s for s in re_dup.shapes if s.name == 'Linked Text').text_frame.paragraphs[0].runs[0].hyperlink.address,
                'https://example.org/docs?a=1&b=2',
            )
            self.assertEqual(
                [(s.shape_id, s.name) for s in re_dup.shapes],
                orig_shapes,
            )
            # Also verify every slide relationship in raw reopened Presentation.
            raw = Presentation(saved_path)
            self.assertEqual(len(raw.slides), 4)
            for slide in raw.slides:
                for node in slide._element.iter():
                    for key, val in node.attrib.items():
                        if key.startswith('{' + NS_R + '}'):
                            self.assertIn(val, slide.part.rels)

            # Undo back to before duplication (and redo back to duplicated state).
            editor.select(1)
            editor.add()  # ensure fresh history baseline is clear: test undo on a dedicated sequence
            editor.dirty = False
            editor.close()
            reopened.dirty = False
            reopened.close()

            # Dedicated undo/redo check immediately around duplicate_slide.
            u = Dazzle()
            u.open(source_path)
            u.select(1)
            u.duplicate_slide()
            self.assertEqual(len(u.deck.slides), 4)
            self.assertEqual(u.index, 2)
            self.assertEqual(u.list.currentRow(), 2)
            u.undo()
            self.assertEqual(len(u.deck.slides), 3)
            self.assertEqual(u.index, 1)
            self.assertEqual(u.list.currentRow(), 1)
            self.assertEqual([s.shapes.title.text for s in u.deck.slides], ['Intro', 'Source Title', 'Outro'])
            u.redo()
            self.assertEqual(len(u.deck.slides), 4)
            self.assertEqual(u.index, 2)
            self.assertEqual(u.list.currentRow(), 2)
            self.assertEqual([s.shapes.title.text for s in u.deck.slides], ['Intro', 'Source Title', 'Source Title', 'Outro'])
            u.dirty = False
            u.close()

    def test_background_image_and_morph_transition_preserved(self):
        bg_png = _png_bytes('#8844aa', 120, 68)
        with tempfile.TemporaryDirectory() as folder:
            bg_path = Path(folder) / 'bg.png'
            bg_path.write_bytes(bg_png)
            out_path = Path(folder) / 'bg_morph.pptx'

            editor = Dazzle()
            editor.background_image(bg_path)
            editor.set_transition('Morph objects')
            editor.duplicate_slide()

            self.assertEqual(len(editor.deck.slides), 2)
            self.assertEqual(editor.index, 1)
            self.assertEqual(transition_settings(editor.deck.slides[1])['kind'], 'Morph objects')
            # Ensure background image blip relationship is valid on the duplicated slide.
            pics = [s for s in editor.deck.slides[1].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE]
            self.assertEqual(len(pics), 1)
            self.assertEqual(pics[0].image.blob, bg_png)

            editor._write(out_path)
            reopened = Presentation(out_path)
            self.assertEqual(transition_settings(reopened.slides[1])['kind'], 'Morph objects')
            self.assertEqual(
                [s for s in reopened.slides[1].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE][0].image.blob,
                bg_png,
            )
            editor.dirty = False
            editor.close()

    def test_refuses_unsupported_relationships_before_mutation(self):
        def assert_refused(editor, expected_substring):
            before_xml = [s._element.xml for s in editor.deck.slides]
            before_index = editor.index
            before_hist = len(editor.history)
            before_future = len(editor.future)
            before_dirty = editor.dirty

            with self.assertRaises(ValueError) as ctx:
                editor.duplicate_slide()
            self.assertIn(expected_substring, str(ctx.exception).lower())
            self.assertEqual([s._element.xml for s in editor.deck.slides], before_xml)
            self.assertEqual(editor.index, before_index)
            self.assertEqual(len(editor.history), before_hist)
            self.assertEqual(len(editor.future), before_future)
            self.assertEqual(editor.dirty, before_dirty)

        # 2. Embedded media / video relationship
        e_media = Dazzle()
        e_media.deck.slides[0].part.relate_to('https://example.com/v.mp4', RT.VIDEO, is_external=True)
        assert_refused(e_media, 'video')
        e_media.dirty = False
        e_media.close()

        # 3. External linked image relationship
        e_linked = Dazzle()
        rid = e_linked.deck.slides[0].part.relate_to('https://example.com/pic.png', RT.IMAGE, is_external=True)
        self.assertTrue(rid)
        assert_refused(e_linked, 'image')
        e_linked.dirty = False
        e_linked.close()

        # 4. Internal slide link relationship (e.g., slide jump)
        e_jump = Dazzle()
        e_jump.add()
        e_jump.select(0)
        e_jump.deck.slides[0].part.relate_to(e_jump.deck.slides[1].part, RT.SLIDE, is_external=False)
        assert_refused(e_jump, 'slide link')
        e_jump.dirty = False
        e_jump.close()

        # 5. Custom/unknown relationship
        e_custom = Dazzle()
        e_custom.deck.slides[0].part.relate_to(
            'https://example.com/custom',
            'http://schemas.example.com/relationships/customPart',
            is_external=True,
        )
        assert_refused(e_custom, 'custompart')
        e_custom.dirty = False
        e_custom.close()

        # 6. Unsupported relationship on notes slide
        e_notes = Dazzle()
        e_notes.set_notes('Notes with unsupported rel')
        e_notes.deck.slides[0].notes_slide.part.relate_to(
            'https://example.com/notes-custom',
            'http://schemas.example.com/relationships/customNotes',
            is_external=True,
        )
        assert_refused(e_notes, 'notes slide')
        e_notes.dirty = False
        e_notes.close()

        # 7. Missing/dangling relationship reference in XML
        e_missing = Dazzle()
        dangling = etree.SubElement(e_missing.deck.slides[0]._element.cSld.spTree, '{' + NS_A + '}hlinkClick')
        dangling.set('{' + NS_R + '}id', 'rId999')
        assert_refused(e_missing, 'missing relationship')
        e_missing.dirty = False
        e_missing.close()

        # 8. Menu action refusal reports warning and leaves deck unchanged
        e_ui = Dazzle()
        e_ui.deck.slides[0].part.relate_to(
            'https://example.com/embedded', RT.OLE_OBJECT, is_external=True,
        )
        before_count = len(e_ui.deck.slides)
        with patch.object(QMessageBox, 'warning') as warn:
            _slide_action(e_ui, 'Duplicate slide').trigger()
        warn.assert_called_once()
        self.assertIn('ole object', warn.call_args.args[2].lower())
        self.assertEqual(len(e_ui.deck.slides), before_count)
        e_ui.dirty = False
        e_ui.close()


if __name__ == '__main__':
    unittest.main()
