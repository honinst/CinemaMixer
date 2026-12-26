"""Attach to a player's active DirectShow profile without replacing its settings.

Only external-filter entries are added. INI plans return bytes for the outer
installer's file transaction. Registry plans describe the narrow append, not
arbitrary subkeys or values. All three players load the AX by absolute path.
"""
import codecs
import hashlib
import os
from pathlib import Path
import re

import settings


# exe name, registry profile, external-filter list, numeric section width
_HOSTS = {
    'mpc-hc': ('mpc-hc64.exe', r'Software\MPC-HC\MPC-HC', r'Filters\x64', 4),
    'mpc-be': ('mpc-be64.exe', r'Software\MPC-BE', 'ExternalFilters', 3),
    'potplayer': ('PotPlayerMini64.exe', r'Software\DAUM\PotPlayerMini64', 'Override', 4),
}


class RegistryRollbackError(OSError):
    """Keep the installer record and payload if the profile may still use them."""


def _exe(player, exe):
    path = Path(exe).resolve()
    if player not in _HOSTS or path.name.lower() != _HOSTS[player][0].lower():
        raise ValueError('Unsupported DirectShow executable')
    return path


def ini_path(player, exe):
    local = _exe(player, exe).with_suffix('.ini')
    if local.is_symlink() or local.is_junction():
        raise ValueError('Linked player profile')
    # MPC-BE prioritizes its own directory, then the roaming profile,
    # then HKCU. See CProfile::CProfile() in src/DSUtil/Profile.cpp.
    if player == 'mpc-be' and not local.exists() and os.getenv('APPDATA'):
        roaming = Path(os.environ['APPDATA'])/'MPC-BE'/local.name
        if roaming.is_symlink() or roaming.is_junction():
            raise ValueError('Linked user profile')
        if roaming.is_file():
            return roaming.absolute()
    return local


def uses_registry(player, exe):
    return not ini_path(player, exe).exists()


def _section(player, n):
    _, _, name, width = _HOSTS[player]
    if not 0 <= n < 10**width:
        raise ValueError('External filter list is full')
    return f'{name}\\{n:0{width}d}'


def _filters(player, path):
    """Use the same filter definitions as the known working portable profiles."""
    if player == 'mpc-hc':
        lines = settings._mpc_hc(False)
    elif player == 'mpc-be':
        lines = settings._mpc_be(False)
    else:
        lines = settings._potplayer(path.parent.parent)
    result = []
    for line in lines[lines.index('[' + _section(player, 0) + ']'):]:
        if line.startswith('['):
            result.append({})
        elif line:
            name, value = line.split('=', 1)
            result[-1][name] = int(value) if re.fullmatch(r'-?[0-9]+', value) else value
    result[0]['Path'] = str(path)
    return result


def _decode(raw, player):
    if len(raw) > 32 * 1024**2:
        raise ValueError('Player profile too large')
    if raw.startswith(codecs.BOM_UTF16_LE):
        encoding = 'utf-16'
    elif raw.startswith(codecs.BOM_UTF8):
        encoding = 'utf-8-sig'
    elif not raw:
        encoding = 'utf-16' if player == 'potplayer' else 'utf-8-sig'
    else:
        encoding = 'mbcs' if os.name == 'nt' else 'utf-8'
        try:
            raw.decode('utf-8')
            encoding = 'utf-8'
        except UnicodeError:
            pass
    text = raw.decode(encoding)
    if '\0' in text or (raw and text.encode(encoding) != raw):
        raise ValueError('Unsupported player profile encoding')
    return text, encoding


_HEADER = re.compile(r'(?m)^\[([^\]\r\n]+)\][^\r\n]*(?:\r?\n|$)')


