"""Private x64 player profiles. Call only for a new portable copy.

The three players use different filter override formats. The graph loads
KinoMRX.ax by path without a COM registration or a registry import.
"""
from pathlib import Path

FILTER = '{8F3C2773-8466-47F5-9E34-784E2F966D13}'
AUDIO = '{73647561-0000-0010-8000-00AA00389B71}'
PCM = '{00000001-0000-0010-8000-00AA00389B71}'
FLOAT = '{00000003-0000-0010-8000-00AA00389B71}'


def _mpc_hc(test):
    lines = [
        '; CinemaMixer / MPC-HC x64',
        '[Settings]', 'SettingsVersion=9',
        'AllowMultipleInstances=1', 'UpdaterAutoCheck=0',
        'HistoryInAppData=0', 'KeepHistory=0', 'RememberFilePos=0',
        'RememberPlaylistItems=0', 'UseSeekPreview=0',
        'FastSeek=1', 'PauseWhenMinimized=0',
        # Do not let first-run GPU detection replace the chosen renderer
        # or initialize MPC Video Renderer settings in the user's registry.
        'LastGPUCheck=1',
    ]
    if test:
        lines += [
            'DSVidRen=8', 'AudioRendererType=Null Audio Renderer (Uncompressed)',
            'Mute=1', 'Volume=0', 'DebugLogMask=2', 'ShowOSD=0',
        ]

    # LAV negotiates the sample rate from the source. MixingLayout is the
    # SPEAKER_FRONT_LEFT | SPEAKER_FRONT_RIGHT bit mask, not a channel count.
    lines += [
        '', r'[Internal Filters\LAVAudio]',
        'Mixing=1', 'MixingLayout=3', 'MixingMode=0', 'ExpandMono=1',
        'DRCEnabled=0', 'SampleFormat_fp32=1', 'SampleFormat_u8=0',
        'Bitstreaming_ac3=0', 'Bitstreaming_eac3=0', 'Bitstreaming_truehd=0',
        'Bitstreaming_dts=0', 'Bitstreaming_dtshd=0',
        '', r'[Filters\x64\0000]', 'SourceType=1', 'Enabled=1',
        'Name=CinemaMixer', 'CLSID=' + FILTER, r'Path=KinoMRX\KinoMRX.ax',
        'LoadType=0', 'Merit=8388608',
    ]
    for prefix in ('org', 'mod'):
        for i, value in enumerate((AUDIO, PCM, AUDIO, FLOAT)):
            lines.append(f'{prefix}{i:04d}={value}')

    if test:
        # Only for the muted integration test. Prevent fallback to installed
        # DirectSound/waveOut and place our preferred filter before the null
        # renderer. FGManager.cpp:2873-2897 assigns ranks in reverse order,
        # so 0000 is ABOVE_DSHOW+3 and null audio is ABOVE_DSHOW+2 (3056).
        for i, (name, clsid) in enumerate((
                ('DirectSound Renderer', '{79376820-07D0-11CF-A24D-0020AFD79767}'),
                ('Audio Renderer', '{E30629D1-27E5-11CE-875D-00608CB78066}')), 1):
            lines += [
                '', rf'[Filters\x64\{i:04d}]', 'SourceType=0', 'Enabled=1',
                'Name=' + name, 'CLSID=' + clsid,
                'DisplayName=@device:sw:{083863F1-70DE-11D0-BD40-00A0C911CE86}\\' + clsid,
                'LoadType=1', 'Merit=2097152',
            ]

    return lines


# System Resampler DMO and the Windows SDK DMOCATEGORY_AUDIO_EFFECT.
RESAMPLER = '{F447B69E-1884-4A7E-8055-346F74D6EDB3}'
AUDIO_EFFECT = '{F3602B3F-0592-48DF-A4CD-674721E7EBEB}'


