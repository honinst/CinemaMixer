# Windows alpha playback checks

These are observations from development runs on one Windows PC with an Intel
Core i7-4930K. Timings are individual samples, not latency guarantees. All
checks used local files. Automated tests ran with muted or dummy output.

| Host | Evidence | Limit |
| --- | --- | --- |
| VLC 3.0.24 x86 / x64 | The native audio filter was active after seeking a generated video to 108 seconds and selecting stereo after AC-3 5.1. Lua tests exercised EN/RU, original and Night. | Dialog callbacks were driven by a test harness. Qt placement and lip sync need visual review. |
| MPC-HC 2.8.5 x64 | The filter mixed the selected second embedded audio stream in a two-track test. | Test profile uses a null renderer. |
| MPC-BE 1.9.3 x64 | Decoded 48 kHz AC-3 reached the filter via the Windows Resampler DMO. | Integer PCM can take the original path. Forcing the DMO onto it caused a stall in an earlier profile. |
| mpv v0.42.0-269-gafd386480 x64 | Autoloaded the DLL and Lua bindings. A jump from 401 to 3010 seconds returned to the mix after about 5.2 seconds. | Shortcuts were dispatched through the player API. Video output was disabled. |
| mpv.net 7.1.2.0 x64 | The portable build selected the mix, toggled it off and on, and restored it after a jump from about 400 to 3010 seconds in about 5.2 seconds. | The private Lua bindings override the normal Alt+0 action. |
| PotPlayer 1.7.23172.0 x64 | A muted MKV with synthetic stereo PCM was mixed. The separate panel changed bypass, Night and speech-only values during playback. | The internal menu and multiple audio tracks were not verified. |

## Alpha.2 timing and feedback

The reference for automatic alignment is the selected soundtrack. These
tests do not measure lip movement, display latency or the sound card.

| Check | Observation |
| --- | --- |
| Decoder seek vs continuous decoding at 48 kHz | The largest absolute sample offset was 0 in the MP4 and TS fixtures and 8 in MKV (8 / 48000 × 1000 ≈ 0.167 ms). Overlapping windows aligned at the join. |
| VLC x64 and x86 | On the AC-3 test, switching tracks and returning restored +50 and −50 ms respectively. Opening a different file showed 0 ms. After a jump to 108 s, the mix was active at 111.14 s and 112.19 s respectively. |
| PotPlayer | The mixer applied +150, −100 and 0 ms in sequence. The panel reported saving, saved and reset. |
| mpv and mpv.net | A +60 ms correction, reset, original and two seeks were exercised with test output. An mpv impulse at 26.250 s moved to 26.240 s with a −10 ms correction. |
| Panel and filter | Standalone and embedded controls were exercised with rapid edits, two session identifiers, track changes and bypass. The native tests include both delay limits, crossfades and buffer wrap. |

Under concurrent CPU load a separate VLC panel test timed out after a seek.
The standard seek tests passed on both architectures. When processing falls
behind, listen for the original soundtrack until the mix recovers. Check the
brief notifications visually on your system, especially in full screen.

## Alpha.3 player integration

The installer listed the installed MPC-HC x64 and VLC x86 in a read-only scan.
The full setup test used three disposable players with existing profiles and
an offline cache. The real form enabled mpv, mpv.net and VLC x64 in one batch.
The unmodified player executables loaded the mixer automatically on a synthetic
AC-3 file. All three mixed audio with zero reported filter errors. The form
disabled them and preserved the prior volume settings.

Separate playback runs exercised existing INIs. MPC-HC and MPC-BE mixed the
second AC-3 track and the filter entries were removable after the players
rewrote their INIs. PotPlayer automatically mixed stereo PCM through the
external filter and disconnected with the unrelated preferences preserved.
For the two MPC players use `players/directshow/smoke.py --existing` with
an independently staged test copy. The tests clone it before opening files.

Unit tests cover file rollback, conflict handling, edited VLC preferences,
coexisting user profiles and DirectShow registry plans using an in-memory
registry. No live registry profile was changed in the test. The panel launch
test exercised the actual panel with a simulated tray callback. Physical
hotkeys and Explorer's visible notification area need manual confirmation.

## Reproducing checks

- Run `.\build.ps1` for native and profile tests, then
  `python -I -B tests/test_release.py` for the installer, control panel and
  package checks. The suite rejects corrupted cache entries and unsafe paths.
- Run `tests/check_timeline.py` using the installed `KinoMRX/python.exe`
  with `-I -B` and set `MRX_FFMPEG` to the installed FFmpeg executable.
  The script creates temporary synthetic input files and checks seek offsets.
- The [VLC tests](../players/vlc/README.md) include a synthetic seek fixture.
  The [MPC test](../players/directshow/README.md) generates a two-track movie.
  For [mpv](../players/mpv/README.md), use a local file you have permission
  to play. Check for the active mix and the return to the original track.
- To check PotPlayer manually, start a local stereo file, press
  Ctrl+Alt+M and switch between Original, Night and Dialogue only.
  A rising live count in `KinoMRX/session.log` shows that the filter is applying
  the mix. Listen for missing words and compare lip sync before and after a seek.

## Installer

The Windows package was unpacked in a fresh directory. Setup bootstrapped
from the verified embedded CPython ZIP. Each player installation used a local
cache and ran FFmpeg plus two model passes. An installation with an empty
cache and live network downloads remains unverified. No player, model, movie
or recording is included in the Git history or the release archive.