def _parse(text, player):
    """Return only numbered filter sections. Keep all other INI bytes opaque."""
    sections = list(_HEADER.finditer(text))
    rows = {}
    prefix = _HOSTS[player][2].casefold() + '\\'
    for i, match in enumerate(sections):
        name = match[1].casefold()
        if not name.startswith(prefix):
            continue
        suffix = name[len(prefix):]
        if not suffix.isascii() or not suffix.isdigit() or len(suffix) != _HOSTS[player][3]:
            raise ValueError('Unknown external filter section')
        idx = int(suffix)
        if idx in rows:
            raise ValueError('Duplicate external filter section')
        end = sections[i+1].start() if i+1 < len(sections) else len(text)
        props = {}
        for line in text[match.end():end].splitlines():
            if not line.strip() or line.lstrip().startswith((';', '#')):
                continue
            key, sep, val = line.partition('=')
            key = key.casefold()
            if not sep or not key or key in props:
                raise ValueError('Ambiguous external filter entry')
            props[key] = val
        rows[idx] = (match, end, props)
    if sorted(rows) != list(range(len(rows))):
        raise ValueError('External filter numbering is not contiguous')
    return rows


def _is_end(row):
    return str(row.get('type')) in ('-2', '4294967294')


def _check(player, rows):
    count = len(rows)
    sentinel = False
    for index, row in enumerate(rows):
        clsid = str(row.get('clsid', '')).upper()
        if clsid == settings.FILTER:
            raise ValueError('A CinemaMixer filter is already configured')
        if player == 'mpc-be' and clsid == settings.RESAMPLER:
            raise ValueError('MPC-BE already has a Resampler DMO override')
        if player == 'potplayer' and _is_end(row):
            if index != count-1 or len(row) != 1:
                raise ValueError('Ambiguous PotPlayer filter terminator')
            sentinel = True
    return count - int(sentinel), sentinel


def _render(player, index, props, nl):
    return nl.join(['[' + _section(player, index) + ']',
                    *(f'{k}={v}' for k, v in props.items()), ''])


def plan(player, exe, filter_path=None):
    """Read and augment an INI. Call uses_registry() first for real installs."""
    ini = ini_path(player, exe)
    ax = Path(filter_path or (Path(exe).parent/'KinoMRX'/'KinoMRX.ax')).resolve()
    if ax.name.lower() != 'kinomrx.ax' or any(x in str(ax) for x in '\r\n\0'):
        raise ValueError('Invalid filter filename')
    text, encoding = _decode(ini.read_bytes() if ini.exists() else b'', player)
    nl = '\r\n' if '\r\n' in text or '\n' not in text else '\n'
    rows = _parse(text, player)
    idx, sentinel = _check(player, [rows[i][2] for i in range(len(rows))])
    blocks = _filters(player, ax)
    if player == 'mpc-hc' and rows:
        # Preferred filter rank runs in reverse index order in HC. Keep
        # existing relative priorities, including any blocked renderers.
        for i, (marker, _, _) in sorted(rows.items(), key=lambda x: x[1][0].start(), reverse=True):
            text = text[:marker.start(1)] + _section(player, i+1) + text[marker.end(1):]
        if text and not text.endswith('\n'):
            text += nl
        text += _render(player, 0, blocks[0], nl)
    elif sentinel:
        # Keep the user's original end marker and any trailing comments.
        marker = rows[idx][0]
        text = (text[:marker.start()] + _render(player, idx, blocks[0], nl)
                + '[' + _section(player, idx+1) + text[marker.end(1):])
    else:
        if text and not text.endswith('\n'):
            text += nl
        text += ''.join(_render(player, idx+i, props, nl) for i, props in enumerate(blocks))
    return {ini: text.encode(encoding)}


