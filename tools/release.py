"""Assemble a Windows ZIP from an explicit list of files, with no runtime or player."""
import argparse
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from hashlib import sha256

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install

VERSION = install.VERSION
NATIVE = {'bin/Setup.exe': 'Setup.exe'}
DOCS = [
    'README.md', 'README.ru.md', 'LICENSE', 'THIRD_PARTY.md', 'CHANGELOG.md',
    'docs/PLAYERS.md', 'docs/images/mixer.png', 'docs/images/sync.png',
    'docs/images/vlc-menu.png', 'docs/images/vlc.png', 'docs/images/mpv.png',
]
SCRIPTS = [
    'install.py', 'tools/runtime_files.py', 'players/directshow/settings.py',
    'runtime/bridge.py', 'runtime/core.py', 'runtime/decode.py', 'runtime/engine.py',
    'runtime/fastcore.py', 'runtime/worker.py', 'runtime/selftest.py', 'runtime/compare.py',
    'runtime/sync_control.py', 'runtime/notice.py', 'runtime/controls.py',
    'tools/integration.py', 'tools/player_config.py', 'players/directshow/profiles.py'
]


def manifest():
    items = {x: x for x in DOCS + SCRIPTS}
    items.update(NATIVE)
    for adapter in ('vlc', 'directshow', 'mpv'):
        name = 'players/' + adapter + '/README.md'
        items[name] = name
    for host in sorted(set(install.HOSTS.values())):
        for arch in (('x86', 'x64') if host == 'vlc' else ('x64',)):
            for path in install.components(host, arch).values():
                items[path] = path
    if len(set(items.values())) != len(items):
        raise RuntimeError('Conflicting paths')
    return items


def write(out):
    out.mkdir(exist_ok=True, parents=True)
    name = out / f'CinemaMixer-Windows-x64-{VERSION}.zip'
    files = manifest()
    content = {}
    for src, target in sorted(files.items()):
        f = (ROOT / src).resolve(strict=True)
        if not f.is_relative_to(ROOT) or f.is_symlink() or f.stat().st_size > 2 * 1024**2:
            raise ValueError('Invalid release input ' + src)
        if f.suffix in ('.exe', '.dll', '.ax'):
            arch = 'x86' if '/vlc-x86/' in src else 'x64'
            if install.architecture(f) != arch:
                raise ValueError('Wrong architecture for ' + src)
        data = f.read_bytes()
        if not data:
            raise ValueError('Empty file ' + src)
        if f.suffix == '.py':
            compile(data, src, 'exec')
        content[target] = data
    checks = ''.join(f'{sha256(data).hexdigest()}  {n}\n' for n, data in sorted(content.items()))
    content['SHA256SUMS.txt'] = checks.encode('ascii')
    with ZipFile(name, 'w', ZIP_DEFLATED) as z:
        for rel, data in sorted(content.items()):
            info = ZipInfo('CinemaMixer/' + rel, (2026, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED)
    with ZipFile(name) as z:
        if z.testzip() or len(z.infolist()) != len(content):
            raise OSError('Release integrity failure')
    print(sha256(name.read_bytes()).hexdigest(), name)
    return name


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, default=ROOT/'dist')
    write(p.parse_args().out)
