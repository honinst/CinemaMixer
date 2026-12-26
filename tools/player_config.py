"""Locate the active profile and preserve unrelated user preferences."""
import os
from pathlib import Path
import re

from install import tr


def config(player, exe):
    base = exe.parent
    if player == 'vlc':
        portable = base/'portable'
        return portable if portable.is_dir() else Path(os.environ['APPDATA'])/'vlc'
    if player in ('mpv','mpvnet'):
        home = os.getenv('MPVNET_HOME' if player == 'mpvnet' else 'MPV_HOME')
        if home:
            path = Path(home)
            if not path.is_absolute():
                raise ValueError(tr('Use an absolute config path', 'Нужен абсолютный путь к профилю'))
            return path
        portable = base/'portable_config'
        if portable.is_dir():
            return portable
        return Path(os.environ['APPDATA'])/('mpv.net' if player == 'mpvnet' else 'mpv')
    raise ValueError(player)


def plugin_files(player, exe, arch, profile):
    if player == 'vlc':
        return {
            exe.parent/'plugins/audio_filter/libkinomrx_plugin.dll': f'bin/vlc-{arch}/libkinomrx_plugin.dll',
            exe.parent/'plugins/control/libkinostart_plugin.dll': f'bin/vlc-{arch}/libkinostart_plugin.dll',
            exe.parent/'plugins/control/cinemamixer.id': None,
            exe.parent/'lua/extensions/kinomrx.lua': 'players/vlc/kinomrx.lua',
            exe.parent/'lua/intf/kinosync.lua': 'players/vlc/kinosync.lua',
        }
    if player in ('mpv','mpvnet'):
        return {
            profile/'scripts/cinemamixer.dll': 'bin/mpv/cinemamixer.dll',
            profile/'scripts/cinemamixer_keys.lua': 'players/mpv/cinemamixer_keys.lua',
            profile/'cinemamixer.id': None,
        }
    return {}


def check_scripts(folder):
    path = folder/'mpv.conf'
    if path.is_file():
        raw = path.read_bytes().decode('utf-8-sig')
        if re.search(r'(?im)^\s*(?:no-load-scripts\b|load-scripts\s*=\s*(?:no|false|0)\b)', raw):
            raise ValueError(tr('Automatic scripts are disabled in ', 'В профиле отключена загрузка скриптов ') + str(path))


# Only these VLC options belong to this integration. Leave video, UI,
# network, privacy, input, volume, caching and other extensions alone.
OPTIONS = {
    'extraintf': ('core', ('kinostart', 'luaintf')),
    'audio-filter': ('core', ('kinomrx',)),
    'lua-intf': ('lua', 'kinosync'),
    'audio-time-stretch': ('core', '0'),
    'spdif': ('core', '0'),
    'codec': ('core', 'avcodec'),
}


class VlcProfile:
    def __init__(self, data):
        raw = data or b''
        if b'\0' in raw:
            raise ValueError('Invalid VLC configuration')
        self.bom = raw.startswith(b'\xef\xbb\xbf')
        self.lines = raw.decode('utf-8-sig').splitlines(True)
        self.eol = '\r\n' if b'\r\n' in raw else '\n'

    def get(self, key):
        found = [(i, text) for i, text in enumerate(self.lines)
                 if text.strip().split('=', 1)[0].strip() == key and '=' in text]
        if len(found) > 1:
            raise ValueError(tr('Duplicate VLC setting ', 'Дублируется настройка VLC ') + key)
        return found[0] if found else (None, None)

    def value(self, key):
        line = self.get(key)[1]
        return line.split('=', 1)[1].strip() if line else ''

    def replace(self, key, line):
        index = self.get(key)[0]
        if index is not None:
            if line is None:
                del self.lines[index]
            else:
                self.lines[index] = line
        elif line is not None:
            header = '[' + OPTIONS[key][0] + ']'
            index = next((i for i, s in enumerate(self.lines) if s.strip() == header), None)
            if index is None:
                if self.lines and not self.lines[-1].endswith(('\r','\n')):
                    self.lines[-1] += self.eol
                index = len(self.lines)
                self.lines.append(header + self.eol)
            if not self.lines[index].endswith(('\r','\n')):
                self.lines[index] += self.eol
            self.lines.insert(index+1, line)

    def bytes(self):
        return ''.join(self.lines).encode('utf-8-sig' if self.bom else 'utf-8')


def vlc_enable(data):
    cfg = VlcProfile(data)
    if cfg.value('lua-intf') not in ('','kinosync'):
        raise ValueError(tr('VLC is using a different Lua interface', 'В VLC занят интерфейс Lua'))
    if 'kinostart' in cfg.value('extraintf').split(':') or 'kinomrx' in cfg.value('audio-filter').split(':'):
        raise ValueError(tr('This VLC profile already uses CinemaMixer',
                            'Этот профиль VLC уже использует CinemaMixer'))
    for key, (_, value) in OPTIONS.items():
        if key == 'codec' and cfg.value(key):
            # Keep the user's decoder list after avcodec.
            order = [x for x in cfg.value(key).split(',') if x and x != 'avcodec']
            value = ','.join(['avcodec',*order])
        if isinstance(value, tuple):
            parts = [s for s in cfg.value(key).split(':') if s]
            parts.extend(x for x in value if x not in parts)
            value = ':'.join(parts)
        cfg.replace(key, key+'='+value+cfg.eol)
    return cfg.bytes()


def vlc_undo(original, installed, current):
    if current == installed:
        return original
    before, own, now = map(VlcProfile, (original, installed, current))
    for key, (_, spec) in OPTIONS.items():
        if not now.get(key)[1]:
            continue
        if now.value(key) == own.value(key):
            previous = before.get(key)[1]
            if previous and not previous.endswith(('\r','\n')):
                previous += now.eol
            now.replace(key, previous)
        elif isinstance(spec, tuple):
            added = set(own.value(key).split(':')) - set(before.value(key).split(':'))
            updated = [v for v in now.value(key).split(':') if v and v not in added]
            now.replace(key, key+'='+':'.join(updated)+now.eol if updated else None)
    return now.bytes()
