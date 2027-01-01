"""Play: local media playback powered by the bundled libVLC runtime."""

from __future__ import annotations

import os
import sys
import ctypes
import time
import json
import random
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal, QThread, QSettings, QProcess
from PySide6.QtGui import QAction, QKeySequence, QCursor, QColor, QFont, QPainter, QPixmap, QLinearGradient
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout,
    QLabel, QListWidget, QListWidgetItem, QAbstractItemView, QMainWindow, QMessageBox, QPushButton, QSlider, QSpinBox,
    QVBoxLayout, QWidget, QFormLayout, QScrollArea, QFrame, QDialog, QCheckBox, QInputDialog, QLineEdit, QToolTip, QGridLayout, QFontComboBox, QColorDialog)
from ui import icon_button, icon, palette
from windows_integration import MEDIA_EXTENSIONS

_dll_directory = None


def vlc_runtime():
    """Select the shipped VLC modules first; source runs may use installed VLC."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "vlc_runtime"
    library = root / ("libvlc.dll" if sys.platform == "win32" else "lib/libvlc.dylib")
    plugins = root / "plugins"
    if library.is_file() and plugins.is_dir():
        if sys.platform == "win32":
            global _dll_directory
            _dll_directory = os.add_dll_directory(str(root))
        elif sys.platform == "darwin":
            ctypes.CDLL(str(root / "lib/libvlccore.dylib"), mode=ctypes.RTLD_GLOBAL)
        os.environ["PYTHON_VLC_LIB_PATH"] = str(library)
        os.environ["PYTHON_VLC_MODULE_PATH"] = str(plugins)
        os.environ["VLC_PLUGIN_PATH"] = str(plugins)
    elif getattr(sys, "frozen", False):
        raise RuntimeError("The bundled VLC playback engine is missing.")
    elif sys.platform == "win32" and not (Path(os.environ.get("ProgramFiles", "")) / "VideoLAN/VLC/libvlc.dll").is_file():
        raise RuntimeError("Install VLC to run Play from source; downloads include the playback engine.")
    elif sys.platform == "darwin" and not Path("/Applications/VLC.app/Contents/MacOS/lib/libvlc.dylib").is_file():
        raise RuntimeError("Install VLC to run Play from source; downloads include the playback engine.")
    import vlc
    return vlc


def clock(milliseconds):
    seconds = max(0, milliseconds // 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def subtitle_preferences(settings):
    def number(key, default, low, high):
        try: return max(low,min(high,int(settings.value('play/subtitle/'+key,default))))
        except (TypeError,ValueError): return default
    size=number('freetype-fontsize',24,10,90)
    return {'freetype-font':str(settings.value('play/subtitle/freetype-font','Arial')), 'sub-text-scale':number('sub-text-scale',round(size*100/24),50,250), 'freetype-color':number('freetype-color',0xffffff,0,0xffffff), 'freetype-background-opacity':number('freetype-background-opacity',128,0,255), 'freetype-background-color':number('freetype-background-color',0,0,0xffffff), 'sub-margin':number('sub-margin',20,0,180)}


def create_playback_engine(settings=None):
    vlc = vlc_runtime()
    options = ["--ignore-config", "--no-video-title-show", "--quiet"]
    settings = settings or QSettings()
    if sys.platform == "win32" and not settings.value('play/hardware_decode', False, type=bool):
        # Keep decoder reference frames out of VLC's display picture pool.
        options.extend(("--avcodec-hw=none", "--no-avcodec-dr"))
    preferences=subtitle_preferences(settings)
    options.extend(f'--{name}={value}' for name,value in preferences.items())
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "vlc_runtime"
    if sys.platform == "win32" and getattr(sys, "frozen", False) and (root / "plugins/plugins.dat").is_file():
        options.append("--no-plugins-scan")
    instance = vlc.Instance(*options)
    if instance is None:
        raise RuntimeError("VLC could not start its playback engine.")
    return vlc, instance, instance.media_player_new()


class EngineLoader(QThread):
    ready = Signal(object)
    failed = Signal(str)

    def run(self):
        try:
            self.ready.emit(create_playback_engine())
        except Exception as error:
            self.failed.emit(str(error))


class PlaybackStop(QThread):
    def __init__(self, player, parent):
        super().__init__(parent)
        self.player = player

    def run(self):
        self.player.stop()


class MediaScanner(QThread):
    ready = Signal(object, bool)
    failed = Signal(str)

    def __init__(self, names, autoplay, parent):
        super().__init__(parent)
        self.names, self.autoplay = names, autoplay

    def run(self):
        from play_queue import media_paths
        try:
            files = media_paths(self.names, self.isInterruptionRequested)
            if not self.isInterruptionRequested():
                self.ready.emit(files, self.autoplay)
        except (OSError, ValueError) as error:
            self.failed.emit(str(error))


class VideoSurface(QWidget):
    double_clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WA_NativeWindow)
        self.setObjectName("videoSurface")
        self.setStyleSheet("background: #000000;")
        self.setMinimumHeight(260)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.double_clicked.emit()


class WatchIT(QMainWindow):
    tracks_changed = Signal()

    def __init__(self, engine=None, deferred=False):
        super().__init__()
        self.setWindowTitle("Play · Drunk Peanuts")
        self.resize(1060, 740)
        self.setMinimumSize(760, 520)
        self.vlc = self.instance = self.player = None
        prepared = engine or (None if deferred else create_playback_engine())
        self.files: list[Path] = []
        self.index = -1
        self.seeking = False
        self._fullscreen_state = None
        self._pip_state = None
        self._last_state = None
        self.playback_notice = ""
        self.playback_notice_until = 0
        self.controls_visible = True
        self._controls_until = time.monotonic() + 5
        self._mouse_position = QCursor.pos()
        self._cursor_until = time.monotonic() + 5
        saved = QSettings().value('play/bottomControls', ['speed', 'audio', 'subtitles'], type=list)
        self.bottom_controls = [key for key in saved if key in ('speed','audio','subtitles')] if isinstance(saved,list) else ['speed','audio','subtitles']
        self.scanner = None
        self.scan_requests = []
        self.scan_generation = 0
        self.media_settings = QSettings()
        self.pending_resume = None
        self.restore_paused = False
        self.last_saved = 0
        self.active_path = None
        self.stop_worker = None
        self.after_stop = None
        self.close_after_stop = False
        self.external_subtitle = None
        self.repeat_range = None
        self.seek_target = None
        self.seek_timer = QTimer(self)
        self.seek_timer.setSingleShot(True)
        self.seek_timer.timeout.connect(self._commit_seek)
        self.sleep_deadline = 0
        self.thumbnail_process = QProcess(self)
        self.thumbnail_folder = tempfile.TemporaryDirectory(prefix='dp-play-')
        self.thumbnail_process.finished.connect(self._thumbnail_finished)
        self.thumbnail_request = None
        self.shortcuts = self._read_preference('play/shortcuts', {})
        self._build()
        self.tracks_changed.connect(self._tracks)
        self._theme()
        QApplication.instance().styleHints().colorSchemeChanged.connect(self._theme)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(300)
        if prepared is not None:
            self.set_engine(prepared)
        else:
            self._enable_playback(False)
            self.statusBar().showMessage("Starting local playback engine…")

    def _enable_playback(self, enabled):
        for widget in (self.transport, self.options_toggle, self.volume_controls, self.seek, self.playlist):
            widget.setEnabled(enabled)

    def set_engine(self, engine):
        self.vlc, self.instance, self.player = engine
        self.player.event_manager().event_attach(self.vlc.EventType.MediaPlayerESAdded, lambda _: self.tracks_changed.emit())
        self.player.video_set_mouse_input(False)
        self.player.video_set_key_input(False)
        saved_eq = self.media_settings.value('play/equalizer')
        if saved_eq:
            self._apply_equalizer(json.loads(saved_eq))
        self._enable_playback(True)
        self.statusBar().showMessage("Open media · Space: play/pause · F11: fullscreen")

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        page = QVBoxLayout(root)
        page.setContentsMargins(16, 10, 16, 10)
        page.setSpacing(8)
        heading = QLabel("Play")
        self.heading = heading
        heading.setObjectName("title")
        page.addWidget(heading)
        self.surface = VideoSurface()
        self.surface.double_clicked.connect(self.fullscreen)
        page.addWidget(self.surface, 1)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.seek.sliderReleased.connect(self._seek)
        self.seek.sliderMoved.connect(self.preview_thumbnail)
        page.addWidget(self.seek)
        self.time_label = QLabel("00:00:00 / 00:00:00")
        page.addWidget(self.time_label)
        self.transport = QWidget()
        row = QHBoxLayout(self.transport)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addStretch()
        self.transport_buttons = {}
        for label, callback in (("Open", self.open_files), ("Previous", self.previous),
                                ("Play/Pause", self.toggle), ("Stop", self.stop),
                                ("Next", self.next), ("Fullscreen", self.fullscreen)):
            button = QPushButton(label)
            name = {"Open": "open", "Previous": "previous", "Play/Pause": "play", "Stop": "stop", "Next": "next", "Fullscreen": "fullscreen"}[label]
            icon_button(button, label, name)
            button.clicked.connect(callback)
            row.addWidget(button)
            self.transport_buttons[label] = button
            if label == "Fullscreen":
                self.fullscreen_button = button
            elif label == "Play/Pause":
                self.play_button = button
                button.setObjectName("playButton")
        row.addStretch()
        page.addWidget(self.transport)
        self.advanced = QWidget()
        advanced_layout = QVBoxLayout(self.advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        self.options_toggle = QPushButton("Playback options")
        icon_button(self.options_toggle, "Playback options", "settings")
        self.options_toggle.setCheckable(True)
        row.insertWidget(row.count() - 1, self.options_toggle)
        self.options_scroll = QDialog(self)
        self.options_scroll.setWindowTitle("Playback options · Play")
        self.options_scroll.resize(680, 700)
        settings_layout = QVBoxLayout(self.options_scroll)
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setFrameShape(QFrame.NoFrame)
        settings_scroll.setWidget(self.advanced)
        settings_layout.addWidget(settings_scroll)
        self.options_toggle.toggled.connect(self.options_scroll.setVisible)
        self.options_scroll.finished.connect(lambda: self.options_toggle.setChecked(False))
        self.options_scroll.hide()
        self.advanced.show()
        options = QFormLayout()
        self.speed = QComboBox()
        for rate in (step / 4 for step in range(1, 17)):
            self.speed.addItem(f"{rate:g}×", rate)
        self.speed.setCurrentIndex(3)
        self.speed.currentIndexChanged.connect(lambda: self.player.set_rate(self.speed.currentData()) if self.player is not None else None)
        options.addRow("Speed", self.speed)
        self.aspect = QComboBox()
        for label, ratio in (("Auto", None), ("16:9", "16:9"), ("4:3", "4:3"),
                             ("21:9", "21:9"), ("1:1", "1:1"), ("9:16", "9:16")):
            self.aspect.addItem(label, ratio)
        self.aspect.currentIndexChanged.connect(lambda: self.player.video_set_aspect_ratio(self.aspect.currentData()) if self.player is not None else None)
        options.addRow("Aspect", self.aspect)
        self.subtitles = QComboBox()
        self.subtitles.currentIndexChanged.connect(self._subtitle)
        subtitle_row = QHBoxLayout()
        subtitle_row.addWidget(self.subtitles, 1)
        external = QPushButton("Load subtitles")
        external.clicked.connect(self.load_subtitles)
        subtitle_row.addWidget(external)
        options.addRow("Subtitles", subtitle_row)
        self.audio = QComboBox()
        self.audio.currentIndexChanged.connect(self._audio)
        options.addRow("Audio", self.audio)
        advanced_layout.addLayout(options)
        sync = QFormLayout()
        for label, method in (("Audio sync (ms)", "audio_set_delay"),
                              ("Subtitle sync (ms)", "video_set_spu_delay")):
            control = QSpinBox()
            control.setRange(-5000, 5000)
            control.setSingleStep(100)
            control.valueChanged.connect(lambda value, setter=method: getattr(self.player, setter)(value * 1000))
            sync.addRow(label, control)
            if label.startswith("Audio"):
                self.audio_sync = control
            else:
                self.subtitle_sync = control
        self.devices = QComboBox()
        self.devices.addItem("System default", None)
        self.devices.currentIndexChanged.connect(self._device)
        device_row = QHBoxLayout()
        device_row.addWidget(self.devices, 1)
        refresh_devices = QPushButton("Refresh devices")
        refresh_devices.clicked.connect(self._devices)
        device_row.addWidget(refresh_devices)
        sync.addRow("Output device", device_row)
        advanced_layout.addLayout(sync)
        self._advanced_controls(advanced_layout)
        shortcuts = QLabel('F / F11: fullscreen · C / A: aspect ratio · V: subtitles / off · B: audio track\nH / G: speed ±0.5× (0.25–4×) · ↑ / ↓: volume ±5% (0–200%)\n← / →: seek ±10 seconds · Space: play/pause · M: mute · Esc: exit view')
        shortcuts.setWordWrap(True)
        sync.addRow('Keyboard', shortcuts)
        self.volume_controls = QWidget()
        volume_row = QHBoxLayout(self.volume_controls)
        volume_row.setContentsMargins(0, 0, 0, 0)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 200)
        self.volume.setAccessibleName('Volume (%)')
        self.volume.setValue(100)
        self.volume.setMaximumWidth(180)
        self.volume.valueChanged.connect(self._volume_changed)
        volume_row.addWidget(self.volume)
        self.volume_label = QLabel('100%')
        self.volume_label.setMinimumWidth(38)
        self.volume.setToolTip('Volume: 100% · 100% is normal; up to 200% boost')
        volume_row.addWidget(self.volume_label)
        self.mute = QPushButton("Mute")
        icon_button(self.mute, "Mute (M)", "volume")
        self.mute.setCheckable(True)
        self.mute.toggled.connect(self._mute)
        volume_row.addWidget(self.mute)
        self.loop = QPushButton("Loop: Off")
        icon_button(self.loop, "Loop: off", "loop")
        self.loop.setCheckable(True)
        self.loop.toggled.connect(lambda on: self.loop.setToolTip("Loop: on" if on else "Loop: off"))
        volume_row.addWidget(self.loop)
        volume_row.addStretch()
        row.insertWidget(row.count() - 1, self.volume_controls)
        self.playlist = QListWidget()
        self.playlist.setMinimumHeight(100)
        self.playlist.setMaximumHeight(210)
        self.playlist.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.playlist.setDragDropMode(QAbstractItemView.InternalMove)
        self.playlist.model().rowsAboutToBeMoved.connect(self._before_reorder)
        self.playlist.model().rowsMoved.connect(self._after_reorder)
        self.playlist.itemDoubleClicked.connect(lambda item: self._play(self.playlist.row(item)))
        page.addWidget(self.playlist)
        self.playlist_toggle = QPushButton()
        icon_button(self.playlist_toggle, "Show / hide playlist", "playlist")
        self.playlist_toggle.setCheckable(True)
        self.playlist_toggle.toggled.connect(self.playlist.setVisible)
        row.insertWidget(row.count() - 1, self.playlist_toggle)
        self.playlist.hide()
        self.playlist_tools = QWidget()
        tools = QHBoxLayout(self.playlist_tools)
        tools.setContentsMargins(0, 0, 0, 0)
        for label, name, callback in (("Add files to playlist", "add", self.enqueue_files),
                ("Add folder to playlist", "open", self.add_folder),
                ("Open playlist", "playlist", self.open_playlist),
                ("Save playlist", "save", self.save_playlist),
                ("Move selected up", "up", lambda: self.move_selected(-1)),
                ("Move selected down", "down", lambda: self.move_selected(1)),
                ("Remove selected from playlist", "delete", self.remove_selected),
                ("Clear playlist", "clear", self.clear_playlist)):
            button = QPushButton()
            icon_button(button, label, name)
            button.clicked.connect(callback)
            tools.addWidget(button)
        self.queue_count = QLabel('0 tracks')
        tools.addWidget(self.queue_count)
        tools.addStretch()
        page.addWidget(self.playlist_tools)
        self.playlist_toggle.toggled.connect(self.playlist_tools.setVisible)
        self.playlist_tools.hide()
        self.pip_button = QPushButton()
        self.pip_button.setCheckable(True)
        icon_button(self.pip_button, 'Picture in Picture (Ctrl+Shift+P)', 'pip')
        self.pip_button.clicked.connect(self.picture_in_picture)
        row.insertWidget(row.count() - 1, self.pip_button)
        self.statusBar().showMessage("Open media files to play locally")
        for keys, callback in (("Ctrl+O", self.open_files),
                               ("Ctrl+Shift+P", self.picture_in_picture)):
            action = QAction(self)
            action.setShortcut(QKeySequence(keys))
            action.triggered.connect(callback)
            action.triggered.connect(self.controls_activity)
            self.addAction(action)

    def _volume_changed(self, value):
        self.volume_label.setText(f'{value}%')
        self.volume.setToolTip(f'Volume: {value}% · 100% is normal; up to 200% boost')
        if self.player is not None:
            self.player.audio_set_volume(value)

    def _media_preferences(self, path):
        import hashlib
        key = hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()
        return self._read_preference('play/files/' + key, {})

    def _read_preference(self, key, default):
        try:
            value = json.loads(self.media_settings.value(key,json.dumps(default)))
            return value if isinstance(value,type(default)) else default
        except (ValueError,TypeError):
            return default

    def _remember(self, finished=False):
        if self.active_path is None or self.player is None or self.pending_resume is not None:
            return
        if not finished and self.player.get_state() not in (self.vlc.State.Playing, self.vlc.State.Paused):
            return
        import hashlib
        key = hashlib.sha256(os.path.normcase(str(self.active_path.resolve())).encode()).hexdigest()
        elapsed = self.player.get_time()
        data = dict(path=str(self.active_path), position=0 if finished else max(0, elapsed),
                    speed=self.speed.currentData(), aspect=self.aspect.currentIndex(),
                    audio=self.audio.currentData(), subtitles=self.subtitles.currentData(),
                    audio_delay=self.audio_sync.value(), subtitle_delay=self.subtitle_sync.value(),
                    external_subtitle=str(self.external_subtitle) if self.external_subtitle else None)
        self.media_settings.setValue('play/files/' + key, json.dumps(data))
        self.media_settings.sync()

    def _restore_preferences(self):
        data = self.pending_resume
        self.pending_resume = None
        if 'speed' in data:
            index = self.speed.findData(data['speed'])
            if index >= 0: self.speed.setCurrentIndex(index)
        if 'aspect' in data: self.aspect.setCurrentIndex(data['aspect'])
        self.player.set_rate(self.speed.currentData())
        self.player.video_set_aspect_ratio(self.aspect.currentData())
        if 'audio_delay' in data: self.audio_sync.setValue(data['audio_delay'])
        if 'subtitle_delay' in data: self.subtitle_sync.setValue(data['subtitle_delay'])
        self.player.audio_set_delay(self.audio_sync.value() * 1000)
        self.player.video_set_spu_delay(self.subtitle_sync.value() * 1000)
        external = data.get('external_subtitle')
        if external and Path(external).is_file():
            path = Path(external).resolve()
            if self.player.add_slave(self.vlc.MediaSlaveType.subtitle, path.as_uri(), True) == 0:
                self.external_subtitle = path
        for combo, key in ((self.audio, 'audio'), (self.subtitles, 'subtitles')):
            index = combo.findData(data.get(key))
            if index >= 0:
                combo.setCurrentIndex(index)
        if data.get('position', 0) and self.player.is_seekable():
            self.player.set_time(min(data['position'], self.player.get_length()))

    def _advanced_controls(self, layout):
        form = QFormLayout()
        self.shuffle = QCheckBox('Shuffle next track')
        form.addRow('Queue', self.shuffle)
        if sys.platform == "win32":
            hardware = QCheckBox('Use GPU decoding for newly opened videos')
            hardware.setChecked(self.media_settings.value('play/hardware_decode', False, type=bool))
            hardware.setToolTip('Leave this off if videos freeze or seeking hangs.')
            hardware.toggled.connect(lambda enabled: self.media_settings.setValue('play/hardware_decode', enabled))
            form.addRow('Video decoding', hardware)
        title = QLabel('Navigation & playback')
        title.setObjectName('title'); form.addRow(title)
        grid = QGridLayout()
        for i, (label, callback) in enumerate((("Previous chapter", lambda: self.player.previous_chapter()),
                                ("Next chapter", lambda: self.player.next_chapter()),
                                ("Go to chapter", self._chapter),
                                ("Next frame", lambda: self.player.next_frame()),
                                ("Audio equalizer", self._equalizer),
                                ("Subtitle appearance", self._subtitle_appearance),
                                ("Video adjustments", self._video_adjustments),
                                ("Keyboard shortcuts", self._shortcut_settings),
                                ("A–B repeat", self._repeat),
                                ("Sleep timer", self._sleep),
                                ("Save screenshot", self._snapshot),
                                ("Capture GIF clip", self._gif_capture),
                                ("Mark / unmark favourite", self._favourite),
                                ("Open favourite", self._open_favourite),
                                ("Playback history", self._history))):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, fn=callback: fn() if self.player is not None else None)
            grid.addWidget(button, i // 2, i % 2)
        form.addRow(grid)
        layout.addLayout(form)

    def _chapter(self):
        count = self.player.get_chapter_count()
        if count <= 0:
            self.show_playback_notice('No chapters in this file'); return
        chapter, ok = QInputDialog.getInt(self, 'Chapter navigation', 'Chapter number', max(1, self.player.get_chapter()+1), 1, count)
        if ok: self.player.set_chapter(chapter-1)

    def _favourite(self):
        if self.active_path is None: return
        favs = self.media_settings.value('play/favourites', [], type=list)
        name = str(self.active_path)
        if name in favs: favs.remove(name)
        else: favs.append(name)
        self.media_settings.setValue('play/favourites', favs)

    def _open_favourite(self):
        paths = [path for path in self.media_settings.value('play/favourites', [], type=list) if Path(path).is_file()]
        if paths:
            path, ok = QInputDialog.getItem(self, 'Favourites', 'Open media', paths, 0, False)
            if ok: self.add_media([path])

    def _subtitle_appearance(self):
        dialog = QDialog(self); dialog.setWindowTitle('Subtitle appearance'); dialog.resize(650,620)
        form = QFormLayout(dialog); values=subtitle_preferences(self.media_settings)
        preview=QLabel(); preview.setMinimumHeight(245); preview.setAlignment(Qt.AlignCenter); form.addRow(preview)
        font=QFontComboBox(); font.setCurrentFont(QFont(values['freetype-font'])); form.addRow('Font family',font)
        size=QSlider(Qt.Horizontal); size.setRange(50,250); size.setValue(values['sub-text-scale'])
        opacity=QSlider(Qt.Horizontal); opacity.setRange(0,100); opacity.setValue(round(values['freetype-background-opacity']*100/255))
        position=QSlider(Qt.Horizontal); position.setRange(0,180); position.setValue(values['sub-margin'])
        captions=QLineEdit('The next adventure begins here.'); form.addRow('Preview text',captions)
        controls=(('Text size',size,'%'),('Background opacity',opacity,'%'),('Distance from bottom',position,' px'))
        for name,slider,suffix in controls:
            row=QHBoxLayout(); row.addWidget(slider,1); readout=QLabel(); readout.setMinimumWidth(62); row.addWidget(readout)
            slider.valueChanged.connect(lambda value,label=readout,unit=suffix:label.setText(f'{value}{unit}')); readout.setText(f'{slider.value()}{suffix}'); form.addRow(name,row)
        colors={}; buttons={}
        def choose_color(key):
            picked=QColorDialog.getColor(colors[key],dialog,'Select subtitle color')
            if picked.isValid(): colors[key]=picked; redraw()
        for label,key in [('Text color','freetype-color'),('Background color','freetype-background-color')]:
            colors[key]=QColor.fromRgb(values[key]); button=QPushButton(); button.clicked.connect(lambda _,k=key:choose_color(k)); buttons[key]=button; form.addRow(label,button)
        def redraw(*_):
            for key,button in buttons.items():
                color=colors[key]; button.setText(color.name().upper()); button.setStyleSheet(f'background:{color.name()};color:{"black" if color.lightness()>128 else "white"};padding:8px')
            picture=QPixmap(560,245); painter=QPainter(picture); gradient=QLinearGradient(0,0,560,245); gradient.setColorAt(0,QColor('#254052')); gradient.setColorAt(1,QColor('#b58c61')); painter.fillRect(picture.rect(),gradient)
            face=font.currentFont(); face.setPixelSize(round(24*size.value()/100)); painter.setFont(face)
            metrics=painter.fontMetrics(); text=captions.text() or 'Sample subtitle'; width=min(540,metrics.horizontalAdvance(text)+24); height=metrics.height()+12
            x=(560-width)//2; y=max(4,245-height-8-round(position.value()*245/1080)); backdrop=QColor(colors['freetype-background-color']); backdrop.setAlpha(round(opacity.value()*255/100)); painter.fillRect(x,y,width,height,backdrop)
            painter.setPen(colors['freetype-color']); painter.drawText(x,y,width,height,Qt.AlignCenter,text); painter.end(); preview.setPixmap(picture)
        for _,slider,_ in controls: slider.valueChanged.connect(redraw)
        font.currentFontChanged.connect(redraw); captions.textChanged.connect(redraw); redraw()
        form.addRow(QLabel('Preview reflects text subtitles. Styled ASS and image-based subtitles may retain their original styling.'))
        button=QPushButton('Apply to playback'); button.clicked.connect(dialog.accept); form.addRow(button)
        if dialog.exec() == QDialog.Accepted:
            values.update({'freetype-font':font.currentFont().family(),'sub-text-scale':size.value(),'freetype-background-opacity':round(opacity.value()*255/100),'sub-margin':position.value(), **{key:color.rgb()&0xffffff for key,color in colors.items()}})
            for key,value in values.items(): self.media_settings.setValue('play/subtitle/'+key,value)
            self.media_settings.sync(); self._reload_subtitle_engine()

    def _reload_subtitle_engine(self):
        try: engine=create_playback_engine(self.media_settings)
        except RuntimeError as error: QMessageBox.warning(self,'Subtitle appearance',str(error)); return
        old_player,old_instance=self.player,self.instance
        state=old_player.get_state(); resume=state in (self.vlc.State.Playing,self.vlc.State.Paused)
        index, repeated = self.index, self.repeat_range

        def apply():
            self.set_engine(engine)
            old_player.release()
            old_instance.release()
            if resume and 0 <= index < len(self.files) and not self.close_after_stop:
                self._play(index)
                self.repeat_range = repeated
                self.restore_paused = state == self.vlc.State.Paused
            else:
                self.index = -1
            self.show_playback_notice('Subtitle appearance applied')

        self._stop_player(apply)

    def _video_adjustments(self):
        dialog = QDialog(self); dialog.setWindowTitle('Video adjustments'); dialog.resize(560,470)
        form = QFormLayout(dialog); controls = []
        enabled=self.player.video_get_adjust_int(self.vlc.VideoAdjustOption.Enable)
        for label, option, scale, minimum, maximum in (('Brightness', 'Brightness', 100, 0, 200), ('Contrast', 'Contrast', 100, 0, 200), ('Saturation', 'Saturation', 100, 0, 300), ('Gamma', 'Gamma', 100, 1, 1000)):
            setting=getattr(self.vlc.VideoAdjustOption,option); original=self.player.video_get_adjust_float(setting); box=QSlider(Qt.Horizontal);box.setRange(minimum,maximum);box.setValue(round((original if enabled else 1)*scale)); controls.append((box,setting,scale,original)); row=QHBoxLayout();row.addWidget(box,1);label_value=QLabel(f'{box.value()}%');row.addWidget(label_value);box.valueChanged.connect(lambda value,l=label_value:l.setText(f'{value}%'));form.addRow(label,row)
            box.valueChanged.connect(lambda value,s=setting,divisor=scale:(self.player.video_set_adjust_int(self.vlc.VideoAdjustOption.Enable,1),self.player.video_set_adjust_float(s,value/divisor)))
        old_zoom=self.player.video_get_scale(); zoom=QSlider(Qt.Horizontal);zoom.setRange(0,300); zoom.setValue(round(old_zoom*100)); zoom_label=QLabel('Auto' if not zoom.value() else f'{zoom.value()}%'); row=QHBoxLayout();row.addWidget(zoom,1);row.addWidget(zoom_label);form.addRow('Zoom',row);zoom.valueChanged.connect(lambda value:(zoom_label.setText(f'{value}%' if value else 'Auto'),self.player.video_set_scale(value/100)))
        old_crop=self.player.video_get_crop_geometry() or ''; crop=QComboBox();crop.addItems(['Auto','16:9','4:3','21:9','1:1','9:16']);crop.setEditable(True);crop.setCurrentText(old_crop or 'Auto');form.addRow('Crop',crop);crop.currentTextChanged.connect(lambda value:self.player.video_set_crop_geometry(None if value=='Auto' else value))
        rotation = QComboBox(); rotation.addItems(['0','90','180','270']); rotation.setCurrentText(self.media_settings.value('play/rotation','0')); form.addRow('Rotation (next playback)',rotation)
        form.addRow(QLabel('Adjustments preview on the playing video. Cancel restores the original settings.'))
        apply = QPushButton('Apply'); apply.clicked.connect(dialog.accept); form.addRow(apply)
        cancel=QPushButton('Cancel');cancel.clicked.connect(dialog.reject);form.addRow(cancel)
        if dialog.exec() == QDialog.Accepted:
            self.player.video_set_adjust_int(self.vlc.VideoAdjustOption.Enable, 1)
            for box, setting, scale, _ in controls: self.player.video_set_adjust_float(setting, box.value() / scale)
            self.player.video_set_scale(zoom.value() / 100); self.player.video_set_crop_geometry(None if crop.currentText()=='Auto' else crop.currentText())
            self.media_settings.setValue('play/rotation',rotation.currentText())
        else:
            for _,setting,_,original in controls: self.player.video_set_adjust_float(setting,original)
            self.player.video_set_adjust_int(self.vlc.VideoAdjustOption.Enable,enabled); self.player.video_set_scale(old_zoom);self.player.video_set_crop_geometry(old_crop or None)

    def preview_thumbnail(self, position):
        if self.player is None or self.active_path is None or self.thumbnail_process.state() != QProcess.NotRunning: return
        duration = self.player.get_length()
        if duration <= 0: return
        from converter import ffmpeg_binary
        seconds = max(0, min(duration / 1000, duration * position / 1000000))
        filename = str(Path(self.thumbnail_folder.name) / 'preview.png')
        self.thumbnail_request = (self.active_path, filename, seconds)
        self.thumbnail_process.start(ffmpeg_binary(), ['-hide_banner', '-loglevel', 'error', '-ss', str(seconds), '-i', str(self.active_path), '-frames:v', '1', '-vf', 'scale=192:-2', '-y', filename])

    def _thumbnail_finished(self, result, status):
        if result == 0 and self.thumbnail_request and self.thumbnail_request[0] == self.active_path:
            _, filename, seconds = self.thumbnail_request
            QToolTip.showText(QCursor.pos(), f'<img src="{Path(filename).as_uri()}"><br>{clock(round(seconds * 1000))}', self)

    def _equalizer(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Audio equalizer'); dialog.resize(670,370)
        form = QFormLayout(dialog)
        bands = []
        saved = json.loads(self.media_settings.value('play/equalizer', '[0,0,0,0,0,0,0,0,0,0]'))
        preset = QComboBox(); preset.addItems(['Custom','Flat','Bass boost','Treble boost','Vocal clarity']); form.addRow('Preset',preset)
        bank=QHBoxLayout()
        for i, hz in enumerate((60, 170, 310, 600, 1000, 3000, 6000, 12000, 14000, 16000)):
            column=QVBoxLayout(); band=QSlider(Qt.Vertical); band.setRange(-20,20); band.setValue(saved[i]); band.setTickPosition(QSlider.TicksBothSides); band.setTickInterval(10); band.setAccessibleName(f'{hz} Hz gain')
            readout=QLabel(f'{band.value():+} dB'); readout.setAlignment(Qt.AlignCenter); band.valueChanged.connect(lambda value,label=readout:label.setText(f'{value:+} dB'))
            label=QLabel(f'{hz/1000:g}k' if hz>=1000 else str(hz)); label.setAlignment(Qt.AlignCenter); column.addWidget(readout); column.addWidget(band,1,Qt.AlignHCenter); column.addWidget(label); bank.addLayout(column); bands.append(band)
        form.addRow(bank)
        presets = {'Custom':saved,'Flat':[0]*10,'Bass boost':[8,6,4,2,0,0,0,0,0,0],'Treble boost':[0,0,0,0,0,2,4,6,6,5],'Vocal clarity':[-3,-2,0,3,5,5,2,0,-2,-3]}
        preset.currentTextChanged.connect(lambda name: [band.setValue(value) for band,value in zip(bands,presets[name])])
        for band in bands: band.valueChanged.connect(lambda _: self._apply_equalizer([control.value() for control in bands]))
        apply = QPushButton('Apply and save custom preset')
        apply.clicked.connect(dialog.accept); form.addRow(apply)
        if dialog.exec() == QDialog.Accepted:
            values = [band.value() for band in bands]
            self.media_settings.setValue('play/equalizer', json.dumps(values))
            self._apply_equalizer(values)
        else: self._apply_equalizer(saved)

    def _apply_equalizer(self, values):
        eq = self.vlc.AudioEqualizer()
        for i, value in enumerate(values):
            eq.set_amp_at_index(value, i)
        self.player.set_equalizer(eq)

    def _shortcut_settings(self):
        dialog = QDialog(self); dialog.setWindowTitle('Playback shortcuts')
        form = QFormLayout(dialog)
        fields = {}
        for key, label in (('space','Play / pause'), ('m','Mute'), ('f','Fullscreen'), ('c','Aspect'), ('v','Subtitles'), ('b','Audio'), ('h','Faster'), ('g','Slower'), ('up','Volume up'), ('down','Volume down'), ('left','Seek back'), ('right','Seek forward')):
            field = QLineEdit(next((custom for custom, original in self.shortcuts.items() if original == key), key))
            fields[key] = field; form.addRow(label, field)
        apply = QPushButton('Save shortcuts'); apply.clicked.connect(dialog.accept); form.addRow(apply)
        if dialog.exec() == QDialog.Accepted:
            values = [field.text().strip().lower() for field in fields.values()]
            if any(not value for value in values) or len(set(values)) != len(values):
                QMessageBox.warning(self, 'Shortcuts', 'Enter unique non-empty keys.'); return
            self.shortcuts = dict(zip(values, fields))
            self.media_settings.setValue('play/shortcuts', json.dumps(self.shortcuts))

    def _repeat(self):
        if self.repeat_range:
            self.repeat_range = None; self.show_playback_notice('A–B repeat off'); return
        start, ok = QInputDialog.getInt(self, 'A–B repeat', 'Start (seconds)', max(0, self.player.get_time() // 1000), 0)
        if ok:
            end, ok = QInputDialog.getInt(self, 'A–B repeat', 'End (seconds)', start + 10, start + 1)
            if ok:
                self.repeat_range = (start * 1000, end * 1000); self.player.set_time(start * 1000)

    def _sleep(self):
        minutes, ok = QInputDialog.getInt(self, 'Sleep timer', 'Minutes (0 cancels)', 30, 0, 1440)
        if ok: self.sleep_deadline = time.monotonic() + minutes * 60 if minutes else 0

    def _snapshot(self):
        filename, _ = QFileDialog.getSaveFileName(self, 'Save video frame', 'frame.png', 'PNG (*.png)')
        if filename and self.player.video_take_snapshot(0, filename, 0, 0) != 0:
            QMessageBox.warning(self, 'Snapshot', 'No video frame is available.')

    def _gif_capture(self):
        if self.active_path is None: return
        seconds, ok = QInputDialog.getInt(self, 'GIF capture', 'Duration from current position (seconds)', 5, 1, 30)
        if not ok: return
        filename, _ = QFileDialog.getSaveFileName(self, 'Save GIF', 'clip.gif', 'GIF (*.gif)')
        if not filename: return
        from converter import ffmpeg_binary
        job = QProcess(self)
        job.finished.connect(lambda code, status: (QMessageBox.information(self,'GIF capture','Saved GIF') if code == 0 else QMessageBox.warning(self,'GIF capture','GIF encoding failed.'), job.deleteLater()))
        job.start(ffmpeg_binary(), ['-hide_banner','-loglevel','error','-ss',str(max(0,self.player.get_time())/1000),'-i',str(self.active_path),'-t',str(seconds),'-vf','fps=12,scale=480:-2:flags=lanczos','-y',filename])

    def _history(self):
        self.media_settings.beginGroup('play/files')
        paths = [json.loads(self.media_settings.value(key, '{}')).get('path') for key in self.media_settings.childKeys()]
        self.media_settings.endGroup()
        paths = [path for path in paths if path and Path(path).is_file()]
        if paths:
            path, ok = QInputDialog.getItem(self, 'Playback history', 'Open a recent file', paths, 0, False)
            if ok: self.add_media([path])

    def _mute(self, muted):
        if self.player is not None:
            self.player.audio_set_mute(muted)
        icon_button(self.mute, "Unmute (M)" if muted else "Mute (M)", "mute" if muted else "volume")

    def _theme(self, *_):
        p = palette()
        bg, card, ink, muted, border = (p[key] for key in ('bg', 'card', 'ink', 'muted', 'border'))
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {bg}; color: {ink}; font-family: 'Segoe UI', 'SF Pro Text'; font-size: 13px; }}
            QLabel#title {{ font-size: 17px; font-weight: 650; }}
            QPushButton, QComboBox {{ background: {card}; color: {ink}; border: 1px solid {border}; border-radius: 3px; padding: 4px 6px; min-height: 22px; }}
            QPushButton:hover, QComboBox:hover {{ background: {p['hover']}; border-color: #ffdd22; }}
            QPushButton:focus, QComboBox:focus, QListWidget:focus {{ border: 2px solid #ffdd22; }}
            QPushButton:disabled {{ color: #69695f; border-color: transparent; }}
            QComboBox QAbstractItemView, QListWidget {{ background: {card}; color: {ink}; border: 1px solid {border}; border-radius: 3px; }}
            QListWidget::item {{ color: {ink}; }}
            QListWidget::item:selected {{ background: {p['hover']}; color: {ink}; }}
            QSpinBox {{ background: {card}; color: {ink}; border: 1px solid {border}; border-radius: 3px; padding: 3px; }}
            QSlider::groove:horizontal {{ height: 6px; background: {border}; border-radius: 3px; }}
            QSlider::handle:horizontal {{ width: 16px; margin: -5px 0; border-radius: 8px; background: #ffdd22; }}
            QStatusBar {{ color: {muted}; }}
            QWidget#videoSurface {{ background: #000000; }}
            QPushButton[iconName] {{ min-height: 0; padding: 4px; background: transparent; border-color: transparent; border-radius: 3px; }}
            QPushButton[iconName]:hover, QPushButton[iconName]:checked {{ background: {p['hover']}; border-color: #ffdd22; }}
            QPushButton[iconName]:pressed {{ background: #75671d; }}
            QPushButton#playButton {{ background: #ffdd22; border-radius: 16px; }}
            QPushButton#playButton:hover {{ background: #fff176; }}
        """)
        for button in self.findChildren(QPushButton):
            name = button.property("iconName")
            if name:
                button.setIcon(icon(name, "#0b0b0b" if button.objectName() == "playButton" else p['accent']))

    def open_files(self):
        if self.player is None:
            return
        names, _ = QFileDialog.getOpenFileNames(self, "Open media", "", "Media files (*.mp4 *.mkv *.mov *.avi *.webm *.mp3 *.wav *.flac *.ogg *.m4a *.aac *.mpeg *.mpg *.aiff *.wma *.wmv *.m4v);;All files (*)")
        if names:
            self.add_media(names)

    def add_media(self, names, autoplay=True):
        self.scan_requests.append((list(names), autoplay))
        if self.scanner is None:
            self._scan_next()

    def _scan_next(self):
        if not self.scan_requests:
            self.scanner = None
            return
        names, autoplay = self.scan_requests.pop(0)
        self.scanner = MediaScanner(names, autoplay, self)
        generation = self.scan_generation
        self.scanner.ready.connect(lambda files, play: self._append_media(files, play) if generation == self.scan_generation else None)
        self.scanner.failed.connect(lambda error: QMessageBox.warning(self, 'Cannot read playlist', error))
        self.scanner.finished.connect(self.scanner.deleteLater)
        self.scanner.finished.connect(self._scan_next)
        self.statusBar().showMessage('Scanning local media…')
        self.scanner.start()

    def _append_media(self, files, autoplay):
        if not files:
            self.statusBar().showMessage('No supported local media found.')
            return
        start = len(self.files)
        self.files.extend(files)
        for path in files:
            item = QListWidgetItem(path.name)
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.playlist.addItem(item)
        if self._pip_state is None and not self.isFullScreen() and not getattr(self, '_react_shell', False):
            self.playlist_toggle.setChecked(True)
        self.queue_count.setText(f'{len(self.files)} tracks')
        if autoplay:
            self._play(start)
        else:
            self.statusBar().showMessage(f'Added {len(files)} tracks to playlist')

    def enqueue_files(self):
        names, _ = QFileDialog.getOpenFileNames(self, 'Add to playlist', '', 'Media and playlists (*' + ' *'.join(MEDIA_EXTENSIONS) + ' *.m3u *.m3u8);;All files (*)')
        if names:
            self.add_media(names, autoplay=False)

    def add_folder(self):
        name = QFileDialog.getExistingDirectory(self, 'Add folder to playlist')
        if name:
            self.add_media([name], autoplay=False)

    def open_playlist(self):
        name, _ = QFileDialog.getOpenFileName(self, 'Open playlist', '', 'M3U playlists (*.m3u *.m3u8)')
        if name:
            self.add_media([name])

    def save_playlist(self):
        from play_queue import save_playlist
        if not self.files:
            self.statusBar().showMessage('Add media before saving a playlist.')
            return
        name, _ = QFileDialog.getSaveFileName(self, 'Save playlist', 'Playlist.m3u8', 'UTF-8 playlist (*.m3u8)')
        if name:
            try:
                if Path(name).suffix.lower() not in ('.m3u', '.m3u8'):
                    name += '.m3u8'
                save_playlist(name, self.files)
                self.statusBar().showMessage('Playlist saved: ' + name)
            except OSError as error:
                QMessageBox.warning(self, 'Cannot save playlist', str(error))

    def _before_reorder(self, *_):
        self._playing_item = self.playlist.item(self.index) if self.index >= 0 else None

    def _after_reorder(self, *_):
        self.files = [Path(self.playlist.item(i).data(Qt.UserRole)) for i in range(self.playlist.count())]
        self.index = self.playlist.row(self._playing_item) if self._playing_item is not None else -1

    def move_selected(self, delta):
        rows = sorted(self.playlist.row(item) for item in self.playlist.selectedItems())
        if not rows or rows[0] + delta < 0 or rows[-1] + delta >= len(self.files):
            return
        self._before_reorder()
        for row in (rows if delta < 0 else reversed(rows)):
            item = self.playlist.takeItem(row)
            self.playlist.insertItem(row + delta, item)
            item.setSelected(True)
        self._after_reorder()

    def remove_selected(self):
        rows = sorted((self.playlist.row(item) for item in self.playlist.selectedItems()), reverse=True)
        if not rows:
            return
        self._before_reorder()
        removed_current = self.index in rows
        if removed_current:
            self.stop()
            self._playing_item = None
        for row in rows:
            self.playlist.takeItem(row)
        self._after_reorder()
        self.queue_count.setText(f'{len(self.files)} tracks')

    def clear_playlist(self):
        self.scan_generation += 1
        if self.scanner is not None:
            self.scanner.requestInterruption()
        self.scan_requests.clear()
        self.stop()
        self.index = -1
        self.files.clear()
        self.playlist.clear()
        self.queue_count.setText('0 tracks')

    def _play(self, index):
        if self.close_after_stop or not 0 <= index < len(self.files):
            return
        if self.stop_worker is not None:
            if self.after_stop is None:
                self.after_stop = lambda: self._play(index)
            return
        if self.player is None:
            return
        path = self.files[index]
        if not path.is_file():
            self.statusBar().showMessage(f"File is no longer available: {path.name}")
            return
        if self.active_path is not None:
            self._stop_player(lambda: self._play(index))
            return
        self._cancel_seek()
        self.index = index
        self.active_path = path
        self.external_subtitle = None
        self.repeat_range = None
        preferences = self._media_preferences(path)
        if 'speed' in preferences:
            speed_index = self.speed.findData(preferences.pop('speed'))
            if speed_index >= 0: self.speed.setCurrentIndex(speed_index)
        if 'aspect' in preferences: self.aspect.setCurrentIndex(preferences.pop('aspect'))
        if 'audio_delay' in preferences: self.audio_sync.setValue(preferences.pop('audio_delay'))
        if 'subtitle_delay' in preferences: self.subtitle_sync.setValue(preferences.pop('subtitle_delay'))
        self.pending_resume = preferences or None
        media = self.instance.media_new_path(str(path))
        if sys.platform == "win32":
            mode = 'any' if self.media_settings.value('play/hardware_decode', False, type=bool) else 'none'
            media.add_option(':avcodec-hw=' + mode)
        rotation = self.media_settings.value('play/rotation','0')
        if rotation != '0':
            media.add_option(':video-filter=transform'); media.add_option(':transform-type='+rotation)
        self.player.set_media(media)
        handle = int(self.surface.winId())
        if sys.platform == "win32":
            self.player.set_hwnd(handle)
        elif sys.platform == "darwin":
            self.player.set_nsobject(handle)
        self.player.play()
        self.player.set_rate(self.speed.currentData())
        self._volume_changed(self.volume.value())
        self.player.audio_set_mute(self.mute.isChecked())
        self.player.video_set_aspect_ratio(self.aspect.currentData())
        self.player.audio_set_delay(self.audio_sync.value() * 1000)
        self.player.video_set_spu_delay(self.subtitle_sync.value() * 1000)
        self._last_state = None
        self.playlist.setCurrentRow(index)
        self.statusBar().showMessage(path.name)
        QTimer.singleShot(700, self._tracks)

    def toggle(self):
        if self.player is None:
            return
        if self.player.is_playing():
            self.player.pause()
        elif self.active_path is None and 0 <= self.index < len(self.files):
            self.active_path = self.files[self.index]
            self.player.play()
        elif self.index >= 0:
            self.player.play()
        elif self.files:
            self._play(0)

    def stop(self):
        if self.player is None:
            return
        self._stop_player()
        self.seek.setValue(0)
        self.time_label.setText("00:00:00 / 00:00:00")
        icon_button(self.play_button, "Play (Space)", "play")

    def _stop_player(self, after=None):
        if self.player is None or self.active_path is None:
            if after is not None:
                after()
            return
        self._remember()
        self._cancel_seek()
        self.active_path = None
        self.pending_resume = None
        self.restore_paused = False
        self.repeat_range = None
        if sys.platform != "win32":
            self.player.stop()
            if after is not None:
                after()
            return
        # VLC can synchronously wait for its child HWND to shut down. Keep
        # the GUI event loop and the video surface alive until it finishes.
        self.after_stop = after
        self.stop_worker = PlaybackStop(self.player, self)
        self.player = None
        self._enable_playback(False)
        self.stop_worker.finished.connect(self._player_stopped)
        self.stop_worker.start()

    def _player_stopped(self):
        worker, self.stop_worker = self.stop_worker, None
        self.player = worker.player
        worker.deleteLater()
        self._enable_playback(True)
        after, self.after_stop = self.after_stop, None
        if after is not None:
            after()
        if self.close_after_stop:
            self.close_after_stop = False
            self.close()

    def previous(self):
        if self.files:
            self._play((self.index - 1) % len(self.files))

    def next(self):
        if self.files:
            choices = [i for i in range(len(self.files)) if i != self.index]
            self._play(random.choice(choices) if self.shuffle.isChecked() and choices else (self.index + 1) % len(self.files))

    def fullscreen(self):
        self.exit_pip()
        if self.isFullScreen():
            self.exit_fullscreen()
            return
        self._fullscreen_state = self.windowState()
        self._mouse_position = QCursor.pos()
        self.controls_activity()
        self._options_visible = self.options_scroll.isVisible()
        self._playlist_visible = self.playlist.isVisible()
        self._fullscreen_margins = self.centralWidget().layout().contentsMargins()
        for widget in (self.heading, self.playlist, self.playlist_tools, self.options_scroll, self.options_toggle):
            widget.hide()
        self.centralWidget().layout().setContentsMargins(0, 0, 0, 0)
        self.statusBar().hide()
        icon_button(self.fullscreen_button, "Exit fullscreen (Escape)", "restore")
        self.showFullScreen()

    def exit_fullscreen(self):
        if not self.isFullScreen():
            return
        self.setWindowState(self._fullscreen_state or Qt.WindowNoState)
        for widget in (self.heading, self.options_toggle):
            widget.setVisible(not getattr(self, '_react_shell', False))
        self.playlist.setVisible(self._playlist_visible)
        self.playlist_tools.setVisible(self._playlist_visible)
        self.options_scroll.setVisible(self._options_visible)
        self.centralWidget().layout().setContentsMargins(self._fullscreen_margins)
        self.statusBar().setVisible(not getattr(self, '_react_shell', False))
        icon_button(self.fullscreen_button, "Fullscreen (F11)", "fullscreen")
        self._show_controls(True)

    def picture_in_picture(self):
        if self._pip_state is not None:
            self.exit_pip()
            return
        self.exit_fullscreen()
        self._show_controls(True)
        self.winId()  # Create the native window before updating its topmost hint.
        hidden = [self.heading, self.time_label, self.playlist, self.playlist_tools,
                  self.options_scroll, self.options_toggle, self.playlist_toggle,
                  self.volume, self.volume_label, self.loop, self.statusBar(),
                  *(self.transport_buttons[name] for name in ('Open', 'Stop', 'Fullscreen'))]
        self._pip_state = (self.saveGeometry(), self.windowHandle().flags(),
                           self.minimumSize(), self.surface.minimumHeight(),
                           self.centralWidget().layout().contentsMargins(),
                           [(widget, not widget.isHidden()) for widget in hidden])
        for widget in hidden:
            widget.hide()
        self.showNormal()
        # QWindow updates the native hint without reparenting/recreating the VLC surface.
        self.windowHandle().setFlag(Qt.WindowStaysOnTopHint, True)
        self.setMinimumSize(320, 180)
        self.surface.setMinimumHeight(90)
        self.centralWidget().layout().setContentsMargins(6, 6, 6, 6)
        self.resize(480, 300)
        screen = self.screen().availableGeometry()
        self.move(max(screen.left(), screen.right() - self.frameGeometry().width() - 16),
                  max(screen.top(), screen.bottom() - self.frameGeometry().height() - 16))
        self.setWindowTitle('Play · Picture in Picture · Drunk Peanuts')
        self.pip_button.setChecked(True)
        icon_button(self.pip_button, 'Exit Picture in Picture (Escape)', 'restore')
        self.raise_()

    def exit_pip(self):
        if self._pip_state is None:
            return
        geometry, flags, minimum, surface_height, margins, visibility = self._pip_state
        self._pip_state = None
        self.windowHandle().setFlags(flags)
        self.setMinimumSize(minimum)
        self.surface.setMinimumHeight(surface_height)
        self.centralWidget().layout().setContentsMargins(margins)
        for widget, visible in visibility:
            widget.setVisible(visible)
        self.restoreGeometry(geometry)
        self.setWindowTitle('Play · Drunk Peanuts')
        self.pip_button.setChecked(False)
        icon_button(self.pip_button, 'Picture in Picture (Ctrl+Shift+P)', 'pip')

    def escape_view(self):
        if self._pip_state is not None:
            self.exit_pip()
        else:
            self.exit_fullscreen()

    def _show_controls(self, visible):
        self.controls_visible = visible
        if getattr(self, '_react_shell', False):return
        for widget in (self.seek, self.time_label, self.transport, self.volume_controls):
            widget.setVisible(visible)

    def controls_activity(self):
        self._controls_until = time.monotonic() + 5
        self._show_controls(True)

    def hide_controls(self):
        self._mouse_position = QCursor.pos()
        self._controls_until = 0
        self._cursor_until = 0
        self.playback_notice_until = 0
        self._show_controls(False)

    def keyPressEvent(self,event):
        if not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier) and self.playback_shortcut(QKeySequence(event.key()).toString()):
            event.accept()
        else:
            self.controls_activity()
            super().keyPressEvent(event)

    def playback_shortcut(self, key):
        key = key.lower().replace('arrow', '')
        if key in self.shortcuts:
            key = self.shortcuts[key]
        elif key in self.shortcuts.values():
            return False
        if key not in ('c','a','h','g','up','down'):
            self.controls_activity()
        if key in ('f','f11'):self.fullscreen()
        elif key == 'escape':self.escape_view()
        elif self.player is None:return False
        elif key in (' ','space'):self.toggle()
        elif key == 'm':self.mute.click()
        elif key in ('c','a','v','b'):
            combo = self.aspect if key in ('c','a') else self.subtitles if key == 'v' else self.audio
            choices = [i for i in range(combo.count()) if key != 'b' or combo.itemData(i) != -1]
            if choices:
                current = choices.index(combo.currentIndex()) if combo.currentIndex() in choices else -1
                combo.setCurrentIndex(choices[(current + 1) % len(choices)])
                if key in ("c", "a"):
                    self.show_playback_notice(f"Aspect ratio {combo.currentText()}")
                else:
                    self.statusBar().showMessage(f'{"Subtitles" if key == "v" else "Audio"}: {combo.currentText()}', 3000)
        elif key in ('h','g'):
            rate = max(.25, min(4, self.speed.currentData() + (.5 if key == 'h' else -.5)))
            self.speed.setCurrentIndex(self.speed.findData(rate))
            self.show_playback_notice(f'Speed {rate:g}×')
        elif key in ('up','down'):
            self.volume.setValue(self.volume.value() + (5 if key == 'up' else -5))
            self.show_playback_notice(f'Volume {self.volume.value()}%')
        elif key in ('right','left'):self._skip(10000 if key == 'right' else -10000)
        else:return False
        return True

    def show_playback_notice(self, message):
        self.playback_notice = message
        self.playback_notice_until = time.monotonic() + 1.8

    def _fullscreen_controls(self):
        position = QCursor.pos()
        if position != self._mouse_position:
            self._mouse_position = position
            if self.isActiveWindow() and self.rect().contains(self.mapFromGlobal(position)):
                self._cursor_until = time.monotonic() + 5
                self.controls_activity()
        hidden = self.isActiveWindow() and time.monotonic() > self._cursor_until
        cursor = Qt.BlankCursor if hidden else Qt.ArrowCursor
        if self.surface.cursor().shape() != cursor:
            self.surface.setCursor(cursor)
        if hasattr(self, "frontend") and self.frontend.cursor().shape() != cursor:
            self.frontend.setCursor(cursor)
        if time.monotonic() > self._controls_until:
            self._show_controls(False)

    def _skip(self, delta):
        if self.player is None or self.index < 0:
            return
        current = self.seek_target
        if current is None:
            current = self.player.get_time()
        if current >= 0:
            self._queue_seek(current + delta)

    def _seek(self):
        if self.player is not None and self.index >= 0:
            duration = self.player.get_length()
            if duration > 0:
                self._queue_seek(round(duration * self.seek.value() / 1000))
        self.seeking = False

    def _queue_seek(self, target):
        duration = self.player.get_length()
        if duration > 0 and self.player.get_state() in (self.vlc.State.Playing, self.vlc.State.Paused) and self.player.is_seekable():
            self.seek_target = max(0, min(duration - 1, target))
            if not self.seek_timer.isActive():
                self.seek_timer.start(90)

    def _cancel_seek(self):
        self.seek_timer.stop()
        self.seek_target = None

    def _commit_seek(self):
        target, self.seek_target = self.seek_target, None
        if (target is not None and self.player is not None and self.index >= 0 and
                self.player.get_state() in (self.vlc.State.Playing, self.vlc.State.Paused) and self.player.is_seekable()):
            self.player.set_time(target)

    def _tracks(self):
        if self.player is None:
            return
        # Reapply after output creation; VLC can reset an early volume request.
        self._volume_changed(self.volume.value())
        self.player.audio_set_mute(self.mute.isChecked())
        self.subtitles.blockSignals(True)
        self.subtitles.clear()
        self.subtitles.addItem("Off", -1)
        tracks = self.player.video_get_spu_description() or []
        for track_id, name in tracks:
            if track_id != -1:
                self.subtitles.addItem(name.decode(errors="replace") if isinstance(name, bytes) else str(name), track_id)
        self.subtitles.setCurrentIndex(max(0, self.subtitles.findData(self.player.video_get_spu())))
        self.subtitles.blockSignals(False)
        self.audio.blockSignals(True)
        self.audio.clear()
        for track_id, name in self.player.audio_get_track_description() or []:
            self.audio.addItem(name.decode(errors="replace") if isinstance(name, bytes) else str(name), track_id)
        self.audio.setCurrentIndex(max(0, self.audio.findData(self.player.audio_get_track())))
        self.audio.blockSignals(False)

    def _subtitle(self):
        if self.subtitles.currentData() is not None:
            self.player.video_set_spu(self.subtitles.currentData())

    def _audio(self):
        if self.audio.currentData() is not None:
            self.player.audio_set_track(self.audio.currentData())

    def _devices(self):
        self.devices.blockSignals(True)
        self.devices.clear()
        self.devices.addItem("System default", None)
        head = self.player.audio_output_device_enum()
        device = head
        try:
            while device:
                entry = device.contents
                device_id = entry.device.decode(errors="replace") if entry.device else ""
                name = entry.description.decode(errors="replace") if entry.description else device_id
                if device_id:
                    self.devices.addItem(name, device_id)
                device = entry.next
        finally:
            if head:
                self.vlc.libvlc_audio_output_device_list_release(head)
        current = self.player.audio_output_device_get()
        if current:
            current = current.decode(errors="replace") if isinstance(current, bytes) else current
            self.devices.setCurrentIndex(max(0, self.devices.findData(current)))
        self.devices.blockSignals(False)

    def _device(self):
        device = self.devices.currentData()
        if self.player is not None:
            self.player.audio_output_device_set(None, device)

    def load_subtitles(self):
        name, _ = QFileDialog.getOpenFileName(self, "Load subtitles", "", "Subtitle files (*.srt *.ass *.ssa *.sub *.vtt *.txt);;All files (*)")
        if name and self.index >= 0 and self.player is not None:
            path = Path(name).resolve()
            if not path.is_file() or self.player.add_slave(self.vlc.MediaSlaveType.subtitle, path.as_uri(), True) != 0:
                QMessageBox.warning(self, "Play", "Could not attach subtitles. Check that the file is available and try a valid SRT, ASS or VTT file while a video is open.")
                return
            self.statusBar().showMessage(f"Loading subtitles: {path.name}", 3000)
            self.external_subtitle = path
            QTimer.singleShot(300, self._tracks)

    def _refresh(self):
        self._fullscreen_controls()
        if self.player is None or self.index < 0:
            return
        state = self.player.get_state()
        changed = state != self._last_state
        self._last_state = state
        if changed:
            icon_button(self.play_button, "Pause (Space)" if state == self.vlc.State.Playing else "Play (Space)",
                        "pause" if state == self.vlc.State.Playing else "play")
        if changed and state == self.vlc.State.Playing:
            self._tracks()
        if changed and state == self.vlc.State.Error:
            self.statusBar().showMessage("Could not play this file. It may be damaged or use an unsupported codec.")
        duration = self.player.get_length()
        elapsed = self.player.get_time()
        if state == self.vlc.State.Playing and duration > 0 and self.pending_resume is not None:
            self._restore_preferences()
        if state == self.vlc.State.Playing and duration > 0 and self.restore_paused:
            self.restore_paused=False; self.player.set_pause(1)
        if state in (self.vlc.State.Playing, getattr(self.vlc.State, 'Paused', None)) and time.monotonic() - self.last_saved > 5:
            self._remember()
            self.last_saved = time.monotonic()
        if self.repeat_range and state == self.vlc.State.Playing and elapsed >= self.repeat_range[1]:
            self.player.set_time(self.repeat_range[0])
        if self.sleep_deadline and time.monotonic() >= self.sleep_deadline:
            self.sleep_deadline = 0
            self.stop()
        self.time_label.setText(f"{clock(elapsed)} / {clock(duration)}")
        if duration > 0 and not self.seeking:
            self.seek.setValue(max(0, min(1000, int(elapsed * 1000 / duration))))
        if changed and state == self.vlc.State.Ended:
            self._remember(finished=True)
            if self.loop.isChecked():
                self._play(self.index)
            elif self.index + 1 < len(self.files):
                self._play(self.index + 1)

    def closeEvent(self, event):
        if self.scanner is not None:
            self.scanner.requestInterruption()
            self.scan_requests.clear()
            self.scanner.finished.connect(self.close)
            event.ignore()
            return
        if self.stop_worker is not None or (sys.platform == "win32" and self.active_path is not None):
            self.close_after_stop = True
            if self.stop_worker is None:
                self._stop_player()
            event.ignore()
            return
        self.exit_fullscreen()
        self.exit_pip()
        self.options_scroll.hide()
        self.options_toggle.setChecked(False)
        self.timer.stop()
        self._cancel_seek()
        if self.thumbnail_process.state() != QProcess.NotRunning:
            self.thumbnail_process.kill(); self.thumbnail_process.waitForFinished(1000)
        self._stop_player()
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "timer"):
            self.timer.start(300)
