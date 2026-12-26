"""Connect CinemaMixer to selected Windows players or prepare a separate portable copy."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

BASE = Path(__file__).resolve().parent
VERSION = '0.1.0-alpha.5'
sys.path[:0] = [str(BASE/'tools'), str(BASE/'players/directshow')]
import runtime_files
import settings

HOSTS = {
    'vlc.exe': 'vlc',
    'mpc-hc64.exe': 'mpc-hc',
    'mpc-be64.exe': 'mpc-be',
    'potplayermini64.exe': 'potplayer',
    'mpv.exe': 'mpv',
    'mpvnet.exe': 'mpvnet',
    'mpv.net.exe': 'mpvnet',
}
RUSSIAN = os.getenv('CINEMAMIXER_LANG', '').lower() == 'ru'


def tr(en, ru):
    return ru if RUSSIAN else en


def chooser():
    """Use the native dialog. An embedded CPython distribution does not include Tk."""
    class OpenFile(ctypes.Structure):
        _fields_ = [
            ('size', wintypes.DWORD), ('owner', wintypes.HWND), ('instance', wintypes.HINSTANCE),
            ('filter', wintypes.LPCWSTR), ('custom', wintypes.LPWSTR), ('maxcustom', wintypes.DWORD),
            ('index', wintypes.DWORD), ('file', wintypes.LPWSTR), ('maxfile', wintypes.DWORD),
            ('titlefile', wintypes.LPWSTR), ('maxtitle', wintypes.DWORD), ('dir', wintypes.LPCWSTR),
            ('title', wintypes.LPCWSTR), ('flags', wintypes.DWORD), ('offset', wintypes.WORD),
            ('ext', wintypes.WORD), ('default', wintypes.LPCWSTR), ('data', ctypes.c_void_p),
            ('hook', ctypes.c_void_p), ('template', wintypes.LPCWSTR), ('reserved', ctypes.c_void_p),
            ('reserved2', wintypes.DWORD), ('flagsex', wintypes.DWORD)]
    buf = ctypes.create_unicode_buffer(32768)
    x = OpenFile()
    x.size, x.maxfile = ctypes.sizeof(x), len(buf)
    x.filter = 'CinemaMixer\0' + ';'.join(HOSTS) + '\0\0'
    x.file = ctypes.cast(buf, wintypes.LPWSTR)
    x.title = tr('Choose your trusted player executable', 'Выбери EXE своего плеера')
    x.flags = 0x00081808
    if not ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(x)):
        raise SystemExit(0)
    return buf.value


def architecture(path):
    with path.open('rb') as f:
        if f.read(2) != b'MZ':
            raise ValueError('Not a Windows executable')
        f.seek(60)
        f.seek(struct.unpack('<I', f.read(4))[0])
        if f.read(4) != b'PE\0\0':
            raise ValueError('Invalid PE header')
        machine, = struct.unpack('<H', f.read(2))
    if machine not in (0x014c, 0x8664):
        raise ValueError('Use x64 or x86 binaries')
    return 'x64' if machine == 0x8664 else 'x86'


def version(path):
    ver = ctypes.WinDLL('version.dll')
    handle = wintypes.DWORD()
    size = ver.GetFileVersionInfoSizeW(str(path), ctypes.byref(handle))
    if not size:
        return ()
    data = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(str(path), 0, size, data):
        return ()
    ptr = ctypes.POINTER(wintypes.DWORD)()
    if not ver.VerQueryValueW(data, '\\', ctypes.byref(ptr), ctypes.byref(handle)):
        return ()
    return ptr[2] >> 16, ptr[2] & 65535, ptr[3] >> 16, ptr[3] & 65535


def copy_player(exe, dest, player):
    src = exe.parent
    # Copy the executable, its libraries and known resource trees. No user profile,
    # playlist, uninstaller, downloaded movies, sibling applications or shortcuts.
    allowed = {
        'vlc': {'plugins','locale','lua','hrtfs','skins'},
        'mpc-hc': {'lang','lavfilters64','mpcvr','shaders','shaders11','toolbars','crashreporter'},
        'mpc-be': {'lang','mpcvr','shaders','shaders11','toolbars','filters','mpcresources'},
        'potplayer': {'module','modules','language','lang','skins','extension','logospacks','logos','pixshader','pxshader','menus','iconpack','pixelshader','capturedevice','dsp','codec','icons','texture','opencodec'},
        'mpv': {'fonts'},
        'mpvnet': {'runtimes','fonts','resources','default','locale','locales','lib','bin','extensions','docs','scripts','translations'},
    }[player]
    for f in src.iterdir():
        if f.is_symlink() or f.is_junction():
            continue
        name = f.name.lower()
        if f.is_file() and (f == exe or f.suffix.lower() in ('.dll','.ax','.manifest') or
            name in ('copying','copying.txt','license','license.txt','authors.txt','thanks.txt','mpv.com',
                     'mpvnet.com','mpvnet.runtimeconfig.json','mpvnet.deps.json','mpvnet.exe.config','mpv.net.exe.config') or
            (player == 'potplayer' and name in ('lgpl.txt', 'cmdline64.txt')) or
            (player == 'mpvnet' and name.endswith(('.runtimeconfig.json', '.deps.json','.dll.config')))):
            shutil.copy2(f, dest/f.name)
        elif f.is_dir() and (name in allowed or (player == 'mpvnet' and any(f.glob('*.resources.dll')))):
            def skip(dirname, names):
                return [n for n in names if n.lower() in ('plugins.dat','kinomrx.lua','kinosync.lua',
                        'libkinomrx_plugin.dll','libkinostart_plugin.dll','__pycache__')
                        or (Path(dirname)/n).is_symlink() or (Path(dirname)/n).is_junction()]
            shutil.copytree(f, dest/f.name, ignore=skip)
    if not (dest/exe.name).is_file():
        raise ValueError('Choose a physical executable, not a link')


def components(player, arch):
    return {**adapter_files(player, arch), 'CinemaMixer.exe': 'bin/directshow/CinemaMixer.exe'}


def adapter_files(player, arch):
    if player == 'vlc':
        return {
            'plugins/audio_filter/libkinomrx_plugin.dll': f'bin/vlc-{arch}/libkinomrx_plugin.dll',
            'plugins/control/libkinostart_plugin.dll': f'bin/vlc-{arch}/libkinostart_plugin.dll',
            'lua/extensions/kinomrx.lua': 'players/vlc/kinomrx.lua',
            'lua/intf/kinosync.lua': 'players/vlc/kinosync.lua',
            'portable/vlcrc': 'players/vlc/vlcrc'
        }
    if player in ('mpv','mpvnet'):
        return {
            'portable_config/scripts/cinemamixer.dll': 'bin/mpv/cinemamixer.dll',
            'portable_config/scripts/cinemamixer_keys.lua': 'players/mpv/cinemamixer_keys.lua',
            'portable_config/mpv.conf': 'players/mpv/mpv.conf',
        }
    return {'KinoMRX/KinoMRX.ax': 'bin/directshow/KinoMRX.ax'}


def setup(exe, target, cache, offline=False, local=False, test=False):
    exe = Path(exe).resolve(strict=True)
    player = HOSTS.get(exe.name.lower())
    if not player:
        raise ValueError('Unknown player. Choose a supported executable.')
    arch = architecture(exe)
    if arch != 'x64' and player != 'vlc':
        raise ValueError('Only VLC supports a 32-bit player')
    if player == 'vlc' and version(exe)[:3] != (3,0,24):
        raise ValueError('This private VLC module requires VLC 3.0.24')
    target = Path(target).resolve()
    if target.exists():
        raise FileExistsError(f'Choose an empty, new destination: {target}')
    if target.is_relative_to(exe.parent) or target.is_relative_to(BASE/'players'):
        raise ValueError('Choose a destination outside the player and source trees')
    if player == 'vlc' and str(target).encode('mbcs', 'replace').decode('mbcs','replace') != str(target):
        raise ValueError('VLC 3 needs a player folder in your Windows code page. Try an ASCII path.')
    payload = components(player, arch)
    for name in payload.values():
        if not (BASE/name).is_file():
            raise FileNotFoundError(f'{name} is missing. Use the release ZIP or build.ps1.')
    target.parent.mkdir(parents=True, exist_ok=True)
    print(tr('Creating a private player copy', 'Создаю отдельную копию плеера'), target, flush=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='.cm-') as tmp:
        stage = Path(tmp)/'app'
        native = stage/'KinoMRX'
        native.mkdir(parents=True)
        copy_player(exe, stage, player)
        for dst, source in payload.items():
            f = stage/dst
            f.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(BASE/source, f)
        if player in ('mpc-hc', 'mpc-be', 'potplayer'):
            settings.make(stage, test=test, player=player, final_folder=target)
        for script in (BASE/'runtime').glob('*.py'):
            shutil.copy2(script, native/script.name)
        for doc in ('THIRD_PARTY.md','README.md','README.ru.md','NOTICE.md','LICENSE'):
            if (BASE/doc).exists():
                shutil.copyfile(BASE/doc, native/doc)
        file_version = version(exe)
        if player == 'potplayer' and not any(file_version) and (stage/'PotPlayer64.dll').exists():
            file_version = version(stage/'PotPlayer64.dll')
        (native/'cinemamixer.json').write_text(json.dumps({
            'player': player, 'exe': exe.name, 'arch': arch, 'version': file_version,
            'cinemamixer': VERSION
        }),encoding='utf8')
        runtime_files.provision(native, Path(cache), offline, local)
        # Before making the folder visible, load both numerical extensions, execute an
        # actual model pass and check FFmpeg. No movie is opened during installation.
        subprocess.run([str(native/'python.exe'), '-I','-B', str(native/'selftest.py')], cwd=native, timeout=150, check=True)
        stage.rename(target)
    if player == 'vlc':
        try:
            subprocess.run([str(target/exe.name),'-I','dummy','--reset-plugins-cache','--ignore-config',
                            '--no-one-instance','--no-media-library','--no-metadata-network-access',
                            '--no-video','--aout=dummy','--play-and-exit','vlc://quit'],
                           cwd=target, creationflags=subprocess.CREATE_NO_WINDOW, timeout=140,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        except (OSError, subprocess.SubprocessError):
            print('VLC cache warm-up failed. The first launch may take longer.')
    return target/exe.name


def main():
    if os.name != 'nt' or sys.version_info < (3,12) or struct.calcsize('P') != 8:
        raise RuntimeError('Windows and Python 3.12+ x64 required. Use Setup.exe on Windows.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', nargs='?', help='Existing player executable')
    root = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))/'CinemaMixer'
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument('--enable', action='store_true', help='Connect the selected player in place')
    operation.add_argument('--disable', action='store_true', help='Remove the selected integration')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--cache', type=Path, default=root/'cache')
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--local-python', action='store_true', help='Use a private copy of this standard CPython 3.14 x64')
    args = parser.parse_args()
    exe = Path(args.exe or chooser())
    if args.enable or args.disable:
        if args.output:
            parser.error('Output applies only to a separate copy')
        import integration
        if args.enable:
            integration.enable(exe, args.cache, args.offline, args.local_python)
            print(tr('Connected. Start your player as usual.', 'Подключено. Запускай плеер как обычно.'), flush=True)
        else:
            integration.disable(exe)
            print(tr('Disconnected.', 'Отключено.'), flush=True)
        return
    label = exe.stem
    if exe.name.lower() == 'vlc.exe':
        label = 'vlc-' + architecture(exe)
    target = args.output or root/'players'/VERSION/label
    result = setup(exe, target, args.cache, args.offline, args.local_python)
    print(tr('Ready. Open your movie with', 'Готово. Открывай фильм через'), result)
    if not args.exe:
        os.startfile(result.parent)


if __name__ == '__main__':
    sys.modules['install'] = sys.modules[__name__]
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(encoding='utf-8', errors='replace')
    try:
        main()
    except Exception as exc:
        print(tr('Setup failed', 'Ошибка установки'), str(exc), file=sys.stderr)
        raise SystemExit(1)
