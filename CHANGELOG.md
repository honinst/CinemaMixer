# Changes

## 0.1.0-alpha.5

- Fix a VLC 3.0.24 startup error that could hide CinemaMixer from the View
  menu. The extension now reads the language setting when opened.
- Add a [guide for all six players](docs/PLAYERS.md) with screenshots,
  a listening test, shortcut keys and help with sync.
- Include the guide and screenshots in the Windows archive.

## 0.1.0-alpha.4

- English is the default for Setup, player controls, tray menus and on-screen
  notifications on all Windows locales. Russian remains available with
  `CINEMAMIXER_LANG=ru`.
- The English quick start links directly to the Windows installer archive.

## 0.1.0-alpha.3

- Select one or more installed players in Setup, with opt-in checkboxes,
  portable executable selection and per-player removal.
- Start the mixer with regular playback. Open the session panel from the
  notification area or press Ctrl+Alt+M in the foreground player.
- Keep the runtime and a recovery copy of affected settings in the Windows
  user profile. Check for collisions before writing and roll back failed edits.

## 0.1.0-alpha.2

- Per-file and per-audio-track delay with ±1 second range, 10 ms steps,
  50 ms buttons, reset and local persistence across players.
- Collapsible English / Russian sync controls, playback and save indicators,
  short automatic on-screen notices and an optional panel for each player.
- Sample alignment across block boundaries, mid/side selection, compensation
  for small slips, seek epochs and a fade when changing timing.
- Timestamp-preserving FFmpeg seeks and aligned overlap between model chunks.
- Seekable mpv mix with delay, stream epochs, controls and buffer monitoring.
- Private installation directories now include the release version.

## 0.1.0-alpha.1

- First combined Windows package for local dialogue, music and effects mixing.
- Native VLC 3.0.24 x86/x64 filter and English / Russian controls.
- DirectShow filter with a property page and separate player profiles.
- mpv and mpv.net support via a seekable audio stream and keyboard bindings.
- Per-player installer, pinned runtime downloads and an offline cache option.
- Local before/after comparison tool. No movies or soundtracks in the archive.

Review the [compatibility table](README.md#players) for per-host test coverage.
