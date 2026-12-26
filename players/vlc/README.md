# CinemaMixer for VLC

This adapter targets **VLC 3.0.24 for Windows**, Win32 and Win64. The installer needs write access to the selected player folder. The plug-ins must match the architecture of `vlc.exe`. The audio worker is a separate x64 process in either case.

## Build and stage

Open the Visual Studio developer prompt for the desired target architecture. From the repository root, run the following command with an unused output directory for each architecture.

```powershell
powershell -NoProfile -File players/vlc/build.ps1 -OutDir bin/vlc-x64
```

For Win32 use an x86 prompt and `bin/vlc-x86`. The script uses MSVC with the static C runtime. The repository installer supplies the worker and its dependencies. Setup merges the active `vlcrc` settings. The `cinemamixer.id` file beside
the control module selects a per-user runtime in `%LOCALAPPDATA%\CinemaMixer\integrations`.
Open the mixer from the View menu, with Ctrl+Alt+M, or from the tray icon.

### Optional private test copy

For a separate test build made with the Python CLI and `--output`, the layout is as follows.

| File | Destination |
|---|---|
| libkinomrx_plugin.dll | plugins/audio_filter/libkinomrx_plugin.dll |
| libkinostart_plugin.dll | plugins/control/libkinostart_plugin.dll |
| kinosync.lua | lua/intf/kinosync.lua |
| kinomrx.lua | lua/extensions/kinomrx.lua |
| CinemaMixer.exe (x64 controls) | CinemaMixer.exe next to vlc.exe |
| vlcrc | portable/vlcrc |
| CinemaMixer worker and runtime | KinoMRX/ including pythonw.exe, worker.py and cinemamixer.json with `"player": "vlc"` |

The dedicated profile starts `kinostart:luaintf`, sets `lua-intf=kinosync` and inserts `audio-filter=kinomrx`. After copying the modules, generate the plug-in cache from the private player folder.

```powershell
.\vlc.exe -I dummy --ignore-config --reset-plugins-cache --no-one-instance --no-media-library --no-metadata-network-access --no-video --aout=dummy --play-and-exit vlc://quit
```

Use an install path representable in the current Windows ANSI code page. If unsure, choose a writable ASCII-only path. VLC 3 converts the Lua script location in [vlclua_dofile](https://github.com/videolan/vlc/blob/3.0.24/modules/lua/vlc.c) before opening the script. The media file itself may have a Unicode name.

## Playback and test

Open your selected `vlc.exe`, play a local movie and choose **View → CinemaMixer**. Use **EN / RU** to change the mixer's language. Set `CINEMAMIXER_LANG=en` or `ru` before starting VLC to override the initial language. Click **Refresh** for the current worker status.

### Audio timing

The mixer follows the selected local audio track. After a seek it plays the original audio until it can match the sound again. With VLC's on-screen display enabled, brief messages in the top left show changes such as preparing the mix, resynchronizing, refilling the buffer and returning to the AI mix. Set `CINEMAMIXER_OSD=0` before starting VLC to disable mixer notices while keeping the status indicator in the controls.

Open **Sync** in the mixer to adjust timing in 10 or 50 ms steps, from −1000 to +1000 ms. Positive values play the AI mix later. Negative values play it earlier. **0** removes the correction for the selected track. **Slider** opens the native controls provided by `CinemaMixer.exe` alongside the private player. Changing levels or temporarily choosing **Original** retains the correction.

Use **Refresh** after switching tracks or making changes in the native controls. Check the offset, lock state and save status in the Sync row. If a track changes before a click, the mixer updates its display and asks you to repeat the adjustment. The worker stores corrections per file content and audio track. Renaming a file preserves its setting. A second copy of the same media uses the same correction.

### Automated checks

To check the installed plug-ins without using a film, window or audio device, run this command with Python 3.10 or newer. Pass the directory containing your private player.

```powershell
python -I -B players/vlc/smoke.py "C:\Apps\CinemaMixer\VLC"
```

The test generates a temporary 48 kHz signal and loads a uniquely named test interface using the installed scripts. It exercises the real filter, model and Lua callbacks with a simulated dialog. It checks the combined effect of rapid adjustments, language changes, presets, saving and resetting an offset, and worker shutdown. Both checks use a temporary preferences directory through `CINEMAMIXER_SYNC_DIR` and remove the test interface afterwards.

Run the optional video test on the same installed copy.

~~~powershell
python -I -B players/vlc/smoke.py --seek "C:\Apps\CinemaMixer\VLC"
~~~

The installed FFmpeg generates a temporary MKV with gray video and independent AC-3 5.1 and stereo tracks. Using a dummy display, VLC seeks to 108 seconds, switches tracks and opens a second file. The test checks that the AI mix locks again, both track offsets (+50 and −50 ms) survive track changes, and the new file starts at zero. It independently checks the filter's count of mixed blocks and matched audio position before and after seeking and on the second track. Its two-second tolerance allows for decode buffers. Neither test measures lip sync, audible quality or Qt layout. For failures see `KinoMRX/session.log`.

## ABI

The minimal layout in `vlc_abi.h` follows the [3.0.24 headers](https://github.com/videolan/vlc/tree/3.0.24/include). Both modules check the VLC version at startup. To verify the layout against an official SDK, compile `sdk_check.c` with a matching MinGW C compiler as described at the top of the file. Recheck both architectures and run the playback test for any new VLC release.
