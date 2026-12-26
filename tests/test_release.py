"""Offline tests for the installer, runtime selection and Windows release."""
import hashlib
from pathlib import Path
import re
import mmap
import secrets
import struct
import subprocess
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'tools')]
import install
import release
import runtime_files as rf


class InstallerTests(unittest.TestCase):
    def test_bootstrap_matches_pins(self):
        cs = (ROOT/'tools/Setup.cs').read_text(encoding='utf8')
        self.assertIn(rf.EMBED, cs)
        self.assertIn(rf.HASHES[rf.EMBED], cs)
        self.assertIn(rf.url(rf.EMBED).rsplit('/', 1)[0]+'/', cs)
        for digest in rf.HASHES.values():
            self.assertTrue(re.fullmatch('[a-f0-9]{64}', digest))

    def test_reject_corrupt_or_missing_cache(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(FileNotFoundError):
                rf.fetch(t, rf.MODEL, offline=True)
            (Path(t)/rf.MODEL).write_bytes(b'bad')
            with self.assertRaises(ValueError):
                rf.fetch(t, rf.MODEL, offline=True)

    def test_zip_traversal(self):
        with tempfile.TemporaryDirectory() as t:
            target = Path(t)
            with zipfile.ZipFile(target/'bad.zip', 'w') as z:
                z.writestr('../escaped', b'bad')
            with self.assertRaises(ValueError):
                rf.unpack(target/'bad.zip', target/'dest')
            self.assertFalse((target/'escaped').exists())

    def test_separate_profile(self):
        with tempfile.TemporaryDirectory() as t:
            src, dest = Path(t)/'source', Path(t)/'copy'
            src.mkdir()
            dest.mkdir()
            for name in ('vlc.exe', 'vlc.ini', 'libvlc.dll', 'clip.mkv', 'uninstall.exe', 'other.exe'):
                (src/name).write_bytes(b'sample')
            (src/'plugins').mkdir()
            for name in ('main.dll', 'libkinomrx_plugin.dll', 'plugins.dat'):
                (src/'plugins'/name).write_bytes(b'sample')
            install.copy_player(src/'vlc.exe', dest, 'vlc')
            self.assertEqual(sorted(f.name for f in dest.iterdir()), ['libvlc.dll','plugins','vlc.exe'])
            self.assertEqual([f.name for f in (dest/'plugins').iterdir()], ['main.dll'])

    def test_no_overwrite_or_wrong_host(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t)
            dest = path/'existing'
            dest.mkdir()
            marker = dest/'saved'
            marker.write_text('keep')
            exe = path/'mpv.exe'
            exe.write_bytes((ROOT/'bin/Setup.exe').read_bytes())
            with self.assertRaises(FileExistsError):
                install.setup(exe, dest, path, offline=True)
            self.assertEqual(marker.read_text(), 'keep')
            with self.assertRaises(ValueError):
                install.setup(ROOT/'bin/Setup.exe', dest, path, offline=True)
            exe.write_bytes((ROOT/'bin/vlc-x86/libkinomrx_plugin.dll').read_bytes())
            with self.assertRaisesRegex(ValueError, '32-bit'):
                install.setup(exe, dest, path, offline=True)

    def test_standalone_panel(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp)/'KinoMRX'
            marker.mkdir()
            exe = Path(tmp)/'CinemaMixer.exe'
            shutil.copyfile(ROOT/'bin/directshow/CinemaMixer.exe', exe)
            token = secrets.token_hex(16)
            (marker/'test-1.txt').write_text(token, encoding='ascii')
            with mmap.mmap(-1, 4096, tagname='Local\\KinoMRX_'+token) as m:
                struct.pack_into('<I', m, 0, 0x4B4D5258)
                struct.pack_into('<4i', m, 128, 1, 85, 45, 25)
                subprocess.run([str(exe), '--selftest'], check=True, timeout=12)
                self.assertEqual(struct.unpack_from('<4i', m, 128), (1,100,0,0))

    def test_archive(self):
        with tempfile.TemporaryDirectory() as t:
            name = release.write(Path(t))
            with zipfile.ZipFile(name) as z:
                names = z.namelist()
                for host in set(install.HOSTS.values()):
                    for src in install.components(host, 'x64').values():
                        self.assertIn('CinemaMixer/'+src, names)
                self.assertIn('CinemaMixer/Setup.exe', names)
                self.assertIn('CinemaMixer/docs/PLAYERS.md', names)
                for doc in ('README.md', 'README.ru.md', 'docs/PLAYERS.md'):
                    page = z.read('CinemaMixer/' + doc).decode('utf8')
                    pictures = re.findall(r'!\[[^\]]*\]\(([^)]+)\)', page)
                    self.assertTrue(pictures, doc)
                    for picture in pictures:
                        member = (Path(doc).parent / picture).as_posix()
                        self.assertTrue(z.read('CinemaMixer/' + member).startswith(b'\x89PNG\r\n\x1a\n'))
                self.assertEqual(len(names), len(set(names)))
                self.assertEqual({n for n in names if n.endswith('.exe')},
                                 {'CinemaMixer/Setup.exe', 'CinemaMixer/bin/directshow/CinemaMixer.exe'})
                self.assertEqual(sum(n.endswith(('.dll','.ax')) for n in names), 6)
                for line in z.read('CinemaMixer/SHA256SUMS.txt').decode().splitlines():
                    digest, member = line.split('  ', 1)
                    self.assertEqual(hashlib.sha256(z.read('CinemaMixer/'+member)).hexdigest(), digest)
                for n in names:
                    self.assertNotRegex(n, r'(?i)\.(?:wav|mkv|mp4|log|zip|onnx|whl|obj|pdb|ini)$')
                    self.assertNotRegex(z.read(n), rb'(?i)[a-z]:[\\/]Users[\\/]')


if __name__ == '__main__':
    unittest.main()
