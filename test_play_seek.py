import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from watchit import WatchIT


class PlaySeekTest(unittest.TestCase):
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
