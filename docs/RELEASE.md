# Windows release checks

1. Start from a clean checkout. Run `.\build.ps1`, the profile tests and
   `python -I -B tests/test_release.py`. Then run `python -I -B tools/release.py`.
2. Extract the single release ZIP into a new folder. Verify the inner
   `SHA256SUMS.txt` manifest and the bootstrap with `.\Setup.exe --check`.
   An optional second argument points to a cache containing the Python ZIP.
3. Test an empty-cache setup with Internet access and repeat offline.
   Check that no player is preselected. Select test players and enable them.
   Confirm normal playback starts the filter. Disable them and verify that
   the original programs, shortcuts and unrelated preferences are intact.
4. Run the adapter-specific smoke tests in the source tree with the installed
   copies. Do CPU-heavy playback tests one at a time. Try the default profile
   as well as the muted harness. Manually listen for sync after seeking and
   after a change of audio track.
5. With a clean VLC 3.0.24 profile, open View and confirm CinemaMixer appears.
   Start playback and open the extension. Change Music by 5 points, switch
   to Original and back, and open Sync. Verify the level after Refresh.
   VLC scans descriptors with a restricted Lua environment. A successful
   audio playback test alone does not exercise extension discovery.
6. Update both language versions of the player table. Record any unsupported
   format and any test that could not be completed.
7. Inspect `git status`, `git diff --check` and the file list of the archive.
   Never attach a player directory, the runtime cache, an A/B page from a
   private film, or captured logs. The workflow also publishes the
   approved prerelease for the exact release commit subject on upstream main.
   Other commits only build and test. Review the release job before approving
   another version. It must never replace a previously published archive.

The version string is in `install.py`. Keep the names in the READMEs
and change log in sync. Upstream downloads and their individual licenses
are listed in `THIRD_PARTY.md`. If replacing CPython, update the matching
name, URL and hash in `tools/Setup.cs` and `tools/runtime_files.py` together.
