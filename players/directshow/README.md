# CinemaMixer for DirectShow

Select the existing player in **Setup.exe**. CinemaMixer adds an external
filter by absolute path to the current INI or the current user's registry
settings. The filter does not need system-wide COM registration. Keep other
preferred filters and passthrough in mind if the mixer stays inactive.

During playback, use **Ctrl+Alt+M** or the notification area icon.
The table also lists the conventional INI names for portable installations.

| Player | Portable profile | Where to look during playback |
| --- | --- | --- |
| MPC-HC x64 | `mpc-hc64.ini` | Play → Filters → CinemaMixer |
| MPC-BE x64 | `mpc-be64.ini` | Play → Filters → CinemaMixer |
| PotPlayer x64 | `PotPlayerMini64.ini` | Ctrl+Alt+M or the tray icon |

Start the prepared player and open a local file with 48 kHz audio. Keep audio
decoding enabled and turn off bitstream passthrough. Play at normal speed.
Use **Night** for a 100% dialogue, 40% music and 25% effects mix. **Original**
bypasses the mix. **Reset** restores all three levels to 100%. The sliders
affect the current session. The panel opens in English. To use Russian, set
`CINEMAMIXER_LANG` to `ru`
before launching the player. The profile leaves the player's language and
audio track preferences unset.

## Timing controls

Open **Sync** to adjust the AI mix from 1,000 ms earlier to 1,000 ms later.
The slider moves in 10 ms increments. The two step buttons change the delay by
50 ms. Positive values play audio later. **0** removes the saved correction
for the current audio track. **Reset** in the presets row only resets levels.
The controls stay disabled until the worker has identified the track.

The bottom row shows the playback state and current correction even when
**Sync** is collapsed. Wait for **Saved** before closing the player. A separate
line displays worker messages, including errors. During a seek the original
audio continues while the AI mix synchronizes again.

## PotPlayer controls

PotPlayer 1.7.23172.0 x64 loaded the filter and mixed 48 kHz stereo PCM in a
muted MKV test. Multiple-track selection and the in-player property page are
unverified. The tray icon opens a panel bound to the current session. Close it
without stopping playback. Night mode works with the panel closed.

## MPC-BE audio routing

MPC-BE 1.9.3 checks the downstream filter class in its Audio Switcher.
The profile uses the Windows Resampler DMO for floating-point output so
CinemaMixer can receive decoded samples. This needs the Windows DMO Wrapper
and Resampler components. The profile leaves native integer PCM on the
regular playback path. Forcing the DMO onto integer PCM stalled playback in
a Matroska test. Try MPC-HC for files whose decoder only offers integer PCM.

## How the filter finds the track

At pause and play, the filter asks the DirectShow graph for a local filename
through `IFileSourceFilter`. It reads the selected audio index through
`IAMStreamSelect`, preferring the file source and consulting the audio switcher
when needed. Audio tracks are numbered separately from video and subtitles.
If the host does not expose track selection and there is at most one connected
audio output, the filter tries the first audio stream. The mix starts only
after the incoming samples match the worker's reference stream. Playback
continues with original audio while waiting for a match.

- If a track change does not register, pause and resume. Reopen the file if
  needed. Attached audio files and graphs with multiple possible sources
  can prevent an unambiguous match. Use an embedded track for testing.
- If CinemaMixer is missing from the active filters, check the player bitness,
  the private INI and the path to the filter. Reopen the file after a change.
- For PotPlayer, check **Preferences → Filter Control → Filter Priority
  (Overall)**. Verify that CinemaMixer is listed and preferred. The generated
  override has an absolute path. Prepare a fresh copy after moving the player.
  This profile depends on undocumented host behavior. The built-in graph may
  omit the filter or the property page, or hide the track and path. A
  DirectShow splitter and audio decoder may be required. Use an MPC build
  if the page or the PCM stream remains unavailable.

## Build and test

The repository build supplies the MSVC and SDK environment. To run this
adapter separately, open x64 Developer PowerShell with a Windows SDK and
Python on PATH, then run the following from the repository root.

```powershell
.\players\directshow\build.ps1 -OutDir .\bin\directshow -Test
```

The native tests instantiate the actual filter and two property page entry
points in hidden windows, exercise both languages, and seek in a silent
two-second WAV through a graph with a stub DSP and a null renderer. The
Python tests check the three private profile formats and existing-file
protection. These tests run independently of installed players and model
weights. They do not establish playback compatibility with a particular
player version.

For an installed MPC copy, run the following from the repository root.
Replace the final argument with the folder containing the private player.

~~~powershell
python.exe -I -B .\players\directshow\smoke.py ".\private-mpc-be"
~~~

This integration test clones the player and worker in a temporary directory,
creates a 45-second Matroska fixture with two distinct synthetic AC-3 tracks
and requests null audio and video renderers with muted volume. It checks
that the second track was selected, a signal matched the worker, the filter
changed the samples and the worker closed. It does not open a personal movie.

Deployment also requires the repository's worker, model and runtime. The
filter starts the adjacent `pythonw.exe` with `-I -B`, the adjacent `worker.py`,
the player PID and a per-instance token. It uses local shared memory and a
stop event. The audio thread only processes incoming samples and shared data.
The two COM factories export the filter and its property page from one binary.
MPC can instantiate the page directly through `ISpecifyPropertyPages2`.

## Profile references

- [MPC-HC profile handling](https://github.com/clsid2/mpc-hc/blob/e57fb9d7d/src/mpc-hc/AppSettings.cpp)
  and [filter ordering](https://github.com/clsid2/mpc-hc/blob/e57fb9d7d/src/mpc-hc/FGManager.cpp).
- [MPC-BE external filters](https://github.com/Aleksoid1978/MPC-BE/blob/master/src/apps/mplayerc/AppSettings.cpp),
  [stream switcher](https://github.com/Aleksoid1978/MPC-BE/blob/master/src/filters/switcher/AudioSwitcher/StreamSwitcher.cpp)
  and [property page interface](https://github.com/Aleksoid1978/MPC-BE/blob/master/src/filters/filters/InternalPropertyPage.h).
- PotPlayer's profile is based on public third-party examples of
  [override entries](https://github.com/gaoliang/configs/blob/master/PotPlayerMini64.ini)
  and [UTF-16 INI generation](https://github.com/cute-aaa/MLVR/blob/master/MLVR.bat).
