"""Session controls. No media, foreground changes, global shortcuts or player installs."""
import ctypes as ct
import os
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
import controls as c


def until(predicate, seconds=4):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError('UI thread timeout')
        time.sleep(.015)


class ControlsTests(unittest.TestCase):
    def setUp(self):
        self.t = c.Controls(10933, 'potplayer', True)
        self.h = [0] * 64
        self.t.hotkey = self.t.tray = True
        self.t.window = 112
        self.t.user = Mock()

    def test_status_and_actions(self):
        t = self.t
        t.update('live', 'ИИ работает · Дорожка 2', -130, True, False)
        self.assertIn('PotPlayer (10933)', t._tip())
        self.assertIn('-130 мс', t._tip())
        self.assertIn('Открыть микшер', t._tip())
        t.update('bypass', 'Original', -130, False, True)
        self.assertNotIn('-130', t._tip())
        self.assertIn('Open mixer', t._tip())
        t.update('live', 'a' * 200, 0, False, False)
        self.assertLessEqual(len(t._tip()), 127)
        t.actions.put(c.OPEN)
        t.actions.put(c.SWITCH)
        t.poll(self.h, None)
        self.assertEqual((self.h[c.PANEL], self.h[32]), (1, 1))
        self.h[c.PANEL] = 0
        t.actions.put(c.SWITCH)
        t.poll(self.h, None)
        self.assertEqual((self.h[c.PANEL], self.h[32]), (0, 0))

    def test_session_bound_panel(self):
        t = self.t
        u = t.user
        panel = Mock(pid=42)
        panel.poll.return_value = None
        u.FindWindowExW.side_effect = [70, 80, 70, 80, 70, 80]
        def pid(window, out):
            out._obj.value = 42 if window == 80 else 123
            return 1
        u.GetWindowThreadProcessId.side_effect = pid
        t.actions.put(c.OPEN)
        t.poll(self.h, panel)
        self.assertEqual(self.h[c.PANEL], 0)
        u.ShowWindowAsync.assert_called_once_with(80, 9)
        u.SetForegroundWindow.assert_called_once_with(80)
        t.actions.put(c.HIDE)
        t.poll(self.h, panel)
        u.ShowWindowAsync.assert_called_with(80, 0)
        t.close(panel)
        u.PostMessageW.assert_called_with(80, c.WM_CLOSE, 0, 0)

    def test_no_background_shortcut(self):
        t = self.t
        t._foreground = Mock(return_value=False)
        t._key(0)
        t.user.RegisterHotKey.assert_not_called()
        t._foreground.return_value = True
        t.user.RegisterHotKey.side_effect = [False, True]
        t._key(.2)
        self.assertFalse(t.shortcut)
        t._key(.4)
        self.assertEqual(t.user.RegisterHotKey.call_count, 1)
        t._key(1.3)
        self.assertTrue(t.shortcut)
        t._dispatch(t.window, c.WM_HOTKEY, c.HOTKEY_ID, 0)
        self.assertEqual(t.actions.get_nowait(), c.OPEN)
        t._foreground.return_value = False
        t._dispatch(t.window, c.WM_HOTKEY, c.HOTKEY_ID, 0)
        self.assertTrue(t.actions.empty())
        t._key(1.4)
        t.user.UnregisterHotKey.assert_called_once_with(t.window, c.HOTKEY_ID)
        self.assertFalse(t.shortcut)

    def test_tray_clicks_and_menu(self):
        t = self.t
        t.added = t.version4 = True
        t.data = c.IconData(id=1)
        t._dispatch(t.window, c.CALLBACK, 0, 0x202 + (2 << 16))
        self.assertTrue(t.actions.empty())
        for event in (0x202, 0x400, 0x401):
            t._dispatch(t.window, c.CALLBACK, 0, event + (1 << 16))
            self.assertEqual(t.actions.get_nowait(), c.OPEN)
        t.has_panel = True
        t.user.TrackPopupMenu.return_value = c.HIDE
        t._dispatch(t.window, c.CALLBACK, 0, 0x7B + (1 << 16))
        self.assertEqual(t.actions.get_nowait(), c.HIDE)
        t.user.DestroyMenu.assert_called_once()
        t.version4 = False
        t._dispatch(t.window, c.CALLBACK, 1, 0x202)
        self.assertEqual(t.actions.get_nowait(), c.OPEN)
        t.user.TrackPopupMenu.return_value = c.SWITCH
        t._dispatch(t.window, c.CALLBACK, 1, 0x205)
        self.assertEqual(t.actions.get_nowait(), c.SWITCH)
        t.close(None)

    @unittest.skipUnless(os.name == 'nt', 'Win32')
    def test_opt_out(self):
        with patch.dict(os.environ, CINEMAMIXER_TRAY='0', CINEMAMIXER_HOTKEY='0'):
            t = c.create(0xFFFFFFFF, 'vlc', False)
            self.assertIsNone(t.thread)
            t.close(None)

    @unittest.skipUnless(os.name == 'nt', 'Win32')
    def test_native_window_lifetime(self):
        # Exercise real Win32 callbacks and icon creation. No foreground player.
        # Optional local test registers the icon with NIS_HIDDEN from the outset.
        u = c._win32()
        shell = u.notify
        records = []
        real = os.getenv('CINEMAMIXER_TEST_SHELL') == '1'
        if real and not u.FindWindowExW(None, None, 'Shell_TrayWnd', None):
            self.skipTest('Windows Explorer is absent on this desktop')

        def notify(op, ptr):
            d = ptr._obj
            d.mask = d.state = 1
            d.flags |= 8  # NIF_STATE
            result = shell(op, ptr) if real else 1
            records.append((op, d.icon, d.tip, result))
            return result

        u.notify = notify
        t = c.Controls(0xFFFFFFFF, 'mpc-hc', False)
        t.hotkey = False
        t.tray = True
        with patch.object(c, '_win32', return_value=u):
            t.start()
        try:
            until(lambda: t.version4)
            self.assertEqual(records[0][0], c.NIM_ADD)
            self.assertTrue(records[0][1])
            self.assertEqual(records[1][0], c.NIM_SETVERSION)
            t.update('live', 'ИИ работает', 50, True, False)
            until(lambda: records[-1][0] == c.NIM_MODIFY)
            self.assertNotEqual(records[0][1], records[-1][1])
            self.assertIn('+50 мс', records[-1][2])
            u.PostMessageW(t.window, c.CALLBACK, 0, 0x10202)
            until(lambda: not t.actions.empty())
            t.poll(self.h, None)
            self.assertEqual(self.h[c.PANEL], 1)
            if not real:
                u.PostMessageW(t.window, t.taskbar, 0, 0)
                until(lambda: sum(r[0] == c.NIM_ADD for r in records) == 2)
        finally:
            t.close(None)
        self.assertFalse(t.thread.is_alive())
        self.assertIsNone(t.window)
        self.assertFalse(t.icons)
        self.assertEqual(records[-1][0], c.NIM_DELETE)
        self.assertTrue(all(record[3] for record in records))


    @unittest.skipUnless(os.name == 'nt', 'Win32')
    def test_worker_opens_and_closes_its_panel(self):
        # Use a private, hidden panel process and the normal worker entry points.
        # No player, AI model, shared preference or real taskbar is required.
        import mmap
        import secrets
        import shutil
        import subprocess
        import tempfile
        from types import SimpleNamespace
        import worker
        exe = Path(__file__).resolve().parents[1] / 'bin/directshow/CinemaMixer.exe'
        if not exe.is_file():
            self.skipTest('Build the x64 panel to test worker integration')
        token = secrets.token_hex(16)
        user = c._win32()
        user.notify = Mock(return_value=1)
        user.ShowWindowAsync = Mock(return_value=1)
        user.SetForegroundWindow = Mock(return_value=1)
        user.IsWindowVisible.argtypes = [c.w.HWND]
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        popen = subprocess.Popen
        with tempfile.TemporaryDirectory(prefix='CinemaMixer-hidden-panel-') as scratch:
            root = Path(scratch) / 'KinoMRX'
            root.mkdir()
            shutil.copyfile(exe, root.parent / exe.name)
            with mmap.mmap(-1, 4096, tagname='Local\\KinoMRX_' + token) as mem, \
                    memoryview(mem).cast('i') as h, \
                    patch.dict(os.environ, CINEMAMIXER_TRAY='1', CINEMAMIXER_HOTKEY='0',
                               CINEMAMIXER_LANG='ru', CINEMAMIXER_OSD='0'), \
                    patch.object(worker, 'ROOT', root), \
                    patch.object(c, '_win32', return_value=user):
                session = worker.Session(os.getpid(), token, 'potplayer')
                try:
                    t = session.controls
                    session.link = SimpleNamespace(h=h, mem=mem)
                    session.delay = worker.TrackDelay(h)
                    h[0], h[32], h[33], h[34], h[35] = 0x4B4D5258, 1, 100, 40, 25
                    h[41], h[43], h[46] = -30, 1, 1
                    session.marker.write_text(token, encoding='ascii')
                    session.publish('live', 1)
                    until(lambda: t.version4)
                    self.assertIn('-30 мс', t.data.tip)
                    self.assertIn('Дорожка 2', t.data.tip)
                    user.PostMessageW(t.window, c.CALLBACK, 0, 0x10202)
                    until(lambda: not t.actions.empty())
                    with patch.object(subprocess, 'Popen',
                                      side_effect=lambda *a, **kw: popen(*a, startupinfo=startup, **kw)):
                        session.check()
                    panel = session.panel
                    self.assertEqual(panel.args[-2:], ['--sync', token])
                    until(lambda: c._panel_window(user, panel))
                    window = c._panel_window(user, panel)
                    self.assertFalse(user.IsWindowVisible(window))
                    t.actions.put(c.SWITCH)
                    t.actions.put(c.HIDE)
                    session.check()
                    self.assertTrue(session.values[0])
                    user.ShowWindowAsync.assert_called_once_with(window, 0)
                    t.actions.put(c.OPEN)
                    session.check()
                    self.assertIs(session.panel, panel)
                    user.ShowWindowAsync.assert_called_with(window, 9)
                    user.SetForegroundWindow.assert_called_once_with(window)
                finally:
                    session.close()
                    if session.panel:
                        self.assertEqual(session.panel.wait(timeout=5), 0)
                self.assertFalse(session.marker.exists())
                self.assertFalse(t.thread.is_alive())


if __name__ == '__main__':
    unittest.main()