def undo(player, exe, original, installed, current):
    """Remove our entries from a possibly rewritten INI, preserving later edits."""
    _exe(player, exe)
    if current == installed:
        return original
    if not current:
        return current
    text, encoding = _decode(current, player)
    rows = _parse(text, player)
    previous = _parse(_decode(original or b'', player)[0], player)
    expected = _parse(_decode(installed, player)[0], player)
    idx, sentinel = _check(player, [previous[i][2] for i in range(len(previous))])
    if player == 'mpc-hc':
        idx = 0
    if idx not in expected or expected[idx][2].get('clsid', '').upper() != settings.FILTER:
        raise ValueError('Filter not found in installation record')
    if not any(row[2].get('clsid', '').upper() == settings.FILTER for row in rows.values()):
        # The user removed our entry. Do not guess who owns a remaining DMO.
        return current
    remove = set()
    for i, (_, _, props) in rows.items():
        clsid = props.get('clsid', '').upper()
        if clsid == settings.FILTER:
            if props.get('path', '').casefold() != expected[idx][2]['path'].casefold():
                raise ValueError('CinemaMixer path changed in player profile')
            remove.add(i)
        elif player == 'mpc-be' and clsid == settings.RESAMPLER:
            if props.get('displayname', '').casefold() != expected[idx+1][2]['displayname'].casefold():
                raise ValueError('Resampler changed in player profile')
            remove.add(i)
        elif player == 'potplayer' and not sentinel and _is_end(props) and len(props) == 1:
            remove.add(i)
    remaining = 0
    edits = []
    for i in sorted(rows):
        marker, end, props = rows[i]
        if i in remove:
            comments = ''.join(line for line in text[marker.end():end].splitlines(keepends=True)
                               if line.lstrip().startswith((';', '#')))
            edits.append((marker.start(), end, comments))
        else:
            if remaining != i:
                edits.append((marker.start(1), marker.end(1), _section(player, remaining)))
            remaining += 1
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text.encode(encoding)



def _filter_path(exe):
    key = hashlib.sha256(str(exe).lower().encode('utf8')).hexdigest()[:20]
    return Path(os.environ['LOCALAPPDATA'])/'CinemaMixer'/'integrations'/key/'KinoMRX'/'KinoMRX.ax'


def _get_registry(player):
    """Return strict indexed filter entries. No exports of unrelated settings."""
    import winreg as w
    _, root, name, width = _HOSTS[player]
    result = []
    try:
        parent = w.OpenKey(w.HKEY_CURRENT_USER, root + '\\' + name)
    except FileNotFoundError:
        return result
    with parent:
        n = w.QueryInfoKey(parent)[0]
        if n >= 10**width:
            raise ValueError('External filter list too long')
        indexes = {w.EnumKey(parent, i) for i in range(n)}
        if indexes != {f'{i:0{width}d}' for i in range(n)}:
            raise ValueError('Unexpected external filter keys')
        for i in range(n):
            with w.OpenKey(parent, f'{i:0{width}d}') as slot:
                children, size, _ = w.QueryInfoKey(slot)
                if children or size > 10000:
                    raise ValueError('Unexpected external filter data')
                row = {}
                for j in range(size):
                    key, value, kind = w.EnumValue(slot, j)
                    if kind not in (w.REG_DWORD, w.REG_SZ):
                        raise ValueError('Unsupported external filter property')
                    row[key] = value
                result.append(row)
    return result


def _set_registry(player, index, row):
    """Replace one validated list slot. Never recurse through registry keys."""
    import winreg as w
    slot = _HOSTS[player][1] + '\\' + _section(player, index)
    if row is None:
        try:
            w.DeleteKey(w.HKEY_CURRENT_USER, slot)
        except FileNotFoundError:
            pass
        return
    with w.CreateKeyEx(w.HKEY_CURRENT_USER, slot, 0, w.KEY_QUERY_VALUE | w.KEY_SET_VALUE) as key:
        fields = [w.EnumValue(key, i)[0] for i in range(w.QueryInfoKey(key)[1])]
        for k, v in row.items():
            kind = w.REG_DWORD if isinstance(v, int) else w.REG_SZ
            w.SetValueEx(key, k, 0, kind, v)
        names = {k.casefold() for k in row}
        for k in fields:
            if k.casefold() not in names:
                w.DeleteValue(key, k)


def _lower(row):
    return {k.casefold(): v for k, v in row.items()}


def _registry_rows(player, path):
    rows = _filters(player, path)
    if player == 'potplayer':
        rows[-1]['Type'] = 0xfffffffe
    return rows


