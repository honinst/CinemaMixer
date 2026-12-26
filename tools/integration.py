"""Per-player setup. Only an explicit selection may write to an existing profile."""
import base64
import contextlib
import ctypes as ct
from ctypes import wintypes as w
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import install
from install import BASE, HOSTS, VERSION, tr
import player_config as cfg
import runtime_files

DIRECT = ('mpc-hc', 'mpc-be', 'potplayer')


def key(exe):
    return hashlib.sha256(str(exe.resolve()).lower().encode('utf8')).hexdigest()[:20]


def destination(exe):
    return Path(os.environ['LOCALAPPDATA'])/'CinemaMixer'/'integrations'/key(exe)


def safe(path):
    """Do not walk links or accept redirected installation files."""
    path = Path(path)
    if (not path.is_absolute() or not path.drive.endswith(':') or '..' in path.parts
            or path.resolve() != path or path.is_symlink() or path.is_junction()):
        raise ValueError(tr('Use a local path without links: ', 'Нужен локальный путь без ссылок: ')+str(path))
    return path


def idle(exe):
    """Check only the selected image path. Never terminate a player."""
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    class Entry(ct.Structure):
        _fields_ = [('size', w.DWORD), ('usage', w.DWORD), ('pid', w.DWORD), ('heap', ct.c_size_t),
                    ('module', w.DWORD), ('threads', w.DWORD), ('parent', w.DWORD),
                    ('priority', w.LONG), ('flags', w.DWORD), ('image', w.WCHAR*260)]
    for name, result, args in (
        ('CreateToolhelp32Snapshot',w.HANDLE,[w.DWORD,w.DWORD]),
        ('Process32FirstW',w.BOOL,[w.HANDLE,ct.POINTER(Entry)]),
        ('Process32NextW',w.BOOL,[w.HANDLE,ct.POINTER(Entry)]),
        ('OpenProcess',w.HANDLE,[w.DWORD,w.BOOL,w.DWORD]),
        ('QueryFullProcessImageNameW',w.BOOL,[w.HANDLE,w.DWORD,w.LPWSTR,ct.POINTER(w.DWORD)]),
        ('CloseHandle',w.BOOL,[w.HANDLE])):
        f = getattr(kernel, name)
        f.restype, f.argtypes = result, args
    snap = kernel.CreateToolhelp32Snapshot(2,0)
    if snap == ct.c_void_p(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        entry = Entry()
        entry.size = ct.sizeof(entry)
        ok = kernel.Process32FirstW(snap,ct.byref(entry))
        while ok:
            if entry.image.lower() == exe.name.lower():
                proc = kernel.OpenProcess(0x1000,False,entry.pid)
                try:
                    text, count = ct.create_unicode_buffer(32768), w.DWORD(32768)
                    if (not proc or not kernel.QueryFullProcessImageNameW(proc,0,text,ct.byref(count))
                            or Path(text.value) == exe):
                        raise RuntimeError(tr('Close this player first: ', 'Сначала закрой плеер: ')+exe.name)
                finally:
                    if proc:
                        kernel.CloseHandle(proc)
            ok = kernel.Process32NextW(snap,ct.byref(entry))
    finally:
        kernel.CloseHandle(snap)


def read(path):
    safe(path)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 16*1024**2:
        raise ValueError(tr('Unexpected configuration file: ','Неожиданный файл настроек: ')+str(path))
    return path.read_bytes()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pack(data):
    return None if data is None else base64.b64encode(data).decode('ascii')


def unpack(text):
    return None if text is None else base64.b64decode(text, validate=True)


def write(path, old, new):
    if read(path) != old:
        raise ValueError(tr('File changed during setup: ', 'Файл изменился во время установки: ')+str(path))
    if old == new:
        return
    if new is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.cinemamixer-', delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if old is None:
            tmp.rename(path)  # Windows rename refuses a new competing destination
        else:
            tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class RollbackError(RuntimeError):
    pass


def apply(changes, action):
    completed = []
    try:
        for path, old, new in changes:
            write(path,old,new)
            completed.append((path,new,old))
        action()
    except BaseException as error:
        issues = []
        for item in reversed(completed):
            try:
                write(*item)
            except Exception as exc:
                issues.append(str(exc))
        if issues:
            raise RollbackError(tr('Rollback incomplete. Keep the backup: ', 'Не удалось отменить все изменения. Сохрани копию: ')+', '.join(issues)) from error
        raise


def provision(stage, exe, player, arch, cache, offline, local):
    native = stage/'KinoMRX'
    native.mkdir(parents=True)
    if player in DIRECT:
        shutil.copyfile(BASE/'bin/directshow/KinoMRX.ax',native/'KinoMRX.ax')
    shutil.copyfile(BASE/'bin/directshow/CinemaMixer.exe',stage/'CinemaMixer.exe')
    for script in (BASE/'runtime').glob('*.py'):
        shutil.copyfile(script,native/script.name)
    for doc in ('README.md','README.ru.md','LICENSE','THIRD_PARTY.md'):
        shutil.copyfile(BASE/doc,native/doc)
    (native/'player.path').write_bytes(str(exe).encode('utf-16le'))
    (native/'cinemamixer.json').write_text(json.dumps(dict(
        player=player, exe=exe.name, arch=arch, version=install.version(exe), cinemamixer=VERSION)),encoding='utf8')
    runtime_files.provision(native, Path(cache), offline, local)
    subprocess.run([str(native/'python.exe'), '-I','-B',str(native/'selftest.py')],
                   cwd=native,timeout=150,check=True,creationflags=subprocess.CREATE_NO_WINDOW)


def enable(exe, cache, offline=False, local=False):
    exe = safe(Path(exe).absolute())
    player = HOSTS.get(exe.name.lower())
    if not player:
        raise ValueError(tr('Unknown player','Неизвестный плеер'))
    arch = install.architecture(exe)
    if player != 'vlc' and arch != 'x64':
        raise ValueError(tr('This player must be 64-bit','Нужна 64-разрядная версия плеера'))
    if player == 'vlc' and install.version(exe)[:3] != (3,0,24):
        raise ValueError(tr('VLC 3.0.24 required','Нужен VLC 3.0.24'))
    if (exe.parent/'KinoMRX/cinemamixer.json').exists():
        raise ValueError(tr('Choose the original player instead of a CinemaMixer copy',
                            'Выбери исходный плеер. В этой копии CinemaMixer уже установлен'))
    idle(exe)
    root = safe(destination(exe))
    native = root/'KinoMRX'
    if root.exists():
        raise FileExistsError(tr('Already connected or needs recovery: ', 'Уже подключено или требуется восстановление: ')+str(root))
    if player == 'vlc' and str(root).encode('mbcs','replace').decode('mbcs','replace') != str(root):
        raise ValueError(tr('VLC 3 cannot access this profile path', 'VLC 3 не поддерживает этот путь к профилю'))
    data = dict(format=1, path=str(exe), exe=exe.name, player=player, arch=arch, version=VERSION,
                files={}, prefs=[], registry=[], dirs=[])
    changes = []
    config = {}
    if player in DIRECT:
        import profiles
        ax = native/'KinoMRX.ax'
        if profiles.uses_registry(player,exe):
            data['registry'] = profiles.registry_plan(player,exe,ax)
            if not data['registry']:
                raise ValueError('Empty registry plan')
        else:
            config = profiles.plan(player,exe,ax)
    else:
        folder = safe(cfg.config(player,exe))
        data['profile'] = str(folder)
        if player == 'vlc':
            pref = folder/'vlcrc'
            config[pref] = cfg.vlc_enable(read(pref))
        else:
            cfg.check_scripts(folder)
        for path,source in cfg.plugin_files(player,exe,arch,folder).items():
            if read(path) is not None:
                raise FileExistsError(tr('Existing plug-in, not overwritten: ', 'Уже есть плагин, замена отменена: ')+str(path))
            content = (BASE/source).read_bytes() if source else key(exe).encode('ascii')
            data['files'][str(path)] = digest(content)
            changes.append((path,None,content))
    for path,content in config.items():
        previous = read(path)
        data['prefs'].append(dict(path=str(path), before=pack(previous), after=pack(content)))
        changes.append((path,previous,content))
    for path,_,_ in changes:
        for parent in path.parents:
            if parent.exists():
                break
            if str(parent) not in data['dirs']:
                data['dirs'].append(str(parent))
    root.parent.mkdir(parents=True,exist_ok=True)
    # Fail before downloads if the chosen VLC or portable folder is protected.
    for parent in {next(p for p in path.parents if p.exists()) for path,_,_ in changes}:
        with tempfile.NamedTemporaryFile(dir=parent,prefix='.cm-access-'):
            pass
    print(tr('Preparing and testing the local model…','Подготовка и проверка локальной модели…'),flush=True)
    with tempfile.TemporaryDirectory(dir=root.parent,prefix='.cm-') as tmp:
        stage = Path(tmp)/'app'
        provision(stage,exe,player,arch,cache,offline,local)
        data['owned'] = [str(p.relative_to(stage)) for p in stage.rglob('*') if p.is_file()]
        short = {name:data[name] for name in ('format','path','exe','player','arch','version')}
        (stage/'KinoMRX/rollback.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
        (stage/'KinoMRX/integration.json').write_text(json.dumps(short,ensure_ascii=False),encoding='utf8')
        idle(exe)
        stage.rename(root)
        try:
            apply(changes,lambda: profiles.registry_apply(data['registry']) if data['registry'] else None)
        except Exception as exc:
            partial_registry = data['registry'] and isinstance(exc, profiles.RegistryRollbackError)
            if not isinstance(exc, RollbackError) and not partial_registry:
                root.rename(stage)
                trim_dirs(data,changes)
            raise


def trim_dirs(data, changes):
    # Only directories that setup created, and only if still empty.
    allowed = {p for file,_,_ in changes for p in file.parents}
    for parent in sorted(allowed, key=lambda p: len(p.parts), reverse=True):
        if str(parent) in data['dirs']:
            with contextlib.suppress(OSError):
                parent.rmdir()


def disable(exe):
    exe = safe(Path(exe).absolute())
    root = safe(destination(exe))
    native = root/'KinoMRX'
    marker = native/'integration.json'
    manifest = read(marker)
    if manifest is None:
        raise FileNotFoundError(tr('Player is not connected','Этот плеер не подключён'))
    rollback = native/'rollback.json'
    safe(rollback)
    if rollback.stat().st_size > 48 * 1024**2:
        raise ValueError('Invalid backup size')
    data = json.loads(rollback.read_bytes())
    if json.loads(manifest) != {k:data[k] for k in ('format','path','exe','player','arch','version')}:
        raise ValueError('Mismatched backup')
    player = HOSTS.get(exe.name.lower())
    if (not player or data['format'] != 1 or data['player'] != player or
            Path(data['path']) != exe or data['arch'] not in ('x64','x86')):
        raise ValueError('Incorrect player identity')
    idle(exe)
    changes = []
    if player in DIRECT:
        import profiles
        prefs = {profiles.ini_path(player,exe)}
        paths = {}
    else:
        folder = safe(cfg.config(player,exe))
        if folder != Path(data['profile']):
            raise ValueError(tr('The active profile changed. Restore its location first.',
                                'Путь профиля изменился. Верни прежнее расположение.'))
        prefs = {folder/'vlcrc'} if player == 'vlc' else set()
        paths = cfg.plugin_files(player,exe,data['arch'],folder)
        if data['registry']:
            raise ValueError('Unexpected registry settings')
    if set(map(Path,data['files'])) != set(paths):
        raise ValueError('Unexpected plug-in location')
    for entry in data['prefs']:
        path = Path(entry['path'])
        if path not in prefs:
            raise ValueError('Unexpected player configuration')
        before, after, current = unpack(entry['before']), unpack(entry['after']), read(path)
        if current is None or current == before:
            continue
        if player == 'vlc':
            restored = cfg.vlc_undo(before,after,current)
        else:
            restored = profiles.undo(player,exe,before,after,current)
        changes.append((path,current,restored))
    for path in paths:
        current = read(path)
        if current is not None:
            if digest(current) != data['files'][str(path)]:
                raise ValueError(tr('Plug-in changed. Kept the file: ', 'Плагин изменён. Файл сохранён: ')+str(path))
            changes.append((path,current,None))
    # The runtime owns only files recorded during provisioning. Never erase
    # unrelated additions to it or traverse a reparse point during cleanup.
    owned = []
    for name in data['owned']:
        path = safe(root/name)
        if not path.is_relative_to(root) or path in (marker, rollback, root):
            raise ValueError('Invalid runtime file list')
        owned.append(path)
    apply(changes,lambda: profiles.registry_undo(data['registry'],player,exe) if data['registry'] else None)
    trim_dirs(data,changes)
    for name in ('session.log','session.log.1'):
        owned.append(safe(native/name))
    for path in owned:
        path.unlink(missing_ok=True)
    rollback.unlink()
    marker.unlink()
    dirs = {parent for path in owned for parent in path.parents if parent.is_relative_to(root)}
    for path in sorted(dirs,key=lambda d:len(d.parts),reverse=True):
        with contextlib.suppress(OSError):
            path.rmdir()
    if root.exists():
        print(tr('Additional files were preserved in ', 'Дополнительные файлы сохранены в ')+str(root))
