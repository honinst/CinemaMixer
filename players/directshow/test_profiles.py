"""Exercise staging profiles without starting or finding a player."""
import configparser
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings
import profiles


class Profiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'Cinema Mixer'

    def profile(self, player, **options):
        ini = settings.make(self.root, player=player, **options)
        parser = configparser.ConfigParser(interpolation=None)
        encoding = 'utf-16' if player == 'potplayer' else 'utf-8-sig'
        parser.read_string(ini.read_text(encoding=encoding))
        return parser

    def test_hc(self):
        profile = self.profile('mpc-hc')
        self.assertTrue((self.root / 'mpc-hc64.history.ini').is_file())
        self.assertNotIn('InterfaceLanguage', profile['Settings'])
        self.assertNotIn('AudioRendererType', profile['Settings'])
        override = profile[r'Filters\x64\0000']
        self.assertEqual(override['CLSID'], settings.FILTER)
        self.assertEqual(override['Path'], r'KinoMRX\KinoMRX.ax')
        self.assertEqual(override['mod0001'], settings.PCM)
        self.assertEqual(override['org0003'], settings.FLOAT)

    def test_be(self):
        profile = self.profile('mpc-be')
        self.assertNotIn('AudioRenderer', profile['Audio'])
        override = profile[r'ExternalFilters\000']
        self.assertEqual(override['CLSID'], settings.FILTER)
        self.assertEqual(override['Path'], r'KinoMRX\KinoMRX.ax')
        self.assertEqual(override['MT_000'], settings.AUDIO + settings.PCM)
        self.assertEqual(override['MT_001'], settings.AUDIO + settings.FLOAT)
        dmo = profile[r'ExternalFilters\001']
        self.assertEqual(dmo['CLSID'], settings.RESAMPLER)
        self.assertEqual(dmo['DisplayName'], '@device:dmo:' + settings.RESAMPLER + settings.AUDIO_EFFECT)
        self.assertEqual(dmo['SourceType'], '0')
        self.assertEqual(dmo['MT_000'], settings.AUDIO + settings.FLOAT)
        self.assertNotIn('MT_001', dmo)

    def test_silent_profiles(self):
        hc = self.profile('mpc-hc', test=True)
        be = self.profile('mpc-be', test=True)
        self.assertEqual(hc['Settings']['Mute'], '1')
        self.assertEqual(be['Audio']['Mute'], '1')
        self.assertIn('Null Audio Renderer', hc['Settings']['AudioRendererType'])
        self.assertIn('Null Audio Renderer', be['Audio']['AudioRenderer'])
        with self.assertRaises(ValueError):
            self.profile('potplayer', test=True)

    def test_potplayer_staged_path(self):
        dest = self.root.parent / 'Мой плеер'
        profile = self.profile('potplayer', final_folder=dest)
        override = profile[r'Override\0000']
        self.assertEqual(override['CLSID'], settings.FILTER)
        self.assertEqual(Path(override['Path']), dest / 'KinoMRX' / 'KinoMRX.ax')
        self.assertEqual(override['mod0003'], settings.FLOAT)

    def test_preserve_files(self):
        self.root.mkdir()
        for name in ('mpc-hc64.ini', 'mpc-be64.ini', 'PotPlayerMini64.ini'):
            (self.root / name).write_bytes(b'existing user settings')
        for player in ('mpc-hc', 'mpc-be', 'potplayer'):
            with self.assertRaises(FileExistsError):
                self.profile(player)
        self.assertEqual(len(list(self.root.iterdir())), 3)
        for path in self.root.iterdir():
            self.assertEqual(path.read_bytes(), b'existing user settings')