def _descriptor(records):
    """Treat saved JSON as untrusted. Derive subkeys, payload and target anew."""
    if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict):
        raise ValueError('Invalid registry plan')
    data = records[0]
    if set(data) != {'player', 'exe', 'index', 'sentinel'}:
        raise ValueError('Invalid profile fields')
    player, exe, idx, sentinel = (data[k] for k in ('player', 'exe', 'index', 'sentinel'))
    if type(player) is not str or type(exe) is not str or type(idx) is not int or type(sentinel) is not bool:
        raise ValueError('Invalid profile field types')
    if player != 'potplayer' and sentinel:
        raise ValueError('Unexpected end marker')
    resolved = _exe(player, exe)
    if str(resolved) != exe or not resolved.drive or resolved.drive.startswith('\\'):
        raise ValueError('Expected an absolute local executable path')
    ax = _filter_path(resolved)
    rows = _registry_rows(player, ax)
    _section(player, idx)
    _section(player, idx + len(rows) - 1)
    return player, resolved, idx, sentinel, rows


def registry_plan(player, exe, filter_path):
    """Describe a tail append without storing any other filter's settings."""
    exe = _exe(player, exe)
    if Path(filter_path) != _filter_path(exe) or not uses_registry(player, exe):
        raise ValueError('Unexpected registry filter path or active INI')
    rows = _get_registry(player)
    idx, marker = _check(player, list(map(_lower, rows)))
    records = [dict(player=player, exe=str(exe), index=idx, sentinel=marker)]
    _descriptor(records)
    return records


def _replace_tail(player, index, before, after):
    """Write the filter and any bridge/terminator last-to-first. Roll back
    partial SetValueEx writes too, including the key on which the error arose.
    """
    done = []
    count = max(len(before), len(after))
    try:
        for i in reversed(range(count)):
            done.append(i)
            _set_registry(player, index+i, after[i] if i < len(after) else None)
    except Exception as cause:
        errors = []
        for i in reversed(done):
            try:
                _set_registry(player, index+i, before[i] if i < len(before) else None)
            except Exception as err:
                errors.append(err)
        if errors:
            raise RegistryRollbackError('Could not fully roll back external filter changes') from cause
        raise


def registry_apply(records):
    player, exe, idx, marker, rows = _descriptor(records)
    ax = _filter_path(exe)
    if (not exe.is_file() or not ax.is_file() or ax.resolve() != ax or
            ax.read_bytes() != (Path(__file__).resolve().parents[2]/'bin'/'directshow'/'KinoMRX.ax').read_bytes()):
        raise ValueError('Missing or changed CinemaMixer filter')
    if not uses_registry(player, exe):
        raise ValueError('Player has switched to INI configuration')
    current = _get_registry(player)
    if _check(player, list(map(_lower, current))) != (idx, marker):
        raise ValueError('Filter list changed before installation')
    _replace_tail(player, idx, current[idx:], rows)


def registry_undo(records, expected_player=None, expected_exe=None):
    """Undo an owned tail only. Never overwrite later additions by the user."""
    player, exe, idx, marker, rows = _descriptor(records)
    if expected_player is not None and (player != expected_player or exe != _exe(player, expected_exe)):
        raise ValueError('Registry record belongs to another player')
    current = _get_registry(player)
    tail = current[idx:]
    props = list(map(_lower, tail))
    if not tail or (len(tail) == 1 and player == 'potplayer' and _is_end(props[0])):
        if any(str(_lower(row).get('clsid', '')).upper() == settings.FILTER for row in current):
            raise ValueError('Filter order changed in the player')
        return
    # PotPlayer can write the last real override without an explicit Type=-2
    # end marker. The matching owner CLSID and path remain mandatory.
    omitted_end = player == 'potplayer' and len(tail) == len(rows)-1
    if len(tail) != len(rows) and not omitted_end:
        raise ValueError('External filter list changed. Check filter order in the player.')
    for actual, expected in zip(props, map(_lower, rows)):
        for name in ('clsid', 'path', 'displayname', 'type'):
            if name in expected and str(actual.get(name, '')).casefold() != str(expected[name]).casefold():
                raise ValueError('External filter changed since installation')
        if _is_end(expected) and len(actual) != 1:
            raise ValueError('Unexpected PotPlayer end marker')
    _replace_tail(player, idx, tail, [rows[-1]] if marker else [])
