# CinemaMixer for mpv and mpv.net on Windows x64

Experimental adapter. Tested on Windows x64 with these player builds.

| Player | Core version from the running player |
| --- | --- |
| mpv, 2026-12-10 x86_64 build | `v0.42.0-269-gafd386480` |
| mpv.net 7.1.2.0 x64 | `v0.41.0-60-g85bf9f4ff` |

Both player processes loaded the DLL and Lua script automatically from
their private profiles. Tests used a local MKV, real FFmpeg and model
inference, video disabled and a null audio device. The tests exercised mpv's
`keypress` commands for Alt+M, Alt+4 and Alt+0, switching the original track
back and forth, and returning to CinemaMixer after a large forward seek.
These checks cover audio routing. Listening quality, physical keyboard
input and lip sync need a separate manual check.

A separate mpv test used a 48 kHz MKV with a 7.5 s container start and two
audio streams delayed by 1.25 s and 0.25 s. The source had an impulse every
five seconds. With all levels at 100%, the test paused to build a 16-second
buffer, then observed the virtual track with FFmpeg's `silencedetect` filter
inside mpv. Times below are relative to the movie timeline.

| Embedded source | Manual delay | Expected impulse | Observed impulse |
| --- | ---: | ---: | ---: |
| 1 | 0 ms | 6.250000 s | 6.250167 s |
| 1 | +60 ms | 11.310000 s | 11.310167 s |
| 1 | −10 ms | 16.240000 s | 16.240167 s |
| 2 after switching | 0 ms | 30.250000 s | 30.249833 s |

These timestamps measure one synthetic input before the audio device.
Real content may have separate issues with timestamps or device latency.

## Requirements

- An x64 build of mpv or mpv.net whose mpv core supports C plugins and the
  client API 2.x symbol table, including `mpv_stream_cb_add_ro`.
- Lua support for the supplied key bindings.
- Automatic script loading enabled. Setup uses `MPV_HOME` or `MPVNET_HOME`
  when specified, the existing `portable_config` folder, or the roaming
  `mpv` or `mpv.net` profile. It preserves existing mpv.conf settings.

Press Ctrl+Alt+M with the player focused, or click its notification area
icon. The plug-in uses the profile's `cinemamixer.id` file to locate the
selected player's per-user runtime.

### Optional private test copy

In the player folder these files belong alongside the packaged runtime.

- `KinoMRX/pythonw.exe`, `KinoMRX/worker.py`, the other runtime files and a
  `KinoMRX/cinemamixer.json` with player set to `mpv` or `mpvnet`.
- `portable_config/mpv.conf`
- `portable_config/scripts/cinemamixer.dll`
- `portable_config/scripts/cinemamixer_keys.lua`

The profile limits read-ahead for local playback. A large network cache or a
custom demuxer profile can prefetch silence from beyond the prepared window.

## Controls

| Key | Action |
| --- | --- |
| Alt+M | Show status, levels and shortcuts |
| Alt+1 / Alt+2 | Dialogue −5 / +5 percentage points |
| Alt+3 / Alt+4 | Music −5 / +5 percentage points |
| Alt+5 / Alt+6 | Effects −5 / +5 percentage points |
| Alt+7 | Night preset, 100 / 40 / 25 (default) |
| Alt+8 | Speech preset, 100 / 0 / 0 |
| Alt+9 | Reset gains to 100 / 100 / 100 |
| Alt+0 | Switch between CinemaMixer and the original track |
| Alt+− / Alt+= | Play the AI mix 10 ms earlier / later |
| Ctrl+Alt+− / Ctrl+Alt+= | Play the AI mix 50 ms earlier / later |
| Alt+Backspace | Clear the timing correction |
| Alt+S | Open the external sync panel when included in the package |

The default language is English. Set `CINEMAMIXER_LANG=ru` before starting
the player to use Russian.
The private profile gives these keys priority over built-in shortcuts,
including mpv.net's Alt+0 zoom shortcut. To keep an existing shortcut,
edit the key list in `cinemamixer_keys.lua`. You can also map a key to
`script-message cinemamixer toggle` or `script-message cinemamixer status`.

Use the minus and equals keys beside the digit row. Plus also works for
the later direction. The timing correction ranges from −1000 to +1000 ms
and moves the entire AI mix, including its base signal. A positive value
delays audio. Bypass plays the original mpv track at its original timing.
CinemaMixer remembers the correction per file and audio track. Alt+M
shows the source track, mix levels, offset and save status. Short messages
indicate when CinemaMixer is buffering, resynchronizing or playing. Set
`CINEMAMIXER_OSD=0` before launch to suppress automatic notifications.
Alt+M and manual keyboard changes still give feedback.

