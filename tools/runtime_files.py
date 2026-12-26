"""Fetch pinned runtime components. No pip, global packages or system changes."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import urllib.request
import urllib.parse
import zipfile

MODEL = 'mrx.int8.onnx'
FFMPEG = 'ffmpeg.exe'
EMBED = 'python-3.14.7-embed-amd64.zip'
IMAGEIO = 'imageio_ffmpeg-0.6.0-py3-none-win_amd64.whl'
WHEELS = {
    'numpy-2.4.4-cp314-cp314-win_amd64.whl': ('numpy', '2.4.4'),
    'onnxruntime-1.24.4-cp314-cp314-win_amd64.whl': ('onnxruntime', '1.24.4'),
    IMAGEIO: ('imageio-ffmpeg', '0.6.0')
}
HASHES = {
    'numpy-2.4.4-cp314-cp314-win_amd64.whl': '715d1c092715954784bc79e1174fc2a90093dc4dc84ea15eb14dad8abdcdeb74',
    'onnxruntime-1.24.4-cp314-cp314-win_amd64.whl': '311e309f573bf3c12aa5723e23823077f83d5e412a18499d4485c7eb41040858',
    IMAGEIO: '02fa47c83703c37df6bfe4896aab339013f62bf02c5ebf2dce6da56af04ffc0a',
    FFMPEG: '2ce797a0f88d7f067180338fb227f7b1928ea727bd9a4d7a1d022f7c52af71a3',
    MODEL: 'd876c92d224f5d8cd2207d528b23369da895a6de71fb24132416fcb16f9f8424',
    EMBED: 'd297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15'
}


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(path, name):
    if sha(path) != HASHES[name]:
        raise ValueError(f'SHA-256 mismatch for {name}. Check the file in the cache.')
    return path


def url(name):
    if name == MODEL:
        return 'https://huggingface.co/audiojs/mrx/resolve/main/mrx.int8.onnx'
    if name == EMBED:
        return 'https://www.python.org/ftp/python/3.14.7/' + name
    project, version = WHEELS[name]
    with urllib.request.urlopen(f'https://pypi.org/pypi/{project}/{version}/json', timeout=30) as r:
        files = json.load(r)['urls']
    for row in files:
        parsed = urllib.parse.urlsplit(row['url'])
        if (row['filename'] == name and row['digests']['sha256'] == HASHES[name]
                and parsed.scheme == 'https' and parsed.hostname == 'files.pythonhosted.org'):
            return row['url']
    raise ValueError(f'Pinned wheel not found on PyPI: {name}')


def fetch(cache, name, offline=False):
    cache = Path(cache)
    path = cache / name
    if path.is_file():
        return verify(path, name)
    if offline:
        raise FileNotFoundError(f'Offline cache missing {name}')
    cache.mkdir(parents=True, exist_ok=True)
    print(f'Downloading {name}', flush=True)
    temp = None
    try:
        with urllib.request.urlopen(url(name), timeout=100) as r:
            if urllib.parse.urlsplit(r.geturl()).scheme != 'https':
                raise ValueError('Unencrypted redirect')
            with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
                temp = Path(f.name)
                while data := r.read(1024**2):
                    f.write(data)
                    if f.tell() > 120 * 1024**2:
                        raise ValueError('Unexpected download size')
        verify(temp, name)
        temp.replace(path)
        return path
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def unpack(archive, dest):
    dest = Path(dest).resolve()
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            if not (dest/member.filename).resolve().is_relative_to(dest):
                raise ValueError('Unsafe archive path')
        z.extractall(dest)


def local_python(dest):
    """Build an isolated tree from an existing standard CPython 3.14 x64 installation."""
    if sys.version_info[:2] != (3, 14) or struct.calcsize('P') != 8 or getattr(sys, 'abiflags', ''):
        raise RuntimeError('Local runtime requires standard x64 CPython 3.14')
    base = Path(sys.base_prefix)
    for name in ['python.exe', 'pythonw.exe', 'python314.dll', 'python3.dll', 'LICENSE.txt']:
        shutil.copy2(base/name, dest/name)
    for dll in base.glob('vcruntime*.dll'):
        shutil.copy2(dll, dest/dll.name)
    if (base/'python314.zip').exists():
        shutil.copy2(base/'python314.zip', dest/'python314.zip')
        for glob in ['*.pyd', 'lib*.dll', 'sqlite3.dll', 'zlib1.dll']:
            for f in base.glob(glob):
                shutil.copy2(f, dest/f.name)
    else:
        # Never copy site-packages, user .pth files or installed package settings.
        lib = base/'Lib'
        with zipfile.ZipFile(dest/'python314.zip', 'w', zipfile.ZIP_DEFLATED) as z:
            for p in lib.rglob('*.py'):
                rel = p.relative_to(lib)
                if rel.parts[0] in {'test','idlelib','tkinter','ensurepip','turtledemo','site-packages'}:
                    continue
                if any(x.startswith('_test') for x in rel.parts) or p.name in ('sitecustomize.py','usercustomize.py'):
                    continue
                z.write(p, rel.as_posix())
        for f in (base/'DLLs').iterdir():
            if f.suffix in ('.dll', '.pyd') and not f.name.startswith(('_test','_tkinter','tk9','tcl9')):
                shutil.copy2(f, dest/f.name)


def provision(dest, cache, offline=False, local=False):
    if local:
        local_python(dest)
    else:
        unpack(fetch(cache, EMBED, offline), dest)
    (dest/'python314._pth').write_text('python314.zip\n.\ndeps\n', encoding='ascii')
    for name in WHEELS:
        if name != IMAGEIO:
            unpack(fetch(cache, name, offline), dest/'deps')
    shutil.copyfile(fetch(cache, MODEL, offline), dest/MODEL)
    if (cache/FFMPEG).is_file():
        shutil.copyfile(verify(cache/FFMPEG, FFMPEG), dest/FFMPEG)
    else:
        with zipfile.ZipFile(fetch(cache, IMAGEIO, offline)) as z:
            name, = [f for f in z.namelist() if f.startswith('imageio_ffmpeg/binaries/ffmpeg-') and f.endswith('.exe')]
            with z.open(name) as src, (dest/FFMPEG).open('xb') as out:
                shutil.copyfileobj(src, out)
            verify(dest/FFMPEG, FFMPEG)
            for f in z.namelist():
                if f.endswith('LICENSE') or f.endswith('LICENSE.txt'):
                    (dest/'imageio-ffmpeg-LICENSE.txt').write_bytes(z.read(f))
