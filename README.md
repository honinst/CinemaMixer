# CinemaMixer

**Love Christopher Nolan’s movies but can’t make out what the characters are saying?**
Do you turn up the volume only to get blasted by the sounds of battle or a monster’s roar?
Then this plug-in is for you.

CinemaMixer lets you adjust dialogue, music and sound effects separately
while you watch. It processes a few seconds of audio at a time on your
Windows PC and leaves the movie file untouched.

**[Download CinemaMixer for Windows x64](https://github.com/honinst/CinemaMixer/releases/download/v0.1.0-alpha.5/CinemaMixer-Windows-x64-0.1.0-alpha.5.zip)** · [Where to find the mixer](#players) · [Build from source](#build-and-test) · [Russian guide](README.ru.md)

**Try the same scene twice.** Start a local movie at 1×, press **Ctrl+Alt+M**
and wait for **AI active**. Switch between **Original** and **Night**.
Night keeps dialogue at 100% and turns music down to 40% and effects to 25%.
Keep the player volume comfortable for the original soundtrack. You may hear
it briefly at startup and after seeking.

![CinemaMixer with Dialogue at 100%, Music at 40% and Effects at 25%. AI active appears below the sliders.](docs/images/mixer.png)

*The shared Windows panel with Sync collapsed, shown with sample playback data.
[See the controls in your player](docs/PLAYERS.md).*

## Quick start

1. Close the players and extract **CinemaMixer-Windows-x64-0.1.0-alpha.5.zip**.
2. Open **Setup.exe**. Check the players you want, then click **Enable in selected**.
   Nothing is preselected. Use **Add player…** for portable programs the scan
   missed. Only select trusted, extracted players. Wait for each result.
3. Open a local movie in your usual player at normal speed. The mixer starts
   with playback. Press **Ctrl+Alt+M** with the player focused, or click its
   CinemaMixer notification area icon. Closing the panel leaves playback running.
4. To remove, close the player, reopen **Setup.exe**, check it and click
   **Disable in selected**. Keep the extracted setup folder and its cache.

No account, separate server or GPU is required. The first setup needs Internet
access to python.org, PyPI, files.pythonhosted.org and Hugging Face unless the
cache is populated. Downloads are pinned by SHA-256. Setup runs an inference
test on synthetic noise. This alpha is unsigned. Use files you trust.

### Updating VLC

Version **0.1.0-alpha.5** fixes a missing **View → CinemaMixer** entry in
VLC 3.0.24. If you enabled VLC with the alpha.4 installer, extract the new
ZIP into a separate folder. Fully close VLC. In the new **Setup.exe**, select
only that VLC installation and click **Disable in selected**. After it
succeeds, check VLC again and click **Enable in selected**. Reopen VLC
and check [the View menu](docs/PLAYERS.md#vlc). Leave other players enabled.
Keep the old files until the update succeeds. Editing the Lua file by hand
can prevent Setup from undoing the original installation.

## Players

Start playback first. **Ctrl+Alt+M** opens the same Windows mixer in all six
players. Select your player below to see how the controls look and try them
on a scene with speech over music.

| Player | Where to look during playback | What you will see |
| --- | --- | --- |
| [VLC](docs/PLAYERS.md#vlc) | **View → CinemaMixer** | Three rows of percentage buttons. **Sync → Slider** opens the Windows panel. |
| [MPC-HC](docs/PLAYERS.md#mpc-hc) | **Play → Filters → CinemaMixer** | A filter page with three sliders and a **Sync** button. |
| [MPC-BE](docs/PLAYERS.md#mpc-be) | **Play → Filters → CinemaMixer** | The same filter page. Some audio formats stay on Original. |
| [PotPlayer](docs/PLAYERS.md#potplayer) | **Ctrl+Alt+M** or the CinemaMixer icon near the clock | A separate panel for the current movie. |
| [mpv](docs/PLAYERS.md#mpv) | **Alt+M** for the overlay, **Alt+S** for sliders | Levels and shortcuts over the video, or the Windows panel. |
| [mpv.net](docs/PLAYERS.md#mpvnet) | **Alt+M** for the overlay, **Alt+S** for sliders | The same overlay and shortcuts as mpv. |

You only need **one** player. If you want a tested portable x64 build, use
[VLC 3.0.24 for Windows](https://download.videolan.org/pub/videolan/vlc/3.0.24/win64/vlc-3.0.24-win64.7z)
or [mpv x86_64 build afd386480](https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261210/mpv-x86_64-20261210-git-afd386480c.7z).
Extract the 7z archive into a separate folder before choosing the player.

[Check the tested versions and limitations](docs/PLAYERS.md#tested-versions).
The playback checks used silent output to confirm that the mix became active.
Listening quality and lip sync still need a check on your hardware. Technical
details are available for [VLC](players/vlc/README.md),
[DirectShow](players/directshow/README.md) and [mpv / mpv.net](players/mpv/README.md).

The installer, controls and playback notifications default to English.
To use Russian, set `CINEMAMIXER_LANG=ru` before starting the installer
or player. VLC also has an in-player language switch.

Use the notification area menu if Ctrl+Alt+M is taken. Set
`CINEMAMIXER_TRAY=0` or `CINEMAMIXER_HOTKEY=0` before launching a player
to disable either access method.

## Sync and playback status

Press **Ctrl+Alt+M** during playback. Expand **Sync** if needed.

![CinemaMixer with Sync open. The mix plays 50 ms earlier and the correction is saved.](docs/images/sync.png)

*Example with test data. The bottom line shows both the playback state and
the saved offset. [How to adjust timing in each player](docs/PLAYERS.md#sync).*

The signed slider runs from −1000 to +1000 ms in 10 ms steps. Minus moves the
mix earlier, plus later. If the voice arrives after lip movement, try −50 ms.
The mix changes while playback continues. A short fade smooths changes.
The player may already have queued some sound. The correction shifts the
whole AI mix, including its common stereo content, and leaves Original intact.

The automatic matcher aligns samples with the selected embedded track. VLC
and DirectShow verify a sample match even across buffer boundaries. mpv uses
a timestamped virtual track. There is no face or lip analysis. Use the manual
offset if the original dub itself is early or late. The chosen correction is
stored per file and audio track, shared across connected players in the same
Windows profile. Reset to zero removes that entry. Volume presets do not
reset timing.

The panel shows the active mix, original, resync after seeking, buffering or
an error, and the save state. During initial preparation or recovery the source
can play without your custom delay. Automatic on-screen messages announce
stable transitions. DirectShow messages appear only over the foreground
player window. Set `CINEMAMIXER_OSD=0` before starting the player to disable
automatic messages. The mixer panel remains available.

Preferences live under `%LOCALAPPDATA%\CinemaMixer\sync\v1`. Each small
file contains a signed integer. Its name is a digest of file size, at most
96 KiB sampled from the movie and the track number. Renaming a movie
normally preserves the preference. Different edits can map to the same
key if the size and sampled regions are identical. The settings directory
can be overridden with `CINEMAMIXER_SYNC_DIR`.

## What it does

A native adapter follows playback and reports the selected track. A local
worker decodes a short window with FFmpeg and separates it with the
[MRX model](https://huggingface.co/audiojs/mrx) in ONNX Runtime. The player
uses a rolling buffer in memory. VLC and the DirectShow filter match samples
to the source. mpv and mpv.net select a temporary in-memory PCM track.
No whole-film conversion is needed. CinemaMixer does not modify the movie
or upload its audio. Individual players may have their own network features.

Use stereo output and preferably 48 kHz audio. Turn off bitstream passthrough.
Streaming URLs, DRM, external soundtracks and variable speeds are outside this
alpha. CPU speed, stream offsets and unusual track layouts can affect startup
and synchronization. Separation is an estimate and can leave audible artifacts.
VLC 3.0.24 is pinned because its native ABI is version-specific. Its installation
path must fit the Windows code page. Unicode movie names are supported.

## Installation details

Each selected executable gets its own runtime and profile backup under
`%LOCALAPPDATA%\CinemaMixer\integrations`. The component cache is shared.
No change to file associations, shortcuts or system-wide COM registration.

- VLC requires write access to its installation directory for two modules
  and two Lua files. Its active vlcrc receives the mixer, avcodec priority,
  and settings to disable passthrough and time stretching. A protected folder can
  require administrator rights.
- MPC-HC, MPC-BE and PotPlayer use the existing INI or current user's
  registry profile. Other preferred filters can interfere. Setup refuses
  to overwrite conflicting changes to external filters during removal.
- mpv and mpv.net load the DLL and Lua bindings from the active scripts
  directory. Automatic script loading must be enabled. Choose one executable
  per shared profile. A custom command-line profile can bypass the extension.
- Older private copies already contain their own adapter. Pick the original
  executable in Setup. Cache and per-track sync preferences survive removal.

Keep the backup private. It may include personal settings.

If the check fails, read the installer details. ONNX Runtime may need the
[Microsoft VC++ x64 runtime](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).
If no mix appears, verify player version, track, speed, output format and the
integration's `KinoMRX\session.log`. Check logs for private information before
sharing. A VLC session uses temporary control files that may contain media
paths. An interrupted exit can leave them behind.

For an offline installation with Python 3.12+ x64, place the exact files
listed in [runtime_files.py](tools/runtime_files.py) in your cache, including
the embedded Python ZIP, both numerical wheels, the ONNX file and either
the imageio-ffmpeg wheel or the matching FFmpeg binary. Then run

```powershell
.\Setup.exe --offline --cache "C:\CinemaCache"
python -I -B .\install.py --enable "C:\Apps\VLC\vlc.exe" --offline --cache "C:\CinemaCache"
python -I -B .\install.py --disable "C:\Apps\VLC\vlc.exe"
```

`--local-python` optionally copies an installed standard x64 CPython 3.14
instead of downloading an embedded runtime. It excludes site packages.

## Local before / after demo

From the selected `%LOCALAPPDATA%\CinemaMixer\integrations\<id>` directory, run the following with your own media.
Choose a new output file. Times are in seconds and tracks start at 1.

```powershell
.\KinoMRX\python.exe -I -B .\KinoMRX\compare.py "D:\Movies\sample.mkv" ".\comparison.html" --start 30 --track 1 --seconds 8
```

Open the resulting self-contained HTML to compare the stereo reference and
Night at a shared gain. This offline preview uses full stereo inference.
Playback can use a faster shared mask when its buffer runs low. The page
contains your audio. Keep private material out of releases and issue reports.

## Build and test

Use Windows x64, MSVC with x86/x64 C++ tools, a Windows 10 or 11 SDK, the
.NET Framework 4.x compiler and x64 CPython 3.12+ on PATH. From a source checkout

```powershell
.\build.ps1
python -I -B .\tests\test_sync.py
python -I -B .\tests\test_controls.py
python -I -B .\tests\test_integration.py
python -I -B .\tests\test_release.py
python -I -B .\tools\release.py
```

Extract the ZIP from `dist` to run Setup. The GitHub Actions workflow compiles
and tests without installing a player or downloading model weights. It produces
a build artifact. Only the designated release commit on the upstream main
branch can publish the prerelease after the tests pass.

[MIT](LICENSE) covers CinemaMixer. Player and runtime terms are separate.
Read [third-party notices](THIRD_PARTY.md) before redistribution.