## Playback behavior

Open a local movie and select an embedded audio track. Original playback
continues while the worker prepares several seconds of stereo audio. The
plugin registers a private, seekable in-memory WAV source through libmpv and
selects it as an external track titled CinemaMixer. The stream contains
48 kHz, 16-bit stereo PCM. Changing levels affects audio after the player's
already buffered samples. Switching audio tracks may cause a brief gap.

After a large seek, a rate change away from 1× or an insufficient buffer,
the controller requests the embedded track again. At 1× it can reattach
once enough audio is ready. Selecting the original track manually disables
automatic mixing until you re-enable it. Use Alt+0 for a direct comparison.
Selecting another embedded language reuses the running model. The controller
waits for the new track and a contiguous buffer before switching back to AI.

Current limits include local files under 22,000 seconds, a known duration,
and one embedded audio track at a time. Network sources, separate audio
files, surround output, passthrough and variable-speed mixing are unsupported.
The player rebases the movie timeline to zero. The worker places samples
using the file and stream timestamps. The virtual WAV reads the matching
48 kHz frames with the chosen timing correction and crossfades between
offsets over 20 ms. At the edges of the file a correction may insert up
to one second of silence. Do not override `rebase-start-time=yes`.
If playback stalls or sounds wrong, press Alt+0 and check the original.

## Developer tests

From this directory in an x64 Visual Studio Developer PowerShell, run
`./build.ps1 -Test`. This builds the DLL, checks its exports, and exercises
stream reads, seeks, cancellation, slot validity, stale data, gain routing,
offset impulses, crossfades and changes of track generation or seek epoch.
The build outputs the DLL, Lua file and profile to `build/` by default.

For a worker integration test, place a prepared runtime at `build/KinoMRX/`.
Choose a file with audible content near both positions, at least 60 seconds
apart. The track number is the 1-based audio ordinal. Use an absolute media
path and adjust the offsets in seconds for your file.

```powershell
Push-Location .\build
cl.exe /std:c++17 /utf-8 /nologo /EHsc /O2 /MT /W4 /DNOMINMAX ..\host_test.cpp
.\host_test.exe 'D:\Movies\example.mkv' 1 30 180
Pop-Location
```

The test simulates the mpv client functions, loads the compiled DLL and
launches the actual worker. It checks for nonzero PCM, restores the
original track, reattaches and jumps to the second position. The test
prints elapsed times without opening an audio device. A failed test can
also mean the source is silent or the chosen track is missing. Inspect
`KinoMRX/session.log` for worker errors.

### Automated test in a real player

Use an already prepared CinemaMixer player folder and a local file with
at least 12 seconds of playable audio after both positions. The test
uses a temporary profile and timing store, starts a separate process with
a null audio device, and communicates over a private Windows named pipe.
It checks that the AI stream plays, the shortcuts change the rendered
offset and restore the original track, and mixing returns after forward and
backward seeks. The runtime may append to its ordinary session log.

```powershell
python -I -B .\smoke.py 'D:\Players\CinemaMixer\mpv.exe' 'D:\Movies\example.mkv' --track 1 --start 15 --seek 90
```

Use `mpvnet.exe` in the mpv.net folder for the second player.

### Manual checks

1. Open a movie with two embedded tracks. Confirm Alt+M shows CinemaMixer.
   A DLL warning indicates missing or incompatible C plugin support.
2. Check that the CinemaMixer track is selected once the buffer is ready.
   Compare speech and night presets with Alt+0 bypass. Check lip sync.
3. Seek several minutes forward and backward. Check the original track
   plays while the model catches up, then listen for sync and gaps.
4. Select a different embedded language, pause, resume, change speed to
   1.5× and back to 1×, then open a second movie.
5. Close the player. Verify that its worker exits and no active session
   marker remains in the runtime directory.

## Upstream interfaces

[mpv C plugin loader](https://github.com/mpv-player/mpv/blob/master/player/scripting.c),
[client API](https://github.com/mpv-player/mpv/blob/master/include/mpv/client.h),
[custom stream API](https://github.com/mpv-player/mpv/blob/master/include/mpv/stream_cb.h),
[mpv.net profile handling](https://github.com/mpvnet-player/mpv.net/blob/master/src/MpvNet/Player.cs).
