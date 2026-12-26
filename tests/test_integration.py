"""No real registry, network access, or player launch in this suite."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import install
import integration as cm
import player_config as cfg


def provision(stage, *args):
    native = stage/'KinoMRX'
    native.mkdir(parents=True)
    (native/'worker.py').write_text('test fixture',encoding='utf8')


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.roaming = self.root/'профиль'
        for p in (patch.dict(os.environ, LOCALAPPDATA=str(self.root/'local'), APPDATA=str(self.roaming),
                             MPV_HOME='', MPVNET_HOME=''),
                  patch.object(cm, 'provision', provision),patch.object(cm,'idle'),
                  patch.object(install,'version',return_value=(3,0,24,0))):
            p.start()
            self.addCleanup(p.stop)

    def player(self,name):
        exe = self.root/name/name
        exe.parent.mkdir()
        shutil.copyfile(ROOT/'bin/Setup.exe', exe)
        return exe

    def test_ordinary_and_portable_profiles(self):
        a,b = self.player('mpv.exe'),self.player('mpvnet.exe')
        user = self.roaming/'mpv'
        portable = b.parent/'portable_config'
        portable.mkdir()
        config = portable/'mpv.conf'
        config.write_bytes(b'volume=56\r\n')
        for exe, folder in [(a,user),(b,portable)]:
            original = exe.read_bytes()
            cm.enable(exe,None)
            self.assertTrue((folder/'scripts/cinemamixer.dll').is_file())
            self.assertEqual((folder/'cinemamixer.id').read_text(),cm.key(exe))
            self.assertFalse((exe.parent/'KinoMRX').exists())
            self.assertEqual(original,exe.read_bytes())
            with self.assertRaises(FileExistsError):
                cm.enable(exe,None)
        cm.disable(a)
        self.assertFalse(user.exists())
        self.assertTrue((portable/'scripts/cinemamixer.dll').exists())
        cm.disable(b)
        self.assertEqual(config.read_bytes(),b'volume=56\r\n')
        self.assertFalse((portable/'scripts').exists())

    def test_disabled_scripts_and_conflicting_plugin(self):
        exe = self.player('mpv.exe')
        config = self.roaming/'mpv'
        (config/'scripts').mkdir(parents=True)
        f = config/'mpv.conf'
        f.write_text('load-scripts=no\n')
        with self.assertRaises(ValueError):
            cm.enable(exe,None)
        f.unlink()
        conflict = config/'scripts/cinemamixer.dll'
        conflict.write_bytes(b'other')
        with self.assertRaises(FileExistsError):
            cm.enable(exe,None)
        self.assertEqual(conflict.read_bytes(), b'other')

    def test_vlc_reconnect_after_update(self):
        exe = self.player('vlc.exe')
        ext = Path('players/vlc/kinomrx.lua')
        installed = exe.parent/'lua/extensions/kinomrx.lua'
        old = self.root/'old'
        # The previous installer recorded the digest of its own extension.
        for src in cfg.plugin_files('vlc', exe, 'x64', cfg.config('vlc', exe)).values():
            if src:
                (old/src).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT/src, old/src)
        (old/ext).write_bytes(b'-- previous extension')
        with patch.object(cm, 'VERSION', '0.1.0-alpha.4'), patch.object(cm, 'BASE', old):
            cm.enable(exe, None)
        self.assertEqual(installed.read_bytes(), b'-- previous extension')
        cm.disable(exe)
        self.assertFalse(installed.exists())
        cm.enable(exe, None)
        self.assertEqual(installed.read_bytes(), (ROOT/ext).read_bytes())
        cm.disable(exe)

    def test_vlc_preserve_later_edits(self):
        exe = self.player('vlc.exe')
        pref = self.roaming/'vlc/vlcrc'
        pref.parent.mkdir(parents=True)
        old = b'\xef\xbb\xbf[core]\r\nextraintf=http\r\naudio-filter=equalizer\r\nspdif=1\r\n[qt]\r\nfoo=1\r\n'
        pref.write_bytes(old)
        cm.enable(exe,None)
        new = pref.read_bytes()
        self.assertIn(b'extraintf=http:kinostart:luaintf',new)
        self.assertIn(b'audio-filter=equalizer:kinomrx',new)
        self.assertIn(b'codec=avcodec',new)
        self.assertNotIn(b'codec=avcodec',old)
        cm.disable(exe)
        self.assertEqual(pref.read_bytes(),old)
        cm.enable(exe,None)
        pref.write_bytes(new.replace(b'foo=1',b'foo=2').replace(b':kinomrx',b':kinomrx:compressor'))
        cm.disable(exe)
        actual = pref.read_bytes()
        self.assertNotIn(b'kino',actual)
        self.assertIn(b'foo=2',actual)
        self.assertIn(b'extraintf=http',actual)
        self.assertIn(b'audio-filter=equalizer:compressor',actual)
        self.assertIn(b'spdif=1',actual)

    def test_vlc_conflicting_lua_and_existing_codec(self):
        with self.assertRaises(ValueError):
            cfg.vlc_enable(b'[lua]\nlua-intf=my-controls\n')
        old = b'[core]\ncodec=preferred,avcodec,other\n'
        new = cfg.vlc_enable(old)
        self.assertIn(b'codec=avcodec,preferred,other', new)
        self.assertEqual(cfg.vlc_undo(old,new,new), old)

    def test_directshow_ini(self):
        for host in ('mpc-hc64.exe','mpc-be64.exe','PotPlayerMini64.exe'):
            exe = self.player(host)
            pref = exe.with_suffix('.ini')
            before = '[Settings]\r\nUserKey=90\r\n'.encode('utf-16')
            pref.write_bytes(before)
            cm.enable(exe,None)
            self.assertIn(str(cm.destination(exe)/'KinoMRX/KinoMRX.ax'),pref.read_bytes().decode('utf-16'))
            cm.disable(exe)
            self.assertEqual(before,pref.read_bytes())

    def test_block_changed_plugin_and_unsafe_manifest(self):
        exe = self.player('mpv.exe')
        cm.enable(exe,None)
        plugin = self.roaming/'mpv/scripts/cinemamixer_keys.lua'
        plugin.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            cm.disable(exe)
        self.assertEqual(plugin.read_bytes(), b'changed')
        marker = cm.destination(exe)/'KinoMRX/rollback.json'
        data = json.loads(marker.read_bytes())
        data['files'][str(exe)] = cm.digest(exe.read_bytes())
        marker.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            cm.disable(exe)
        self.assertTrue(exe.exists())

    def test_rollback(self):
        exe = self.player('vlc.exe')
        original = cm.write
        def fail_config(path,before,after):
            if path.name == 'vlcrc':
                raise PermissionError('simulated')
            original(path,before,after)
        with patch.object(cm,'write',fail_config),self.assertRaises(PermissionError):
            cm.enable(exe,None)
        self.assertEqual(list(exe.parent.iterdir()),[exe])
        self.assertFalse(cm.destination(exe).exists())

    def test_running_player(self):
        with self.assertRaises(RuntimeError):
            self._real_idle(Path(sys.executable))

    _real_idle = staticmethod(cm.idle)


if __name__ == '__main__':
    unittest.main()
