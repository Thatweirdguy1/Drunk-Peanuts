import unittest
from suite_updates import newer_version


class ReleaseCheckTest(unittest.TestCase):
    def test_stable_release_comparison(self):
        self.assertTrue(newer_version('0.33.9','v0.34.0'))
        self.assertFalse(newer_version('0.34.0','v0.33.10'))
        self.assertFalse(newer_version('0.34.0','v0.35.0-beta'))
        self.assertFalse(newer_version('0.34.0','v0.34.0'))
