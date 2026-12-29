"""Local Fountain writing workspace with live screenplay preview."""

from __future__ import annotations

import os
import re
import time
import json
import difflib
import html
import io
import csv
import base64
import uuid
import math
from itertools import combinations
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QSettings, Qt, QTimer, QSize, Signal, QStringListModel, QEvent
from PySide6.QtGui import QAction, QColor, QFont, QImage, QKeySequence, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextFormat, QPixmap, QPen, QBrush, QPainter
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTextBrowser, QVBoxLayout, QWidget, QToolBar, QAbstractItemView, QCompleter, QTextEdit, QGraphicsScene, QGraphicsView, QTableWidget, QTableWidgetItem, QCheckBox,
    QDateEdit, QScrollArea, QSpinBox,
)

from screenplay import SCENE, TITLE_KEYS, export_script, from_fdx, merge_fdx, parse_fountain, to_html, to_pdf, to_fdx
from shooting_schedule import assign_scenes
from ui import action as icon_action, icon_button, editor_theme, refresh_icons


def _cast_name(cue):
    return re.sub(r"(?:\s+\((?:V\.?O\.?|O\.?S\.?|O\.?C\.?|CONT['’]?D)\))+$", '',
                  cue, flags=re.IGNORECASE).strip().upper()


def production_scenes(source, mode='Screenplay'):
    _, elements = parse_fountain(source,mode)
    scenes = []
    for element in elements:
        if element.kind == 'scene':
            scenes.append(dict(line=element.line, heading=element.text, cast=set(), schedule={}, schedule_line=None))
        elif scenes and element.kind == 'character':
            name = _cast_name(element.text)
            if name:
                scenes[-1]['cast'].add(name)
        elif scenes and element.kind == 'note' and element.text.startswith('Schedule: '):
            try:
                value = json.loads(element.text[10:])
                if isinstance(value, dict):
                    scenes[-1]['schedule'] = value
                    scenes[-1]['schedule_line'] = element.line
            except ValueError:
                pass
    for scene in scenes:
        scene['speaking_cast'] = scene['cast'].copy()
        extra = scene['schedule'].get('Additional cast', '')
        if isinstance(extra, str):
            scene['cast'].update(name.strip().upper() for name in extra.split(',') if name.strip())
    return scenes


def relationship_graph(scenes):
    return Counter(pair for scene in scenes for pair in combinations(sorted(scene['cast']), 2))


class RelationshipView(QGraphicsView):
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fitInView(self.scene().itemsBoundingRect().adjusted(-30,-30,30,30),Qt.KeepAspectRatio)


class FountainHighlighter(QSyntaxHighlighter):
    def highlightBlock(self, text: str):
        stripped = text.strip()
        color = None
        if SCENE.match(stripped) or stripped.startswith(".") and not stripped.startswith(".."):
            color = "#ffdd22"
        elif stripped.startswith("#"):
            color = "#f4d675"
        elif stripped.startswith("=") or stripped.startswith("[["):
            color = "#aaa99f"
        elif stripped.startswith("@") or stripped.isupper() and len(stripped) < 40:
            color = "#ffeb8a"
        elif stripped.startswith(">") or stripped.endswith("TO:"):
            color = "#e4b94f"
        if color:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            fmt.setFontWeight(QFont.Bold)
            self.setFormat(0, len(text), fmt)


class ScriptEditor(QPlainTextEdit):
    completion_requested = Signal()
    entered = Signal(str)
    completion_chosen = Signal(str, bool)
    def __init__(self):
        super().__init__()
        self.locked_prefix = ""
        self.forward_only = False
        self.last_valid_text = ''
        self.setAccessibleName('Screenplay draft editor')
        self.setAccessibleDescription('Editable script text. Focus this field to type or dictate using Wispr Flow.')

    def eventFilter(self, watched, event):
        completer=getattr(self,'completer',None)
        if completer and watched is completer.popup() and event.type()==QEvent.KeyPress and event.key() in (Qt.Key_Return,Qt.Key_Enter,Qt.Key_Tab):
            index=completer.popup().currentIndex()
            name=index.data() if index.isValid() else completer.currentCompletion()
            if name:
                completer.popup().hide(); self.completion_chosen.emit(name,event.key()!=Qt.Key_Tab); return True
        return super().eventFilter(watched,event)

    def insertFromMimeData(self, source):
        if self.forward_only and self.textCursor().selectionStart() < len(self.locked_prefix):
            cursor = self.textCursor()
            cursor.movePosition(QTextCursor.End)
            self.setTextCursor(cursor)
        super().insertFromMimeData(source)

    def keyPressEvent(self, event):
        completer = getattr(self, 'completer', None)
        if completer is not None and completer.popup().isVisible() and event.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab):
            event.ignore()
            return
        if self.forward_only:
            cursor = self.textCursor()
            if event.key() == Qt.Key_Backspace and not cursor.hasSelection() and cursor.position() <= len(self.locked_prefix):
                return
            if (cursor.selectionStart() < len(self.locked_prefix) or
                    cursor.position() < len(self.locked_prefix) or
                    event.matches(QKeySequence.Undo) or event.matches(QKeySequence.Redo)):
                cursor.movePosition(QTextCursor.End)
                self.setTextCursor(cursor)
                if event.key() in {Qt.Key_Backspace, Qt.Key_Delete} or event.matches(QKeySequence.Undo) or event.matches(QKeySequence.Redo):
                    return
        if event.key() == Qt.Key_Space and event.modifiers() == Qt.ControlModifier:
            self.completion_requested.emit()
            return
        previous = self.textCursor().block().text()
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.entered.emit(previous)


class ScreenwriterWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Writer's Drafts · Drunk Peanuts")
        self.resize(1320, 830)
        self.path: Path | None = None
        self.original_fdx: bytes | None = None
        self.imported_fountain: str | None = None
        self.settings = QSettings("Local File Converter", "Screenwriter")
        drafts = Path.home() / '.local-file-converter'
        drafts.mkdir(parents=True, exist_ok=True)
        self.autosave = drafts / f'screenwriter-autosave-{uuid.uuid4().hex}.fountain'
        self.deadline = 0.0
        self._building = False
        self._autosave_ok = False
        self._last_backup = 0.0
        self.mode = 'Screenplay'
        self.include_title = True
        self.page_numbers = True
        self.page_lines = {}
        self.element_lines = {}
        self.super_mode = False
        self.word_locks = []
        self._build()
        self._theme()
        QApplication.instance().styleHints().colorSchemeChanged.connect(self._theme)
        self.refresh = QTimer(self)
        self.refresh.setSingleShot(True)
        self.refresh.setInterval(450)
        self.refresh.timeout.connect(self._refresh)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(1200)
        self.autosave_timer.timeout.connect(self._autosave)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.clock.start(1000)
        self._new_text()
        self.autosave_timer.stop()
        candidates = sorted(drafts.glob('screenwriter-autosave*.fountain'),key=lambda path:path.stat().st_mtime,reverse=True)
        existing = next((path for path in candidates if path.stat().st_size),None)
        if existing is not None:
            if QMessageBox.question(self, "Recover script", "Recover the last locally autosaved draft?") == QMessageBox.Yes:
                metadata=existing.with_suffix('.json')
                if metadata.is_file():
                    try:
                        state=json.loads(metadata.read_text(encoding='utf-8'))
                        if state.get('mode') in ('Screenplay','Theatre','General'): self.mode=state['mode']
                        self.page_numbers=bool(state.get('page_numbers',True)); self.include_title=bool(state.get('include_title',True))
                        self.original_fdx, self.imported_fountain = self._project_fdx(state)
                    except (OSError,ValueError,AttributeError): pass
                self.editor.setPlainText(existing.read_text(encoding="utf-8"))
                self.editor.document().setModified(True)
                self._atomic_write(self.autosave,self.editor.toPlainText())
                self._backup(self.editor.toPlainText())
                existing.unlink(missing_ok=True)
                metadata.unlink(missing_ok=True)
        deadline = float(self.settings.value("forward_deadline", 0))
        if deadline > time.time():
            self.deadline = deadline
            self.editor.forward_only = True
            self.super_mode = self.settings.value('forward_super',False,type=bool)
            self.editor.locked_prefix = self.editor.toPlainText()
            self.editor.last_valid_text = self.editor.toPlainText()
            self.editor.setUndoRedoEnabled(False)
            self._tick()
        self._refresh()

    def _theme(self, *_):
        self.setStyleSheet(editor_theme())
        refresh_icons(self)

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        toolbar = QToolBar("Writing", self)
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(Qt.ToolButtonIconOnly)
        toolbar.setIconSize(QSize(18, 18))
        self.addToolBar(toolbar)
        for label, callback in (("New", self._new), ("Open", self._open), ("Save", self._save),
                                ("Export", self._export), ("Title page", self._title_page),
                                ("Find", self._find), ("Beat map", self._beat_map),
                                ("Writing mode", self._writing_mode), ("Scene cards", self._scene_cards),
                                ("Characters", self._characters), ("Revisions", self._revisions),
                                ("Project JSON", self._project_json), ("Production breakdown", self._breakdown), ("Storyboard", self._storyboard), ("Shooting schedule", self._shooting_schedule), ("Page settings", self._page_settings)):
            item = icon_action(toolbar, label, callback)
            item.setShortcut(QKeySequence())  # Existing writing shortcuts below own these keys.
        self.forward = QPushButton("Forward writing")
        icon_button(self.forward, "Forward writing", "timer")
        self.forward.clicked.connect(self._forward_menu)
        toolbar.addWidget(self.forward)

        self.addToolBarBreak()
        second = QToolBar("Formatting", self)
        second.setMovable(False)
        second.setToolButtonStyle(Qt.ToolButtonIconOnly)
        second.setIconSize(QSize(18, 18))
        self.addToolBar(second)
        second.addWidget(QLabel("Element"))
        self.element = QComboBox()
        self.element.addItems(["Scene Heading", "Action", "Character", "Dialogue", "Parenthetical", "Transition", "Shot", "General Text"])
        self.element.activated.connect(self._apply_element)
        second.addWidget(self.element)
        for label, marker in (("B", "**"), ("I", "*"), ("U", "_")):
            button = QPushButton(label)
            icon_button(button, {"B": "Bold", "I": "Italic", "U": "Underline"}[label], {"B": "bold", "I": "italic", "U": "underline"}[label])
            button.clicked.connect(lambda _=False, value=marker: self._emphasize(value))
            second.addWidget(button)
        self.element.setToolTip("Tab: cycle elements · Ctrl+1–8: choose · Ctrl+D: dual speech")

        splitter = QSplitter(Qt.Horizontal)
        self.scenes = QListWidget()
        self.scenes.setMinimumWidth(190)
        self.scenes.itemClicked.connect(self._jump)
        splitter.addWidget(self.scenes)
        self.editor = ScriptEditor()
        self.editor.completion_requested.connect(self._completion)
        self.editor.completion_chosen.connect(self._accept_completion)
        self.editor.entered.connect(self._enter_element)
        self.editor.textChanged.connect(self._suggest_completion)
        self.editor.setFont(QFont("Courier New", 12))
        self.editor.setTabStopDistance(32)
        self.editor.textChanged.connect(self._changed)
        self.editor.cursorPositionChanged.connect(self._cursor_changed)
        self.editor.setPlaceholderText("INT. LOCATION - DAY\n\nWrite your scene here…")
        FountainHighlighter(self.editor.document())
        splitter.addWidget(self.editor)
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(False)
        splitter.addWidget(self.preview)
        splitter.setSizes([210, 540, 570])
        layout.addWidget(splitter, 1)
        self.status = QLabel("Local draft")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        for key, callback in (("Ctrl+N", self._new), ("Ctrl+O", self._open), ("Ctrl+S", self._save),
                              ("Ctrl+Shift+S", self._export), ("Ctrl+F", self._find),
                              ("Ctrl+D", self._dual), ("Ctrl+K", self._character_picker),
                              ("Ctrl+B", lambda: self._emphasize("**")),
                              ("Ctrl+I", lambda: self._emphasize("*")),
                              ("Ctrl+U", lambda: self._emphasize("_"))):
            action = QAction(self)
            action.setShortcut(key)
            action.triggered.connect(callback)
            self.addAction(action)
        for index in range(8):
            action = QAction(self)
            action.setShortcut(f"Ctrl+{index + 1}")
            action.triggered.connect(lambda _=False, value=index: self._apply_element(value))
            self.addAction(action)
        tab = QAction(self)
        tab.setShortcut("Tab")
        tab.triggered.connect(lambda: self._apply_element((self.element.currentIndex() + 1) % 8))
        self.addAction(tab)
        backtab = QAction(self)
        backtab.setShortcut("Shift+Tab")
        backtab.triggered.connect(lambda: self._apply_element((self.element.currentIndex() - 1) % 8))
        self.addAction(backtab)

    def _new_text(self):
        heading = 'ACT I\n\nSCENE 1' if self.mode == 'Theatre' else 'INT. LOCATION - DAY'
        self.editor.setPlainText('' if self.mode == 'General' else 'Title: Untitled\nCredit: Written by\nAuthor: \n\n'+heading+'\n\n')
        self.editor.document().setModified(False)

    def _new(self):
        if self.editor.forward_only: return
        if self.editor.document().isModified() and not self._ask_save():
            return
        modes = ['Screenplay','Theatre','General']
        mode, ok = QInputDialog.getItem(self,'New draft','Writing mode',modes,modes.index(self.mode),False)
        if not ok: return
        self.mode = mode; self.include_title = True; self.page_numbers = True
        self.path = None
        self.original_fdx = None
        self.imported_fountain = None
        self._new_text()
        self.autosave_timer.stop()
        self.autosave.unlink(missing_ok=True)
        self.autosave.with_suffix('.json').unlink(missing_ok=True)

    def _ask_save(self) -> bool:
        answer = QMessageBox.question(self, "Unsaved changes", "Save this draft before continuing?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if answer == QMessageBox.Cancel:
            return False
        if answer == QMessageBox.Save:
            return self._save()
        return True

    def _open(self, path=None):
        if self.editor.forward_only: return
        if self.editor.document().isModified() and not self._ask_save():
            return
        filename = str(path) if path else QFileDialog.getOpenFileName(self, "Open script", "", "Scripts (*.json *.fountain *.fdx *.txt *.md);;All files (*)")[0]
        if not filename:
            return
        try:
            path = Path(filename)
            if path.suffix.lower() == '.json':
                self._load_project(path); return
            is_fdx = path.suffix.lower() == ".fdx"
            original = path.read_bytes() if is_fdx else None
            content = original.decode("utf-8-sig") if original is not None else path.read_text(encoding="utf-8-sig")
            fountain = from_fdx(content) if is_fdx else content
            self.mode = 'Screenplay'; self.include_title = True; self.page_numbers = True
            self.editor.setPlainText(fountain)
            self.original_fdx = original
            self.imported_fountain = fountain if is_fdx else None
            self.path = path if path.suffix.lower() == ".fountain" else None
            self.editor.document().setModified(False)
            self.autosave_timer.stop()
            self.autosave.unlink(missing_ok=True)
            self.autosave.with_suffix('.json').unlink(missing_ok=True)
        except Exception as error:
            QMessageBox.warning(self, "Cannot open script", str(error))

    def _save(self) -> bool:
        path = self.path
        if path is None:
            filename, selected = QFileDialog.getSaveFileName(self, "Save script", "Untitled.json", "Writer project (*.json);;Fountain (*.fountain)")
            if not filename:
                return False
            path = Path(filename).with_suffix('.json' if selected.startswith('Writer') or Path(filename).suffix.lower()=='.json' else '.fountain')
            if path.exists() and QMessageBox.question(self, "Replace file?", f"Replace {path.name}?") != QMessageBox.Yes:
                return False
        try:
            if path.exists() and path.suffix.lower() != '.json':
                self._backup(path.read_text(encoding='utf-8-sig'), path)
            self._atomic_write(path, self._project_text() if path.suffix.lower()=='.json' else self.editor.toPlainText())
            self.path = path
            self.editor.document().setModified(False)
            self.status.setText(f"Saved locally: {path}")
            return True
        except Exception as error:
            QMessageBox.warning(self, "Cannot save", str(error))
            return False

    @staticmethod
    def _atomic_write(path: Path, text: str):
        pending = path.with_name(path.name + ".writing")
        pending.write_text(text, encoding="utf-8")
        os.replace(pending, path)

    def _export(self):
        filename, selected = QFileDialog.getSaveFileName(
            self, "Export screenplay", str((self.path or Path("Untitled.fountain")).with_suffix(".pdf")),
            "PDF (*.pdf);;Fountain (*.fountain);;Final Draft (*.fdx);;Plain text (*.txt);;HTML (*.html);;Markdown (*.md)")
        if not filename:
            return
        suffix = {"PDF": ".pdf", "Fountain": ".fountain", "Final Draft": ".fdx",
                  "Plain text": ".txt", "HTML": ".html", "Markdown": ".md"}
        target = Path(filename).with_suffix(next(value for key, value in suffix.items() if selected.startswith(key)))
        try:
            if target.suffix.lower() == '.pdf':
                if target.exists(): raise FileExistsError(f'Output already exists: {target.name}')
                to_pdf(self.editor.toPlainText(), target, self.original_fdx if self.mode=='Screenplay' else None, mode=self.mode,page_numbers=self.page_numbers,include_title=self.include_title)
            elif self.mode != 'General' and target.suffix.lower() == '.html':
                if target.exists(): raise FileExistsError(f'Output already exists: {target.name}')
                self._atomic_write(target,to_html(self.editor.toPlainText(),self.mode,self.include_title))
            elif self.mode == 'General' and target.suffix.lower() in ('.txt','.html'):
                if target.exists(): raise FileExistsError(f'Output already exists: {target.name}')
                content = self.editor.toPlainText()
                self._atomic_write(target, content if target.suffix.lower()=='.txt' else '<html><meta charset="utf-8"><pre style="white-space:pre-wrap">'+html.escape(content)+'</pre></html>')
            elif target.suffix.lower() == '.fdx' and (self.original_fdx is None or self.mode != 'Screenplay' or not self.include_title):
                if target.exists(): raise FileExistsError(f'Output already exists: {target.name}')
                self._atomic_write(target,to_fdx(self.editor.toPlainText(),self.mode,self.include_title))
            elif target.suffix.lower() == ".fdx" and self.original_fdx is not None:
                if target.exists():
                    raise FileExistsError(f"Output already exists: {target.name}")
                current = self.editor.toPlainText()
                if current == self.imported_fountain:
                    data = self.original_fdx
                else:
                    try:
                        data = merge_fdx(self.original_fdx, self.imported_fountain, current)
                    except ValueError as error:
                        choice = QMessageBox.question(
                            self, "FDX metadata", f"{error}\n\nExport a new FDX without the original metadata?",
                            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                        if choice != QMessageBox.Yes:
                            return
                        data = None
                if data is None:
                    export_script(current, target)
                else:
                    target.write_bytes(data)
            else:
                export_script(self.editor.toPlainText(), target,
                              self.original_fdx if target.suffix.lower() == ".pdf" else None)
            self.status.setText(f"Exported locally: {target}")
        except Exception as error:
            QMessageBox.warning(self, "Cannot export", str(error))

    def _title_page(self):
        if self.editor.forward_only: return
        title, _ = parse_fountain(self.editor.toPlainText(), self.mode)
        dialog = QDialog(self)
        dialog.setWindowTitle("Title page")
        layout = QFormLayout(dialog)
        fields = {}
        for key in ("title", "credit", "author", "source", "contact", "draft date"):
            field = QLineEdit(title.get(key, ""))
            layout.addRow(key.title(), field)
            fields[key] = field
        done = QPushButton("Apply")
        done.clicked.connect(dialog.accept)
        layout.addRow(done)
        if dialog.exec() != QDialog.Accepted:
            return
        lines = self.editor.toPlainText().splitlines()
        while lines and (match := re.match(r"^([A-Za-z ]+):", lines[0])) and match.group(1).lower() in TITLE_KEYS:
            lines.pop(0)
        while lines and not lines[0].strip():
            lines.pop(0)
        header = [f"{key.title()}: {field.text()}" for key, field in fields.items() if field.text().strip()]
        self.editor.setPlainText("\n".join(header + [""] + lines).rstrip() + "\n")

    def _page_settings(self):
        dialog=QDialog(self); dialog.setWindowTitle('Page settings'); layout=QVBoxLayout(dialog)
        title=QCheckBox('Include title page in print and export'); title.setChecked(self.include_title); layout.addWidget(title)
        numbers=QCheckBox('Show screenplay page numbers'); numbers.setChecked(self.page_numbers); layout.addWidget(numbers)
        instructions = QLabel('Enter === on a separate line to force a page break.')
        layout.addWidget(instructions)
        preview = QPushButton('Preview printed pages…')
        preview.clicked.connect(lambda: self._print_preview(numbers.isChecked(), title.isChecked()))
        layout.addWidget(preview)
        apply=QPushButton('Apply'); apply.clicked.connect(dialog.accept); layout.addWidget(apply)
        if dialog.exec()==QDialog.Accepted:
            self.include_title=title.isChecked(); self.page_numbers=numbers.isChecked(); self.editor.document().setModified(True); self._refresh()

    def _print_preview(self, numbers, title):
        from pypdfium2 import PdfDocument

        dialog = QDialog(self)
        dialog.setWindowTitle('Writer · Print preview')
        dialog.resize(810, 780)
        output = io.BytesIO()
        to_pdf(self.editor.toPlainText(), output, self.original_fdx if self.mode == 'Screenplay' else None,
               mode=self.mode, page_numbers=numbers, include_title=title)
        with PdfDocument(output.getvalue()) as document:
            if not len(document):
                QMessageBox.information(dialog, 'Print preview', 'Add script text to preview a printed page.')
                return
            page_number = QSpinBox()
            page_number.setPrefix('Page ')
            page_number.setRange(1, len(document))
            page_number.setSuffix(f' of {len(document)}')
            paper = QLabel()
            paper.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
            scroll = QScrollArea()
            scroll.setWidget(paper)
            scroll.setWidgetResizable(True)
            layout = QVBoxLayout(dialog)
            layout.addWidget(page_number)
            layout.addWidget(scroll)

            def show_page(number):
                page = document[number - 1]
                bitmap = page.render(scale=1.2)
                try:
                    image = bitmap.to_pil().convert('RGBA')
                    rendered = QImage(image.tobytes(), image.width, image.height, QImage.Format_RGBA8888)
                    paper.setPixmap(QPixmap.fromImage(rendered))
                    scroll.verticalScrollBar().setValue(0)
                finally:
                    bitmap.close()
                    page.close()

            page_number.valueChanged.connect(show_page)
            show_page(1)
            dialog.exec()

    def _beat_map(self):
        if self.editor.forward_only: return
        dialog = QDialog(self)
        dialog.setWindowTitle("Beat map")
        dialog.resize(440, 520)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Use # for sections and = for scene beats. Both stay out of the PDF."))
        beats = QListWidget()
        _, elements = parse_fountain(self.editor.toPlainText(), self.mode)
        for element in elements:
            if element.kind in {"section", "synopsis", "scene"}:
                item = QListWidgetItem(f"{element.kind.title()}: {element.text}")
                item.setData(Qt.UserRole, element.line)
                beats.addItem(item)
        beats.itemDoubleClicked.connect(lambda item: (self._jump(item), dialog.accept()))
        layout.addWidget(beats)
        for label, prefix in (("Add section", "# "), ("Add beat", "= ")):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, value=prefix: (dialog.accept(), self.editor.insertPlainText("\n" + value)))
            layout.addWidget(button)
        dialog.exec()

    def _find(self):
        term, ok = QInputDialog.getText(self, "Find text", "Find:")
        if ok and term and not self.editor.find(term):
            cursor = self.editor.textCursor()
            cursor.movePosition(QTextCursor.Start)
            self.editor.setTextCursor(cursor)
            if not self.editor.find(term):
                QMessageBox.information(self, "Find text", "No match.")

    def _line(self) -> tuple[QTextCursor, str]:
        cursor = self.editor.textCursor()
        cursor.select(QTextCursor.BlockUnderCursor)
        block = self.editor.textCursor().block()
        cursor.setPosition(block.position())
        cursor.setPosition(block.position()+block.length()-1,QTextCursor.KeepAnchor)
        return cursor, cursor.selectedText()

    def _apply_element(self, index: int):
        if self.editor.forward_only:
            return
        self.element.setCurrentIndex(index)
        cursor = self.editor.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        first = self.editor.document().findBlock(start)
        last = self.editor.document().findBlock(max(start, end - 1))
        cursor.setPosition(first.position())
        cursor.setPosition(last.position() + len(last.text()), QTextCursor.KeepAnchor)
        lines = cursor.selectedText().split('\u2029')
        cursor.insertText('\n'.join(self._format_line(index, line) for line in lines))
        self.editor.setTextCursor(cursor)

    def _format_line(self, index, line):
        text = re.sub(r"\s*\[\[DP element: \w+\]\]$", "", line.strip()).lstrip("@.!>")
        if index == 0:
            text = text.upper() if text else "INT. LOCATION - DAY"
            if not SCENE.match(text):
                text = "." + text
        elif index == 1:
            text = "!" + text
        elif index == 2:
            text = "@" + (text.upper() or "CHARACTER")
        elif index == 3:
            text += " [[DP element: dialogue]]"
        elif index == 4:
            text = text if text.startswith("(") else f"({text})"
            text += " [[DP element: parenthetical]]"
        elif index == 5:
            text = ">" + (text.upper() or "CUT TO:")
        elif index == 6:
            text = (text.upper() or "ANGLE ON") + " [[DP element: shot]]"
        elif index == 7:
            text += " [[DP element: general]]"
        return text

    def _emphasize(self, marker: str):
        if self.editor.forward_only:
            return
        cursor = self.editor.textCursor()
        text = cursor.selectedText()
        cursor.insertText(marker + text + marker)
        if not text:
            cursor.movePosition(QTextCursor.Left, QTextCursor.MoveAnchor, len(marker))
            self.editor.setTextCursor(cursor)

    def _dual(self):
        if self.editor.forward_only: return
        cursor, line = self._line()
        _, elements=parse_fountain(self.editor.toPlainText(),self.mode)
        if any(e.line==cursor.blockNumber() and e.kind=='character' for e in elements) and not line.rstrip().endswith("^"):
            cursor.insertText(line.rstrip() + " ^")

    def _character_picker(self):
        _, elements = parse_fountain(self.editor.toPlainText(), self.mode)
        names = [name for name, _ in Counter(element.text for element in elements if element.kind == "character").most_common()]
        if not names:
            return
        choice, ok = QInputDialog.getItem(self, "Characters", "Insert character:", names, 0, False)
        if ok:
            self.editor.insertPlainText("\n@" + choice + "\n")

    def _completion(self):
        cursor, line = self._line()
        _, elements = parse_fountain(self.editor.toPlainText(), self.mode)
        scene = bool(SCENE.match(line.strip()))
        kind = 'scene' if scene else 'character'
        prefix = line.strip().lstrip('@').casefold()
        choices = [name for name, _ in Counter(e.text for e in elements if e.kind == kind).most_common()
                   if name.casefold().startswith(prefix)]
        if choices:
            value, ok = QInputDialog.getItem(self, 'Autocomplete', 'Choose suggestion', choices, 0, False)
            if ok and not self.editor.forward_only:
                cursor.insertText(value if scene else '@' + value)

    def _suggest_completion(self):
        if self.editor.forward_only or self.mode == 'General' or not self.editor.isVisible() or not self.editor.hasFocus(): return
        cursor, line = self._line()
        prefix = line.strip()
        if not prefix.startswith('@') and not SCENE.match(prefix):
            if hasattr(self.editor,'completer'): self.editor.completer.popup().hide()
            return
        kind = 'character' if prefix.startswith('@') else 'scene'
        prefix = prefix.lstrip('@')
        _, elements = parse_fountain(self.editor.toPlainText()[:150000], self.mode)
        choices = [name for name, _ in Counter(e.text for e in elements if e.kind == kind and e.line != cursor.blockNumber()).most_common() if name.casefold().startswith(prefix.casefold())]
        if choices:
            if not hasattr(self.editor,'completer'):
                completer = QCompleter(self.editor)
                completer.setWidget(self.editor); completer.setCaseSensitivity(Qt.CaseInsensitive)
                completer.setModel(QStringListModel(completer)); completer.activated[str].connect(self._accept_completion)
                completer.popup().installEventFilter(self.editor)
                self.editor.completer = completer
            self.editor.completer.model().setStringList(choices)
            self.editor.completer.setCompletionPrefix(prefix)
            rect = self.editor.cursorRect(); rect.setWidth(280)
            self.editor.completer.complete(rect)
        elif hasattr(self.editor,'completer'):
            self.editor.completer.popup().hide()

    def _accept_completion(self, name, enter=False):
        cursor, line = self._line()
        character=line.lstrip().startswith('@')
        cursor.insertText(('@' + name if character else name)+ ('\n' if enter else ''))
        self.editor.setTextCursor(cursor)
        if enter: self.element.setCurrentIndex(3 if character else 1)

    def _enter_element(self, previous):
        if self.mode == 'General' or self.editor.forward_only: return
        value = previous.strip()
        current = self.element.currentIndex()
        if SCENE.match(value) or value.startswith('.') or (self.mode == 'Theatre' and re.match(r'^(ACT|SCENE)\b', value, re.I)):
            self.element.setCurrentIndex(1)
        elif value.startswith('@') or (value.isupper() and 0 < len(value) <= 40 and not value.endswith('TO:')):
            self.element.setCurrentIndex(3)
        elif not value and current == 1:
            self.element.setCurrentIndex(2)
            self.editor.insertPlainText('@')
        elif not value and current == 3:
            self.element.setCurrentIndex(1)

    def _writing_mode(self):
        if self.editor.forward_only: return
        modes=['Screenplay','Theatre','General']
        mode, ok = QInputDialog.getItem(self, 'Writing mode', 'Choose format', modes, modes.index(self.mode), False)
        if ok:
            self.mode = mode
            self.editor.document().setModified(True)
            self._refresh()

    def _scene_cards(self):
        if self.editor.forward_only: return
        text = self.editor.toPlainText()
        lines = text.splitlines(keepends=True)
        _, elements = parse_fountain(text, self.mode)
        scenes = [e for e in elements if e.kind == 'scene']
        if not scenes: return
        starts = [e.line for e in scenes] + [len(lines)]
        dialog = QDialog(self); dialog.setWindowTitle('Scene cards'); dialog.resize(580, 480)
        layout = QVBoxLayout(dialog); cards = QListWidget()
        cards.setDragDropMode(QAbstractItemView.InternalMove)
        for i, scene in enumerate(scenes):
            item = QListWidgetItem(scene.text); item.setData(Qt.UserRole, i); cards.addItem(item)
        layout.addWidget(QLabel('Drag scenes to reorder. Scene text moves with each card.'))
        layout.addWidget(cards)
        apply = QPushButton('Apply order'); apply.clicked.connect(dialog.accept); layout.addWidget(apply)
        if dialog.exec() == QDialog.Accepted:
            order = [cards.item(i).data(Qt.UserRole) for i in range(cards.count())]
            blocks = [''.join(lines[starts[i]:starts[i + 1]]).rstrip('\n') for i in order]
            cursor = self.editor.textCursor(); cursor.select(QTextCursor.Document)
            cursor.insertText(''.join(lines[:starts[0]]) + '\n\n'.join(blocks) + '\n')

    def _characters(self):
        source = self.editor.toPlainText()
        _, elements = parse_fountain(source, self.mode)
        scenes = production_scenes(source, self.mode)
        names = Counter(_cast_name(e.text) for e in elements if e.kind == 'character' and _cast_name(e.text))
        for scene in scenes:
            for name in sorted(scene['cast']):
                names.setdefault(name, 0)
        if not names: return
        dialog = QDialog(self); dialog.setWindowTitle('Character profiles & relationships'); dialog.resize(600, 460)
        layout = QVBoxLayout(dialog)
        person = QComboBox(); person.addItems([name for name, _ in names.most_common()]); layout.addWidget(person)
        relationships = QLabel(); relationships.setWordWrap(True); layout.addWidget(relationships)
        graph = QGraphicsScene(dialog)
        view = RelationshipView(graph); view.setRenderHint(QPainter.Antialiasing); view.setMinimumHeight(240); layout.addWidget(view)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        edges = relationship_graph(scenes)
        links={}
        for element in elements:
            if element.kind=='note' and element.text.startswith('Relationship: '):
                try:
                    left,right,label=json.loads(element.text[14:])
                    if left in names and right in names: links[tuple(sorted((left,right)))]=label
                except (ValueError,TypeError): pass
        positions = {name: (180 * math.cos(i * math.tau / len(names)), 180 * math.sin(i * math.tau / len(names))) for i, name in enumerate(names)}
        def draw_graph():
            graph.clear()
            for left, right in edges.keys() | links.keys():
                count=edges[left,right]
                x, y = positions[left]; xx, yy = positions[right]
                pen = QPen(QColor('#d3b956' if person.currentText() in (left,right) else '#62636c')); pen.setWidth(max(1,min(6, count)))
                edge = graph.addLine(x,y,xx,yy,pen); edge.setToolTip(f'{left} & {right}: {count} shared scenes · {links.get((left,right), "")}')
                if (left,right) in links:
                    label=graph.addSimpleText(links[left,right]); label.setBrush(QBrush(QColor('#ffdd22'))); label.setPos((x+xx)/2,(y+yy)/2)
            for name, (x,y) in positions.items():
                node = graph.addEllipse(x-12,y-12,24,24,QPen(QColor('#ffdd22')),QBrush(QColor('#ffdd22' if name == person.currentText() else '#35373d')))
                node.setToolTip(name); label = graph.addSimpleText(name); label.setBrush(QBrush(QColor('#eaeaea'))); label.setPos(x+15,y-10)
            view.fitInView(graph.itemsBoundingRect().adjusted(-15,-15,15,15),Qt.KeepAspectRatio)
        cast_by_scene = []
        for element in elements:
            if element.kind == 'scene': cast_by_scene.append(set())
            elif element.kind == 'character' and cast_by_scene: cast_by_scene[-1].add(element.text)
        profile = QPlainTextEdit(); profile.setPlaceholderText('Character description, motivation and relationships'); layout.addWidget(profile)
        def load():
            prefix = '[[Character: ' + person.currentText() + ' | '
            profile.setPlainText(next((line[len(prefix):-2] for line in self.editor.toPlainText().splitlines() if line.startswith(prefix) and line.endswith(']]')), ''))
            name = person.currentText()
            related = Counter(other for cast in cast_by_scene if name in cast for other in cast if other != name)
            relationships.setText('Shared scenes: ' + (', '.join(f'{other} ({count})' for other, count in related.most_common()) or 'None'))
            draw_graph()
        person.currentIndexChanged.connect(load); load()
        relation=QPushButton('Add or edit relationship')
        def edit_relation():
            if self.editor.forward_only: return
            name=person.currentText(); others=[other for other in names if other!=name]
            if not others: return
            other,ok=QInputDialog.getItem(dialog,'Relationship','Character',others,0,False)
            if not ok: return
            pair=tuple(sorted((name,other))); label,ok=QInputDialog.getText(dialog,'Relationship','Relationship label (empty removes)',text=links.get(pair,''))
            if not ok: return
            lines=self.editor.toPlainText().split('\n')
            for index in reversed(range(len(lines))):
                if lines[index].startswith('[[Relationship: ') and lines[index].endswith(']]'):
                    try:
                        if tuple(json.loads(lines[index][16:-2])[:2])==pair: lines.pop(index)
                    except (TypeError,ValueError): pass
            if label:
                lines.extend(['','[[Relationship: '+json.dumps([*pair,label],ensure_ascii=False)+']]'])
                links[pair]=label
            else: links.pop(pair,None)
            cursor=self.editor.textCursor();cursor.select(QTextCursor.Document);cursor.insertText('\n'.join(lines)); draw_graph()
        relation.clicked.connect(edit_relation); layout.addWidget(relation)
        def save():
            if self.editor.forward_only: return
            prefix = '[[Character: ' + person.currentText() + ' | '
            lines = [line for line in self.editor.toPlainText().splitlines() if not line.startswith(prefix)]
            lines.extend(['', prefix + profile.toPlainText().replace('\n', ' / ').replace(']]', '] ]') + ']]'])
            cursor = self.editor.textCursor(); cursor.select(QTextCursor.Document); cursor.insertText('\n'.join(lines))
            dialog.accept()
        button = QPushButton('Save profile in script'); button.clicked.connect(save); layout.addWidget(button); dialog.exec()

    def _backup(self, text, path=None):
        import hashlib
        key = hashlib.sha256(str(path or self.path or 'untitled').encode()).hexdigest()[:16]
        folder = self.autosave.parent / 'writer-revisions' / key
        folder.mkdir(parents=True, exist_ok=True)
        self._atomic_write(folder / f'{time.time_ns()}.fountain', text)
        for old in sorted(folder.glob('*.fountain'))[:-20]: old.unlink()

    def _revisions(self):
        folder = self.autosave.parent / 'writer-revisions'
        paths = sorted(folder.glob('*/*.fountain'), key=lambda p: p.stat().st_mtime, reverse=True)
        if not paths: return
        labels = [time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(p.stat().st_mtime)) + ' · ' + p.parent.name for p in paths]
        choice, ok = QInputDialog.getItem(self, 'Compare revision', 'Saved version', labels, 0, False)
        if ok:
            old = paths[labels.index(choice)].read_text(encoding='utf-8')
            dialog = QDialog(self); dialog.resize(850, 600); dialog.setWindowTitle('Revision comparison')
            layout = QVBoxLayout(dialog); diff = QPlainTextEdit(); diff.setReadOnly(True)
            diff.setPlainText('\n'.join(difflib.unified_diff(old.splitlines(), self.editor.toPlainText().splitlines(), 'Saved version', 'Current draft', lineterm='')))
            layout.addWidget(diff); dialog.exec()

    def _project_json(self):
        choice, ok = QInputDialog.getItem(self, 'Project JSON', 'Operation', ['Export project', 'Import project'], 0, False)
        if not ok: return
        try:
            if choice == 'Export project':
                filename, _ = QFileDialog.getSaveFileName(self, 'Save project', 'Untitled.json', 'JSON (*.json)')
                if filename: self._atomic_write(Path(filename), self._project_text())
            elif not self.editor.forward_only and (not self.editor.document().isModified() or self._ask_save()):
                filename, _ = QFileDialog.getOpenFileName(self, 'Open project', '', 'JSON (*.json)')
                if not filename: return
                self._load_project(Path(filename))
        except (OSError, ValueError, AttributeError) as error:
            QMessageBox.warning(self, 'Project JSON', str(error))

    def _project_text(self):
        return json.dumps(dict(self._project_settings(), version=3, fountain=self.editor.toPlainText()),
                          ensure_ascii=False, indent=2)

    def _project_settings(self):
        settings = {'mode': self.mode, 'include_title': self.include_title, 'page_numbers': self.page_numbers}
        if self.original_fdx is not None:
            settings['original_fdx'] = base64.b64encode(self.original_fdx).decode('ascii')
        return settings

    @staticmethod
    def _project_fdx(project):
        encoded = project.get('original_fdx')
        if encoded is None:
            return None, None
        if not isinstance(encoded, str):
            raise ValueError('Invalid Final Draft data in Writer project.')
        try:
            data = base64.b64decode(encoded, validate=True)
            return data, from_fdx(data.decode('utf-8-sig'))
        except (ValueError, SyntaxError) as error:
            raise ValueError('Invalid Final Draft data in Writer project.') from error

    def _load_project(self, path):
        project=json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(project,dict) or not isinstance(project.get('fountain'),str) or project.get('mode') not in ('Screenplay','Theatre','General'):
            raise ValueError('Invalid Writer project')
        self.original_fdx, self.imported_fountain = self._project_fdx(project)
        self.path = path
        self.mode=project['mode']; self.include_title=bool(project.get('include_title',True)); self.page_numbers=bool(project.get('page_numbers',True))
        self.editor.setPlainText(project['fountain']); self.editor.document().setModified(False)
        self.autosave_timer.stop(); self.autosave.unlink(missing_ok=True); self.autosave.with_suffix('.json').unlink(missing_ok=True); self._refresh()

    def _breakdown(self):
        _, elements = parse_fountain(self.editor.toPlainText(), self.mode)
        rows = []; speaker = None; scene = None; scenes = []
        for e in elements:
            if e.kind == 'scene':
                rows.append('\n' + e.text); scene = {'scene': e.text, 'cast': set(), 'shots': [], 'notes': []}; scenes.append(scene)
            elif e.kind == 'character':
                speaker = e.text; rows.append('Cast: ' + speaker)
                if scene is not None: scene['cast'].add(speaker)
            elif e.kind == 'dialogue' and speaker: rows.append(speaker + ': ' + e.text)
            elif e.kind == 'note' and scene is not None:
                scene['notes'].append(e.text)
                if e.text.lower().startswith('shot:'): scene['shots'].append(e.text[5:].strip())
        option, ok = QInputDialog.getItem(self, 'Production breakdown', 'Choose an export', ['Scene and dialogue text', 'Character dialogue', 'Shooting schedule CSV', 'Edit shooting schedule'], 0, False)
        if not ok: return
        if option == 'Edit shooting schedule':
            self._shooting_schedule(); return
        if option == 'Character dialogue':
            names = list(dict.fromkeys(e.text for e in elements if e.kind == 'character'))
            if not names: return
            character, ok = QInputDialog.getItem(self, 'Dialogue export', 'Character', names, 0, False)
            if not ok: return
            rows = []; speaker = None
            for e in elements:
                if e.kind == 'scene': current_scene = e.text; speaker = None
                elif e.kind == 'character': speaker = e.text
                elif e.kind == 'dialogue' and speaker == character: rows.append(e.text)
        filename, _ = QFileDialog.getSaveFileName(self, 'Export production information', 'schedule.csv' if option.endswith('CSV') else 'breakdown.txt', 'CSV (*.csv)' if option.endswith('CSV') else 'Text (*.txt)')
        if filename:
            if option.endswith('CSV'):
                output = io.StringIO(); writer = csv.writer(output)
                fields=['Day','Date','Location','Call','Wrap','Notes']
                writer.writerow(['Scene number','Scene heading','Cast','Shots']+fields)
                scheduled = production_scenes(self.editor.toPlainText(),self.mode)
                for i, record in sorted(enumerate(scenes,1),key=lambda pair:(scheduled[pair[0]-1]['schedule'].get('Date','') or '9999',scheduled[pair[0]-1]['schedule'].get('Call',''),pair[0])):
                    writer.writerow([i,record['scene'],', '.join(sorted(scheduled[i-1]['cast'])),' / '.join(record['shots'])]+[scheduled[i-1]['schedule'].get(field,'') for field in fields])
                self._atomic_write(Path(filename), output.getvalue())
            else: self._atomic_write(Path(filename), '\n'.join(rows))

    def _shooting_schedule(self):
        if self.editor.forward_only: return
        source = self.editor.toPlainText(); scenes = production_scenes(source,self.mode)
        if not scenes: return
        dialog = QDialog(self); dialog.setWindowTitle('Shooting schedule'); dialog.resize(1050,570)
        layout = QVBoxLayout(dialog); fields = ['Day','Date','Location','Call','Wrap','Notes','Additional cast']
        table = QTableWidget(len(scenes), 2+len(fields)); table.setHorizontalHeaderLabels(['Scene','Cast']+fields); layout.addWidget(table)
        layout.addWidget(QLabel('Use Additional cast for non-speaking roles, separated by commas.'))
        for row, scene in enumerate(scenes):
            for col, value in enumerate([scene['heading'], ', '.join(sorted(scene['cast']))]+[scene['schedule'].get(field,'') for field in fields]):
                cell = QTableWidgetItem(str(value)); table.setItem(row,col,cell)
                if col < 2: cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
        table.resizeColumnsToContents()
        for index,width in enumerate((220,145,60,108,155,85,85,200)):
            table.setColumnWidth(index,max(width,table.columnWidth(index)))
        table.horizontalHeader().setStretchLastSection(True)
        auto=QPushButton('Group unscheduled scenes by location')
        def group_locations():
            locations={}
            for row, scene in enumerate(scenes):
                location=table.item(row,4).text().strip() or re.sub(r'^\w+\.\s*','',scene['heading']).rsplit(' - ',1)[0]
                if not table.item(row,4).text(): table.item(row,4).setText(location)
                if not table.item(row,2).text():
                    locations.setdefault(location,str(len(locations)+1)); table.item(row,2).setText(locations[location])
        auto.clicked.connect(group_locations); layout.addWidget(auto)
        planner_line = None
        planner = {}
        prefix = 'Production availability: '
        for element in parse_fountain(source, self.mode)[1]:
            if element.kind == 'note' and element.text.startswith(prefix):
                try:
                    previous = json.loads(element.text[len(prefix):])
                    if isinstance(previous, dict):
                        planner, planner_line = previous, element.line
                except ValueError:
                    pass
                break

        def plan_dates():
            settings = QDialog(dialog)
            settings.setWindowTitle('Plan by cast availability')
            settings.resize(625, 420)
            form = QFormLayout(settings)
            first = QDateEdit()
            last = QDateEdit()
            for field, default in ((first, QDate.currentDate()), (last, QDate.currentDate().addDays(6))):
                field.setDisplayFormat('yyyy-MM-dd')
                field.setCalendarPopup(True)
                key = 'start' if field is first else 'end'
                saved = QDate.fromString(str(planner.get(key, '')), Qt.ISODate)
                field.setDate(saved if saved.isValid() else default)
            limit = QSpinBox()
            limit.setRange(1, 99)
            limit.setValue(planner.get('limit', 4) if isinstance(planner.get('limit'), int) else 4)
            form.addRow('First shooting day', first)
            form.addRow('Last shooting day', last)
            form.addRow('Maximum scenes per day', limit)
            guide = QLabel('List available dates or ranges (YYYY-MM-DD or YYYY-MM-DD..YYYY-MM-DD), separated by commas. Leave blank for every day, or enter None for no days.')
            guide.setWordWrap(True)
            form.addRow(guide)
            current = []
            for row, scene in enumerate(scenes):
                schedule = {field: table.item(row, col + 2).text() for col, field in enumerate(fields)}
                extra = {name.strip().upper() for name in schedule['Additional cast'].split(',') if name.strip()}
                current.append(dict(scene, schedule=schedule, cast=scene['speaking_cast'] | extra))
            names = sorted(set().union(*(scene['cast'] for scene in current)))
            cast_table = QTableWidget(len(names), 2)
            cast_table.setHorizontalHeaderLabels(['Cast', 'Available dates'])
            cast_table.horizontalHeader().setStretchLastSection(True)
            saved_cast = planner.get('cast', {})
            for row, name in enumerate(names):
                cell = QTableWidgetItem(name)
                cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                cast_table.setItem(row, 0, cell)
                cast_table.setItem(row, 1, QTableWidgetItem(str(saved_cast.get(name, '')) if isinstance(saved_cast, dict) else ''))
            form.addRow(cast_table)
            preview = QPushButton('Fill undated scenes')
            form.addRow(preview)

            def assign():
                start, end = first.date().toPython(), last.date().toPython()
                span = (end - start).days
                if not 0 <= span < 366:
                    QMessageBox.warning(settings, 'Check shooting dates', 'Choose a date range of one to 366 days.')
                    return
                dates = [start + timedelta(days=offset) for offset in range(span + 1)]
                entered = {name: cast_table.item(row, 1).text().strip() for row, name in enumerate(names)}
                availability = {}
                for name, value in entered.items():
                    if not value:
                        continue
                    try:
                        allowed = set()
                        if value.casefold() != 'none':
                            for part in value.split(','):
                                bounds = part.strip().split('..', 1)
                                day_from = date.fromisoformat(bounds[0].strip())
                                day_to = date.fromisoformat(bounds[-1].strip())
                                if day_from > day_to:
                                    raise ValueError()
                                allowed.update(day for day in dates if day_from <= day <= day_to)
                        availability[name] = allowed
                    except ValueError:
                        QMessageBox.warning(settings, 'Check cast availability', f'Enter valid dates or ranges for {name}.')
                        return
                assigned, unassigned, conflicts = assign_scenes(current, dates, availability, limit.value())
                used_days = sorted(set(assigned.values()) | {
                    day for day in dates if any(scene['schedule']['Date'].strip() == day.isoformat()
                                                for scene in current)})
                day_numbers = {day: i for i, day in enumerate(used_days, 1)}
                for row, day in assigned.items():
                    table.item(row, 2).setText(str(day_numbers[day]))
                    table.item(row, 3).setText(day.isoformat())
                planner.update(start=start.isoformat(), end=end.isoformat(), limit=limit.value(), cast=entered)
                messages = [f'Assigned {len(assigned)} of {len(assigned) + len(unassigned)} undated scenes.']
                if unassigned:
                    messages.append('Still undated: ' + ', '.join(str(row + 1) for row in unassigned))
                if conflicts:
                    messages.append('Existing dates to review: ' + ', '.join(str(row + 1) for row in conflicts))
                summary.setText('\n'.join(messages))
                settings.accept()

            preview.clicked.connect(assign)
            settings.exec()

        planner_button = QPushButton('Plan by cast availability…')
        planner_button.clicked.connect(plan_dates)
        layout.addWidget(planner_button)
        summary = QLabel()
        summary.setWordWrap(True)
        layout.addWidget(summary)
        button = QPushButton('Save schedule to project'); button.clicked.connect(dialog.accept); layout.addWidget(button)
        if dialog.exec() != QDialog.Accepted: return
        lines = source.split('\n')
        if planner and planner_line is not None:
            lines[planner_line] = '[[' + prefix + json.dumps(planner, ensure_ascii=False).replace(']', '\\u005d') + ']]'
        for row in reversed(range(len(scenes))):
            scene = scenes[row]; data = {field: table.item(row,col+2).text() for col,field in enumerate(fields)}
            note = '[[Schedule: '+json.dumps(data,ensure_ascii=False).replace(']', '\\u005d')+']]'
            if scene['schedule_line'] is None: lines.insert(scene['line']+1,note)
            else: lines[scene['schedule_line']] = note
        if planner and planner_line is None:
            lines.insert(scenes[0]['line'], '[[' + prefix + json.dumps(planner, ensure_ascii=False).replace(']', '\\u005d') + ']]')
        cursor = self.editor.textCursor(); cursor.select(QTextCursor.Document); cursor.insertText('\n'.join(lines))

    def _storyboard(self):
        if self.editor.forward_only: return
        _, elements = parse_fountain(self.editor.toPlainText(), self.mode)
        scenes = [e for e in elements if e.kind == 'scene']
        if not scenes: return
        dialog = QDialog(self); dialog.setWindowTitle('Storyboard and shot planning'); dialog.resize(620, 520)
        layout = QVBoxLayout(dialog); selector = QComboBox(); selector.addItems([e.text for e in scenes]); layout.addWidget(selector)
        prior = QListWidget(); layout.addWidget(prior)
        image = QLabel('Choose a local image for a storyboard panel'); image.setAlignment(Qt.AlignCenter); image.setMinimumHeight(150); layout.addWidget(image)
        direction = QLineEdit(); direction.setPlaceholderText('Shot size, camera movement or direction'); layout.addWidget(direction)
        selected_image = ['']
        def refresh():
            prior.clear(); start = scenes[selector.currentIndex()].line; end = scenes[selector.currentIndex()+1].line if selector.currentIndex()+1 < len(scenes) else self.editor.blockCount()
            prior.addItems([e.text for e in elements if start < e.line < end and e.kind == 'note' and e.text.startswith('Shot:')])
        def pick():
            filename, _ = QFileDialog.getOpenFileName(dialog,'Storyboard image','','Images (*.png *.jpg *.jpeg *.webp)')
            if filename:
                selected_image[0] = filename; image.setPixmap(QPixmap(filename).scaled(480,240,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        selector.currentIndexChanged.connect(refresh); refresh()
        choose = QPushButton('Choose reference image'); choose.clicked.connect(pick); layout.addWidget(choose)
        save = QPushButton('Add shot to scene'); save.clicked.connect(dialog.accept); layout.addWidget(save)
        if dialog.exec() == QDialog.Accepted and direction.text().strip():
            block = self.editor.document().findBlockByNumber(scenes[selector.currentIndex()].line)
            cursor = QTextCursor(block); cursor.movePosition(QTextCursor.EndOfBlock)
            note = direction.text().replace(']]', '] ]') + (' | Image: ' + selected_image[0].replace(']]', '] ]') if selected_image[0] else '')
            cursor.insertText('\n\n[[Shot: ' + note + ']]'); self.editor.setTextCursor(cursor)

    def _forward_menu(self):
        if self.deadline:
            QMessageBox.information(self, "Forward writing", "The current session unlocks when its timer ends.")
            return
        choice, ok = QInputDialog.getInt(self, 'Forward writing', 'Duration in minutes', 15, 1, 1440)
        if ok:
            self.super_mode = QMessageBox.question(self, 'Writing intensity', 'Lock words after ten seconds?') == QMessageBox.Yes
            self.word_locks = []
            self.deadline = time.time() + choice * 60
            self.settings.setValue("forward_deadline", self.deadline)
            self.settings.setValue('forward_super',self.super_mode)
            self.editor.forward_only = True
            self.editor.locked_prefix = self.editor.toPlainText()
            self.editor.last_valid_text = self.editor.toPlainText()
            cursor = self.editor.textCursor()
            cursor.movePosition(QTextCursor.End)
            self.editor.setTextCursor(cursor)
            self.editor.setUndoRedoEnabled(False)
            self._tick()

    def _tick(self):
        if not self.deadline:
            return
        remaining = int(self.deadline - time.time())
        if remaining <= 0:
            self.deadline = 0
            self.editor.locked_prefix = ""
            self.editor.forward_only = False
            self.editor.setUndoRedoEnabled(True)
            self.settings.remove("forward_deadline")
            self.settings.remove('forward_super')
            self.forward.setToolTip("Forward writing")
        else:
            if self.super_mode:
                while self.word_locks and time.monotonic() - self.word_locks[0][0] >= 10:
                    _, prefix = self.word_locks.pop(0)
                    if self.editor.toPlainText().startswith(prefix) and len(prefix) > len(self.editor.locked_prefix):
                        self.editor.locked_prefix = prefix
            self.forward.setToolTip(f"Forward writing: {remaining // 60:02}:{remaining % 60:02} remaining")

    def _changed(self):
        self._autosave_ok = False
        if self.editor.forward_only and not self.editor.toPlainText().startswith(self.editor.locked_prefix):
            self.editor.blockSignals(True)
            self.editor.setPlainText(self.editor.last_valid_text or self.editor.locked_prefix)
            cursor=self.editor.textCursor(); cursor.movePosition(QTextCursor.End); self.editor.setTextCursor(cursor)
            self.editor.blockSignals(False)
        if self.deadline:
            text = self.editor.toPlainText()
            self.editor.last_valid_text = text
            if self.super_mode:
                self.word_locks = [(stamp,prefix) for stamp,prefix in self.word_locks if text.startswith(prefix) and len(prefix)>len(self.editor.locked_prefix)]
                if text and (not self.word_locks or self.word_locks[-1][1] != text):
                    self.word_locks.append((time.monotonic(), text))
            else:
                prefix=text.rpartition('\n')[0]
                if len(prefix)>len(self.editor.locked_prefix): self.editor.locked_prefix=prefix+'\n'
        self.refresh.start()
        self.autosave_timer.start()

    def _autosave(self):
        try:
            self._atomic_write(self.autosave, self.editor.toPlainText())
            self._atomic_write(self.autosave.with_suffix('.json'), json.dumps(self._project_settings()))
            if self.editor.document().isModified() and time.monotonic() - self._last_backup >= 300:
                self._backup(self.editor.toPlainText())
                self._last_backup = time.monotonic()
            self._autosave_ok = True
            self.status.setText(self.status.text().replace("autosave pending", "autosaved locally"))
        except OSError:
            self.status.setText("Autosave failed; use Save to keep this draft.")

    def current_page(self):
        line=self.editor.textCursor().blockNumber()
        return max((page for start,page in self.page_lines.items() if start<=line),default=1)

    def _cursor_changed(self):
        if self.editor.forward_only and self.editor.textCursor().position() < len(self.editor.locked_prefix):
            cursor = self.editor.textCursor()
            cursor.movePosition(QTextCursor.End)
            self.editor.setTextCursor(cursor)
        elif hasattr(self,'element') and self.mode!='General':
            line=self.editor.textCursor().blockNumber()
            kind=self.element_lines.get(line)
            if kind in ('scene','action','character','dialogue','parenthetical','transition','shot','general'):
                self.element.setCurrentIndex(('scene','action','character','dialogue','parenthetical','transition','shot','general').index(kind))
        if hasattr(self,'status'):
            self.status.setText(re.sub(r'Page \d+ of (\d+)',lambda match:f'Page {self.current_page()} of {match[1]}',self.status.text()))

    def _refresh(self):
        text = self.editor.toPlainText()
        # ponytail: bound live preview work; exports always use the complete draft.
        preview_text = text[:150000]
        _, elements = parse_fountain(preview_text, self.mode)
        self.element_lines = {element.line:element.kind for element in elements}
        self.scenes.clear()
        for element in elements:
            if element.kind == "scene":
                item = QListWidgetItem(element.text)
                item.setData(Qt.UserRole, element.line)
                self.scenes.addItem(item)
        scroll = self.preview.verticalScrollBar().value()
        if self.mode == 'General':
            self.preview.setHtml('<pre style="white-space:pre-wrap">' + html.escape(preview_text) + '</pre>')
        elif self.mode == 'Theatre':
            self.preview.setHtml(to_html(preview_text,self.mode,self.include_title))
        else:
            self.preview.setHtml(to_html(preview_text,self.mode,self.include_title))
        self.preview.verticalScrollBar().setValue(scroll)
        words = len(re.findall(r"\b\w+\b", text))
        page_lines = {}
        pages = to_pdf(preview_text, io.BytesIO(), self.original_fdx if self.mode=='Screenplay' else None, page_lines, mode=self.mode,page_numbers=self.page_numbers,include_title=self.include_title)
        self.page_lines=page_lines
        self.total_pages=pages
        selections = []; previous_page = 1
        for line, page in sorted(page_lines.items()):
            if page > previous_page:
                block = self.editor.document().findBlockByNumber(line)
                selection = QTextEdit.ExtraSelection(); selection.cursor = QTextCursor(block)
                selection.format.setBackground(QColor('#39331c')); selection.format.setProperty(QTextFormat.FullWidthSelection,True)
                selections.append(selection)
            previous_page = page
        self.editor.setExtraSelections(selections)
        note = " · preview and scene list limited to first 150,000 characters; export includes full draft" if len(text) > len(preview_text) else ""
        dialogue = sum(len(e.text.split()) for e in elements if e.kind == 'dialogue')
        self.status.setText(f"{self.path or 'Unsaved local draft'} · {self.mode} · {self.scenes.count()} scenes · Page {self.current_page()} of {pages} · ~{pages} min · {words} words · {dialogue} dialogue words · {'autosaved locally' if self._autosave_ok else 'autosave pending'}{note}")

    def _jump(self, item: QListWidgetItem):
        line = item.data(Qt.UserRole)
        block = self.editor.document().findBlockByNumber(line)
        if block.isValid():
            cursor = QTextCursor(block)
            self.editor.setTextCursor(cursor)
            self.editor.setFocus()

    def closeEvent(self, event):
        if self.deadline:
            self._autosave()
            self.refresh.stop(); self.clock.stop(); self.autosave_timer.stop(); event.accept(); return
        if self.editor.document().isModified() and not self._ask_save():
            event.ignore()
        else:
            self.refresh.stop()
            self.clock.stop()
            self.autosave_timer.stop()
            self.autosave.unlink(missing_ok=True)
            self.autosave.with_suffix('.json').unlink(missing_ok=True)
            event.accept()

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "clock"):
            self.clock.start(1000)
            self.refresh.start()