def _mpc_be(test):
    lines = [
        '; CinemaMixer / MPC-BE x64',
        '[Settings]', 'MultipleInstances=1', 'KeepHistory=0',
        'RememberFilePos=0', 'FastSeek=1', 'UseSmartSeek=0',
        '', '[Playlist]', 'RememberMainPlaylist=0',
        '', r'[Settings\Updater]', 'UpdaterAutoCheck=0',
        '', '[Audio]', 'Mixer=1', 'MixerLayout=2.0',
        'StereoFromDecoder=1', 'AutoVolumeControl=0',
    ]
    if test:
        lines += [
            'AudioRenderer=Null Audio Renderer (Uncompressed)',
            'Mute=1', 'Volume=0',
            '', '[Video]', 'VideoRenderer=10',
        ]

    # MPC-BE stores paired GUIDs in one field (38 characters each).
    lines += [
        '', r'[ExternalFilters\000]', 'SourceType=1', 'Enabled=1',
        'Name=CinemaMixer', 'CLSID=' + FILTER, r'Path=KinoMRX\KinoMRX.ax',
        'LoadType=0', 'Merit=8388608',
        'MT_000=' + AUDIO + PCM, 'MT_001=' + AUDIO + FLOAT,
        # MPC-BE's Audio Switcher connects only to a specific list of hosts.
        # Route PCM through the supported Windows DMO Wrapper first. Later
        # preferred entries have higher merit in BE's graph builder.
        '', r'[ExternalFilters\001]', 'SourceType=0', 'Enabled=1',
        'Name=Resampler DMO', 'CLSID=' + RESAMPLER,
        'DisplayName=@device:dmo:' + RESAMPLER + AUDIO_EFFECT,
        'LoadType=0', 'Merit=8388608',
        # Request this bridge only for float output from the switcher.
        # Forcing it onto native integer PCM can stall MPC-BE at preroll.
        'MT_000=' + AUDIO + FLOAT,
    ]
    return lines


def _potplayer(folder):
    # This host saves an absolute filename. Recalculate it after relocation.
    path = folder / 'KinoMRX' / 'KinoMRX.ax'
    return [
        '; CinemaMixer / PotPlayer x64',
        '[Settings]', 'AllowMultiple=1', 'CheckAutoUpdate=0',
        'AutoUpdateStart=0', 'FastAutoUpdate=0', 'AutoDownloadFile=0',
        '', r'[Override\0000]', 'Type=1', 'Disabled=0',
        'Name=CinemaMixer', 'CLSID=' + FILTER, 'Path=' + str(path),
        'FilterType=0', 'Merit=8388611', 'MeritHi=0',
        'mod0000=' + AUDIO, 'mod0001=' + PCM,
        'mod0002=' + AUDIO, 'mod0003=' + FLOAT,
        '', r'[Override\0001]', 'Type=-2',
    ]


def make(folder, test=False, player='mpc-hc', *, final_folder=None):
    """Write a new portable INI and return its path. No existing INI is replaced.

    Supply final_folder if the copy will be moved after staging. The PotPlayer
    profile is experimental and has no verified silent renderer, so test=True
    is restricted to MPC-HC and MPC-BE.
    """
    folder = Path(folder).resolve()
    encoding = 'utf-8-sig'
    if player == 'mpc-hc':
        stem = 'mpc-hc64'
        lines = _mpc_hc(test)
    elif player == 'mpc-be':
        stem = 'mpc-be64'
        lines = _mpc_be(test)
    elif player == 'potplayer':
        if test:
            raise ValueError('No silent PotPlayer profile available')
        stem = 'PotPlayerMini64'
        lines = _potplayer(Path(final_folder or folder).resolve())
        encoding = 'utf-16'
    else:
        raise ValueError(f'Unknown DirectShow player {player!r}')

    folder.mkdir(parents=True, exist_ok=True)
    ini = folder / (stem + '.ini')
    with ini.open('xb') as f:
        f.write(('\r\n'.join(lines) + '\r\n').encode(encoding))
    if player == 'mpc-hc':
        # Avoid migration of the user's existing AppData history on first run.
        history = folder / (stem + '.history.ini')
        if not history.exists():
            with history.open('xb') as f:
                f.write(b'\xef\xbb\xbf; CinemaMixer\r\n')
    return ini
