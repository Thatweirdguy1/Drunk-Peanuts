"""PC playback controls without requiring a media file."""

import os
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from watchit import WatchIT
from PySide6.QtCore import Qt, QSettings


class WatchITTest(unittest.TestCase):
    def test_windows_software_decoder_uses_separate_frame_buffers(self):
        from watchit import create_playback_engine

        settings = MagicMock()
        settings.value.side_effect = lambda key, default, **kwargs: default
        with patch("watchit.sys.platform", "win32"), patch("watchit.vlc_runtime") as runtime:
            create_playback_engine(settings)

        options = runtime.return_value.Instance.call_args.args
        self.assertIn("--avcodec-hw=none", options)
        self.assertIn("--no-avcodec-dr", options)

    def test_subtitle_preview_controls_persist_validated_preferences(self):
        from PySide6.QtWidgets import QDialog,QFontComboBox,QSlider,QLabel
        from watchit import subtitle_preferences
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'play.ini'),QSettings.IniFormat)
            settings.setValue('play/subtitle/freetype-color','invalid')
            self.assertEqual(subtitle_preferences(settings)['freetype-color'],0xffffff)
            with patch('watchit.QSettings',return_value=settings):
                window=WatchIT(engine=(MagicMock(),MagicMock(),MagicMock()));window.timer.stop()
                try:
                    def customize(dialog):
                        self.assertIsNotNone(dialog.findChild(QFontComboBox))
                        self.assertTrue(any(label.pixmap() and not label.pixmap().isNull() for label in dialog.findChildren(QLabel)))
                        dialog.findChildren(QSlider)[0].setValue(175)
                        return QDialog.Accepted
                    with patch.object(QDialog,'exec',customize),patch.object(window,'_reload_subtitle_engine') as reload:
                        window._subtitle_appearance(); reload.assert_called_once()
                    self.assertEqual(subtitle_preferences(settings)['sub-text-scale'],175)
                finally:window.close()

    def test_new_media_has_no_delayed_default_restore(self):
        QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'play.ini'),QSettings.IniFormat)
            with patch('watchit.QSettings',return_value=settings):
                window=WatchIT(engine=(MagicMock(),MagicMock(),MagicMock()));window.timer.stop()
                try:
                    clip=Path(folder)/'new.mp4';clip.touch();window.files=[clip]
                    window._play(0)
                    window.speed.setCurrentIndex(window.speed.findData(1.5))
                    self.assertIsNone(window.pending_resume)
                    self.assertEqual(window.speed.currentData(),1.5)
                finally:window.close()

    def test_per_file_resume_is_saved_and_restored(self):
        app = QApplication.instance() or QApplication([])
        player, vlc = MagicMock(), MagicMock()
        with tempfile.TemporaryDirectory() as folder:
            settings = QSettings(str(Path(folder) / 'play.ini'), QSettings.IniFormat)
            with patch('watchit.QSettings', return_value=settings):
                window = WatchIT(engine=(vlc, MagicMock(), player))
                window.timer.stop()
                try:
                    path = Path(folder) / 'clip.mp4'
                    window.active_path = path
                    player.get_state.return_value = vlc.State.Playing
                    player.get_time.return_value = 12345
                    player.get_length.return_value = 50000
                    window.speed.setCurrentIndex(window.speed.findData(1.5))
                    window._remember()
                    window.pending_resume = window._media_preferences(path)
                    self.assertEqual(window.pending_resume['position'], 12345)
                    window._restore_preferences()
                    player.set_time.assert_called_with(12345)
                    self.assertEqual(window.speed.currentData(), 1.5)
                    window._remember(finished=True)
                    self.assertEqual(window._media_preferences(path)['position'], 0)
                finally:
                    window.close()

    def test_external_subtitles_use_encoded_uri_and_zero_means_success(self):
        app=QApplication.instance() or QApplication([])
        player=MagicMock();vlc=MagicMock();window=WatchIT(engine=(vlc,MagicMock(),player));window.timer.stop();window.index=0
        try:
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/'Hindi हिन्दी #1.srt';path.write_text('1\n00:00:00,000 --> 00:00:10,000\nLocal captions\n',encoding='utf-8')
                with patch('watchit.QFileDialog.getOpenFileName',return_value=(str(path),'')),patch('watchit.QMessageBox.warning') as warning,patch('watchit.QTimer.singleShot') as refresh:
                    player.add_slave.return_value=0
                    window.load_subtitles()
                    player.add_slave.assert_called_once_with(vlc.MediaSlaveType.subtitle,path.resolve().as_uri(),True)
                    player.video_set_subtitle_file.assert_not_called();warning.assert_not_called()
                    refresh.assert_called_once_with(300,window._tracks)
                    player.video_get_spu_description.return_value=[(-1,b'Off'),(7,b'External captions')]
                    player.video_get_spu.return_value=7
                    player.event_manager().event_attach.call_args.args[1](None)
                    app.processEvents()
                    self.assertEqual(window.subtitles.currentData(),7)
                    refresh.reset_mock();player.add_slave.return_value=-1
                    window.load_subtitles();warning.assert_called_once();refresh.assert_not_called()
        finally:window.close()

    def test_playback_shortcuts_cycle_tracks_and_clamp_speed_volume_and_seek(self):
        app=QApplication.instance() or QApplication([])
        player=MagicMock();window=WatchIT(engine=(MagicMock(),MagicMock(),player));window.timer.stop()
        try:
            from PySide6.QtTest import QTest
            QTest.keyClick(window,Qt.Key_H);self.assertEqual(window.speed.currentData(),1.5)
            window.playback_shortcut('g');self.assertEqual(window.speed.currentData(),1)
            window.speed.setCurrentIndex(window.speed.findData(1.25));window.playback_shortcut('H')
            self.assertEqual(window.speed.currentData(),1.75);player.set_rate.assert_called_with(1.75)
            for _ in range(10):window.playback_shortcut('h')
            self.assertEqual(window.speed.currentData(),4)
            for _ in range(10):window.playback_shortcut('g')
            self.assertEqual(window.speed.currentData(),.25)
            window.volume.setValue(198);window.playback_shortcut('ArrowUp');self.assertEqual(window.volume.value(),200)
            window.volume.setValue(2);window.playback_shortcut('ArrowDown');self.assertEqual(window.volume.value(),0)
            window.index=0;player.is_seekable.return_value=True;player.get_length.return_value=90000
            player.get_state.return_value=window.vlc.State.Playing
            for start, key, target in ((5000, 'Left', 0), (85000, 'ArrowRight', 89999)):
                player.get_time.return_value = start
                window.playback_shortcut(key)
                self.assertEqual(window.seek_target, target)
                self.assertTrue(window.seek_timer.isActive())
                window.seek_timer.stop()
                window._commit_seek()
                player.set_time.assert_called_with(target)
            for key in ('c','a'):
                start=window.aspect.currentIndex()
                for _ in range(window.aspect.count()):window.playback_shortcut(key)
                self.assertEqual(window.aspect.currentIndex(),start)
            for combo in (window.subtitles,window.audio):
                combo.addItem('Off',-1);combo.addItem('English',1);combo.addItem('Hindi',2);combo.setCurrentIndex(0)
            for value in (1,2,-1):
                window.playback_shortcut('v');self.assertEqual(window.subtitles.currentData(),value)
                player.video_set_spu.assert_called_with(value)
            for value in (1,2,1):
                window.playback_shortcut('b');self.assertEqual(window.audio.currentData(),value)
                player.audio_set_track.assert_called_with(value)
            with patch.object(window,'fullscreen') as fullscreen:
                for key in ('f','F11'):window.playback_shortcut(key)
                self.assertEqual(fullscreen.call_count,2)
            self.assertFalse(window.playback_shortcut('x'))
        finally:window.close()

    def test_adjustment_shortcuts_keep_controls_hidden(self):
        app = QApplication.instance() or QApplication([])
        window = WatchIT(engine=(MagicMock(), MagicMock(), MagicMock()))
        window.timer.stop()
        try:
            window.hide_controls()
            for key, expected in [('Up', 'Volume 105%'), ('H', 'Speed 1.5×'), ('A', 'Aspect ratio 16:9')]:
                window.playback_shortcut(key)
                self.assertEqual(window.playback_notice, expected)
                self.assertFalse(window.controls_visible)
                self.assertEqual(window._cursor_until, 0)
        finally:
            window.close()

    def test_single_custom_control_survives_settings_reload(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'play.ini';path.write_text('[play]\nbottomControls=speed\n',encoding='utf-8')
            with patch('watchit.QSettings',return_value=QSettings(str(path),QSettings.IniFormat)):
                window=WatchIT(engine=(MagicMock(),MagicMock(),MagicMock()))
                try:self.assertEqual(window.bottom_controls,['speed'])
                finally:window.close()

    def test_controls_expire_after_five_seconds_and_manual_hide_works_paused(self):
        app=QApplication.instance() or QApplication([])
        window=WatchIT(engine=(MagicMock(),MagicMock(),MagicMock()));window.timer.stop();window._react_shell=True
        try:
            with patch('watchit.time.monotonic',return_value=100),patch('watchit.QCursor.pos',return_value=window._mouse_position):
                window.controls_activity();self.assertEqual(window._controls_until,105)
                with patch('watchit.time.monotonic',return_value=104.9):window._fullscreen_controls();self.assertTrue(window.controls_visible)
                with patch('watchit.time.monotonic',return_value=105.1):window._fullscreen_controls();self.assertFalse(window.controls_visible)
                window.controls_activity();self.assertTrue(window.controls_visible)
                window.player.is_playing.return_value=False
                window.hide_controls();window._fullscreen_controls();self.assertFalse(window.controls_visible)
                window.controls_activity();self.assertTrue(window.controls_visible)
                with patch('watchit.time.monotonic',return_value=106):window._fullscreen_controls();self.assertFalse(window.controls_visible)
        finally:window.close()

    def test_boost_and_pip_keep_player_surface_queue_and_restore_layout(self):
        app = QApplication.instance() or QApplication([])
        player = MagicMock()
        window = WatchIT(engine=(MagicMock(), MagicMock(), player))
        window.timer.stop()
        window.resize(780, 540)
        window.show()
        window.playlist_toggle.setChecked(True)
        app.processEvents()
        window.volume.setValue(200)
        player.audio_set_volume.assert_called_with(200)
        self.assertEqual(window.volume_label.text(), '200%')
        self.assertEqual((window.volume.minimum(), window.volume.maximum()), (0, 200))
        surface, native_window = int(window.surface.winId()), int(window.winId())
        size = window.size()
        flags = window.windowHandle().flags()
        files = window.files
        try:
            window.picture_in_picture()
            app.processEvents()
            self.assertTrue(window.windowHandle().flags() & Qt.WindowStaysOnTopHint)
            self.assertLessEqual(window.width(), 500)
            self.assertFalse(window.playlist.isVisible())
            self.assertFalse(window.volume.isVisible())
            self.assertTrue(window.pip_button.isVisible())
            self.assertTrue(window.mute.isVisible())
            self.assertEqual(int(window.surface.winId()), surface)
            self.assertEqual(int(window.winId()), native_window)
            window.escape_view()
            app.processEvents()
            self.assertEqual(window.windowHandle().flags(), flags)
            self.assertEqual(window.size(), size)
            self.assertTrue(window.playlist.isVisible())
            self.assertTrue(window.volume.isVisible())
            self.assertEqual(window.volume.value(), 200)
            self.assertIs(window.files, files)
            player.stop.assert_not_called()
            player.play.assert_not_called()
            player.set_media.assert_not_called()
            window.playlist_toggle.setChecked(False)
            window.picture_in_picture()
            window._append_media([Path('queued while in PiP.mp4').resolve()], False)
            self.assertTrue(window.playlist.isHidden())
            self.assertTrue(window.playlist_tools.isHidden())
            window.exit_pip()
            self.assertFalse(window.playlist_toggle.isChecked())
            self.assertTrue(window.playlist.isHidden())
            window.fullscreen()
            window.picture_in_picture()
            self.assertFalse(window.isFullScreen())
            self.assertIsNotNone(window._pip_state)
            window.fullscreen()
            self.assertIsNone(window._pip_state)
            self.assertTrue(window.isFullScreen())
            window.escape_view()
            window.showMaximized()
            app.processEvents()
            window.picture_in_picture()
            window.escape_view()
            self.assertTrue(window.isMaximized())
        finally:
            window.close()

    @unittest.skipUnless((sys.platform == "win32" and (Path(os.environ.get("ProgramFiles", "")) / "VideoLAN/VLC/libvlc.dll").is_file()) or
                         (sys.platform == "darwin" and Path("/Applications/VLC.app/Contents/MacOS/lib/libvlc.dylib").is_file()),
                         "Source playback test needs installed VLC")
    def test_sync_and_device_controls(self):
        app = QApplication.instance() or QApplication([])
        window = WatchIT()
        self.assertGreaterEqual(window.devices.count(), 1)
        with patch.object(window.player, "audio_set_delay") as audio, patch.object(window.player, "video_set_spu_delay") as subtitles:
            window.audio_sync.setValue(250)
            window.subtitle_sync.setValue(-500)
            audio.assert_called_with(250000)
            subtitles.assert_called_with(-500000)
        window.close()


if __name__ == "__main__":
    unittest.main()