class ExistingProfiles(unittest.TestCase):
    """Only disposable files and an in-memory registry are writable here."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()/'Мои плееры'
        self.root.mkdir()
        self.enterContext(mock.patch.dict(os.environ, LOCALAPPDATA=str(self.root/'Local'),
                                          APPDATA=str(self.root/'Roaming')))
        self.enterContext(mock.patch.object(profiles, '__file__',
                                            str(self.root/'players'/'directshow'/'profiles.py')))
        self.entries = {}
        self.writes = []
        self.fail_at = None
        self.enterContext(mock.patch.object(profiles, '_get_registry', side_effect=self.read))
        self.enterContext(mock.patch.object(profiles, '_set_registry', side_effect=self.write))
        payload = self.root/'bin'/'directshow'/'KinoMRX.ax'
        payload.parent.mkdir(parents=True)
        payload.write_bytes(b'synthetic filter')

    def host(self, player):
        exe = self.root/profiles._HOSTS[player][0]
        exe.touch()
        ax = profiles._filter_path(exe)
        ax.parent.mkdir(parents=True, exist_ok=True)
        ax.write_bytes(b'synthetic filter')
        return exe, ax

    def read(self, player):
        entries = self.entries.setdefault(player, {})
        return [dict(entries[i]) for i in range(len(entries))]

    def write(self, player, i, row):
        self.writes.append((player, i))
        if row is None:
            self.entries[player].pop(i, None)
        else:
            self.entries[player][i] = dict(row)
        if self.fail_at == len(self.writes):
            raise PermissionError('Mock partial write')

    def test_preserve_mpc_and_potplayer_settings(self):
        for player in profiles._HOSTS:
            with self.subTest(player=player):
                exe, ax = self.host(player)
                ini = exe.with_suffix('.ini')
                enc = 'utf-16' if player == 'potplayer' else 'utf-8-sig'
                user = ('; Test\r\n[Settings]\r\nVolume=31\r\nCustom=язык\r\n['
                        + profiles._section(player, 0) + ']\r\nName=Existing\r\nType=1\r\n')
                if player == 'potplayer':
                    user += '[Override\\0001]\r\nType=-2\r\n; preserve\r\n'
                before = user.encode(enc)
                ini.write_bytes(before)
                self.assertFalse(profiles.uses_registry(player, exe))
                after = profiles.plan(player, exe, ax)[ini]
                self.assertEqual(ini.read_bytes(), before)
                self.assertIn('Path=' + str(ax), after.decode(enc))
                self.assertEqual(profiles.undo(player, exe, before, after, after), before)
                later = after.decode(enc).replace('Volume=31', 'Volume=24') + '[New]\r\nFoo=1\r\n'
                remaining = profiles.undo(player, exe, before, after, later.encode(enc))
                self.assertEqual(remaining.decode(enc),
                                 user.replace('Volume=31', 'Volume=24') + '[New]\r\nFoo=1\r\n')
                ini.write_bytes(after)
                with self.assertRaises(ValueError):
                    profiles.plan(player, exe, ax)

    def test_dont_hide_roaming_or_registry_profile(self):
        exe, ax = self.host('mpc-be')
        self.assertTrue(profiles.uses_registry('mpc-be', exe))
        roaming = self.root/'Roaming'/'MPC-BE'/exe.with_suffix('.ini').name
        roaming.parent.mkdir(parents=True)
        roaming.write_bytes(b'[Audio]\nVolume=20\n')
        self.assertFalse(profiles.uses_registry('mpc-be', exe))
        self.assertEqual(list(profiles.plan('mpc-be', exe, ax)), [roaming])
        exe.with_suffix('.ini').touch()
        self.assertEqual(profiles.ini_path('mpc-be', exe), exe.with_suffix('.ini'))

    def test_registry_round_trip_preserves_other_filters(self):
        for player in profiles._HOSTS:
            with self.subTest(player=player):
                exe, ax = self.host(player)
                self.entries[player] = {0: {'Name': 'Existing'}}
                if player == 'potplayer':
                    self.entries[player][1] = {'Type': 0xfffffffe}
                orig = self.read(player)
                plan = json.loads(json.dumps(profiles.registry_plan(player, exe, ax)))
                self.assertEqual(self.read(player), orig)
                profiles.registry_apply(plan)
                self.assertEqual(self.read(player)[1]['Path'], str(ax))
                self.assertEqual(self.read(player)[1]['CLSID'], settings.FILTER)
                self.assertEqual(self.read(player)[0], orig[0])
                with self.assertRaises(ValueError):
                    profiles.registry_apply(plan)
                profiles.registry_undo(plan, player, exe)
                profiles.registry_undo(plan, player, exe)
                self.assertEqual(self.read(player), orig)
                self.assertNotIn((player, 0), self.writes)

    def test_rollback_partial_apply_and_partial_uninstall(self):
        player = 'mpc-be'
        exe, ax = self.host(player)
        plan = profiles.registry_plan(player, exe, ax)
        self.fail_at = 2
        with self.assertRaises(PermissionError):
            profiles.registry_apply(plan)
        self.assertFalse(self.entries[player])
        profiles.registry_apply(plan)
        after = self.read(player)
        self.fail_at = len(self.writes) + 2
        with self.assertRaises(PermissionError):
            profiles.registry_undo(plan)
        self.assertEqual(self.read(player), after)

    def test_potplayer_missing_terminator_and_later_user_filter(self):
        player = 'potplayer'
        exe, ax = self.host(player)
        self.entries[player] = {0: {'Type': 0xfffffffe}}
        plan = profiles.registry_plan(player, exe, ax)
        profiles.registry_apply(plan)
        self.entries[player][1] = {'Type': 1, 'Name': 'User filter'}
        with self.assertRaises(ValueError):
            profiles.registry_undo(plan)
        self.assertEqual(self.entries[player][1]['Name'], 'User filter')
        self.entries[player].pop(1)
        profiles.registry_undo(plan)
        self.assertEqual(self.entries[player], {0: {'Type': 0xfffffffe}})

    def test_tampering_and_registry_conflicts(self):
        player = 'mpc-hc'
        exe, ax = self.host(player)
        with self.assertRaises(ValueError):
            profiles.registry_plan(player, exe, self.root/'KinoMRX.ax')
        plan = profiles.registry_plan(player, exe, ax)
        for bad in (dict(index=-1), dict(index=True), dict(player='not-a-player'),
                    dict(exe='another.exe'), dict(path='bad'), dict(sentinel=True)):
            with self.assertRaises(ValueError):
                profiles.registry_apply([{**plan[0], **bad}])
        self.assertEqual(self.writes, [])
        profiles.registry_apply(plan)
        with self.assertRaises(ValueError):
            profiles.registry_undo(plan, 'mpc-be', exe)
        self.entries[player][0]['Path'] = 'changed.ax'
        with self.assertRaises(ValueError):
            profiles.registry_undo(plan)
        self.assertEqual(self.entries[player][0]['Path'], 'changed.ax')


if __name__ == '__main__':
    unittest.main()
