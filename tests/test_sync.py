"""Deterministic control protocol tests. No media player or numerical wheels needed."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'runtime'))
from sync_control import TrackDelay, Timeline, invalidate
from notice import Transitions


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root/'sync'
        env = patch.dict(os.environ, CINEMAMIXER_SYNC_DIR=str(self.folder))
        env.start()
        self.addCleanup(env.stop)
        self.path = self.root/'movie фильм.mkv'
        self.path.write_bytes(b'synthetic frames' * 8192)
        self.h = [0]*64
        self.control = TrackDelay(self.h)
        self.control.select(self.path, 0)

    def test_track_switch_restart_rename_and_reset(self):
        c = self.control
        g = self.h[43]
        c.request(g, -150)
        c.poll()
        self.assertEqual((self.h[41],self.h[51]), (-150,1))
        c.select(self.path, 1)
        self.assertEqual(self.h[41], 0)
        self.assertNotEqual(g, self.h[43])
        # A stale window cannot carry the old preference into another dub.
        self.h[42] = (g << 16) | 20
        c.poll()
        self.assertEqual(self.h[41], 0)
        c.request(self.h[43], 200)
        c.clear()  # immediately close player without another normal poll
        self.assertEqual(self.h[43], 0)
        target = self.path.rename(self.root/'renamed.mkv')
        c = TrackDelay(self.h)
        c.select(target, 0)
        self.assertEqual((self.h[41], self.h[51]), (-150,2))
        c.select(target, 1)
        self.assertEqual(self.h[41], 200)
        c.request(self.h[43], 0)
        c.poll()
        c.flush()
        self.assertEqual(self.h[51], 4)
        only, = self.folder.glob('*')
        self.assertEqual(only.read_bytes(), b'-150')
        self.assertRegex(only.name, r'^[a-f0-9]{64}\.ms$')
        c.clear()
        target.write_bytes(b'new synthetic frames')
        c.select(target, 0)
        self.assertEqual(self.h[41], 0)

    def test_bounds_interleaving_and_invalid_values(self):
        c = self.control
        for v in (-1000, 1000, -10, 10):
            c.request(self.h[43], v)
            c.poll()
            self.assertEqual(self.h[41], v)
        for v in (1010, -1010, 17, -1, -32768):
            self.h[42] = (self.h[43]<<16) | (v & 65535)
            c.poll()
            self.assertEqual(self.h[41], 10)
        c.flush()
        self.assertEqual(c.item.read_bytes(), b'10')
        c.item.write_bytes(b'199999\n')
        c.clear()
        c.select(self.path, 0)
        self.assertEqual(self.h[41], 0)

    def test_read_only_location_preserves_live_value(self):
        self.folder.write_bytes(b'not a directory')
        self.control.request(self.h[43], 70)
        self.control.poll()
        with self.assertLogs('cm', level='WARNING'):
            self.control.flush()
        self.assertEqual((self.h[41], self.h[51]), (70,3))
        self.assertEqual(self.folder.read_bytes(), b'not a directory')

    def test_clock_jitter_and_seeks(self):
        t = Timeline()
        self.assertFalse(t.update(23.,False,0.))
        self.assertFalse(t.update(22.99,False,.1))
        self.assertFalse(t.update(23.21,True,.21))
        self.assertFalse(t.update(23.21,True,15.))
        self.assertTrue(t.update(23.25,True,15.1))
        self.assertTrue(t.update(23.26,False,15.2,1))
        self.assertFalse(t.update(23.30,False,15.25,1))
        self.assertTrue(t.update(4.,False,15.36,1))
        self.assertTrue(t.update(3400.,False,15.46,1))
        self.control.request(self.h[43], -500)
        self.control.poll()
        self.h[46],self.h[19] = 1,2
        invalidate(self.h)
        self.assertEqual((self.h[41],self.h[44],self.h[46],self.h[19]), (-500,1,0,0))

    def test_transitions(self):
        ui = Transitions()
        self.assertFalse(ui.event('live',1,0))
        self.assertTrue(ui.event('live',1,.35))
        self.assertFalse(ui.event('live',1,.75))
        self.assertFalse(ui.event('starved',1,1))
        self.assertFalse(ui.event('live',1,1.11))
        self.assertFalse(ui.event('live',1,4))
        self.assertFalse(ui.event('seek',1,5))
        self.assertTrue(ui.event('seek',1,6))
        self.assertFalse(ui.event('live',1,6.5))
        self.assertTrue(ui.event('live',1,8))
        self.assertFalse(ui.event('paused',1,10))


if __name__ == '__main__':
    unittest.main()
