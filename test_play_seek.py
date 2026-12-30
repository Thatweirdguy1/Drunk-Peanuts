import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest

from watchit import WatchIT


class PlaySeekTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'Windows native video teardown')
    def test_close_keeps_the_event_loop_alive_until_vlc_stops(self):
        app = QApplication.instance() or QApplication([])
        window = WatchIT(deferred=True)
        window.timer.stop()
        wake_worker = threading.Event()
        worker_seen = threading.Event()
        player = MagicMock()

        def stop():
            worker_seen.set()
            wake_worker.wait(3)

        player.stop.side_effect = stop
        window.player = player
        window.vlc = SimpleNamespace(State=SimpleNamespace(Playing=1, Paused=2))
        window.active_path = Path('sample.mkv')
        window.show()
        window.timer.stop()
        self.assertFalse(window.close())
        self.assertTrue(window.isVisible())
        self.assertIsNone(window.player)
        QTimer.singleShot(0, wake_worker.set)
        try:
            for _ in range(50):
                if not window.isVisible():
                    break
                QTest.qWait(20)
            self.assertTrue(worker_seen.is_set())
            self.assertFalse(window.isVisible())
            self.assertIsNone(window.stop_worker)
            player.stop.assert_called_once()
        finally:
            wake_worker.set()
            if window.stop_worker is not None:
                window.stop_worker.wait(3000)
                app.processEvents()
            window.close()

    def test_rapid_jumps_are_bounded_and_cancelled_when_switching(self):
        app = QApplication.instance() or QApplication([])
        window = WatchIT(deferred=True)
        window.timer.stop()
        try:
            window.vlc = SimpleNamespace(State=SimpleNamespace(Playing=1, Paused=2))
            window.player = MagicMock()
            window.player.get_state.return_value = 1
            window.player.get_length.return_value = 30000
            window.player.get_time.return_value = 12000
            window.player.is_seekable.return_value = True
            window.index = 0
            window._skip(10000)
            window._skip(10000)
            window.player.set_time.assert_not_called()
            self.assertTrue(window.seek_timer.isActive())
            window.seek_timer.stop()
            window._commit_seek()
            window.player.set_time.assert_called_once_with(29999)
            window.player.set_time.reset_mock()
            window._skip(-10000)
            window._cancel_seek()
            self.assertFalse(window.seek_timer.isActive())
            window._commit_seek()
            window.player.set_time.assert_not_called()
        finally:
            window.close()
