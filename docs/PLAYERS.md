# Find CinemaMixer in your player

[Download the Windows x64 alpha](https://github.com/honinst/CinemaMixer/releases/tag/v0.1.0-alpha.5) · [Setup instructions](../README.md#quick-start) · [Tested versions](#tested-versions)

[VLC](#vlc) · [MPC-HC](#mpc-hc) · [MPC-BE](#mpc-be) · [PotPlayer](#potplayer) · [mpv](#mpv) · [mpv.net](#mpvnet) · [Sync](#sync) · [Troubleshooting](#troubleshooting)

After you enable a player in **Setup.exe**, open a local movie as usual.
Choose an embedded audio track, use stereo output and play at normal speed.
Click the video, then press **Ctrl+Alt+M**. You can also click the CinemaMixer
icon near the Windows clock. Check the hidden icons under the up arrow.
The panel belongs to the current player session. Close it to keep watching.

![CinemaMixer on Windows. Three horizontal sliders set Dialogue, Music and Effects. The status reads AI active.](images/mixer.png)

*The shared Windows panel with Sync collapsed. Both panel screenshots in this
guide use the real controls with sample playback data.*

## Try it on one scene

1. Pick a scene with speech over music or action. Set the player volume to a
   comfortable level on **Original**. You can hear the original soundtrack
   briefly at startup or after a seek.
2. Choose **Night** and wait for **AI active**. Dialogue stays at 100%,
   music drops to 40% and effects to 25%. These are mixer settings.
   Separation is approximate and some sounds can bleed into another slider.
3. Try **Dialogue only** to hear what the model picked out. If a voice sounds
   thin, bring some background back. Switch between **Original** and **AI mix**
   to compare at the same player volume.

**Reset** sets all three sliders to 100%. **Original** bypasses processing.
You can move each slider from 0% to 200%. A volume preset leaves sync alone.

## VLC

**VLC 3.0.24 · View → CinemaMixer** during playback. A small VLC dialog opens.
Look for **EN / RU**, **Original** and **Enable AI** at the top. Each row has
a percentage between its minus and plus buttons.

![The View menu in VLC with CinemaMixer below VLsub](images/vlc-menu.png)

![CinemaMixer in VLC, with percentage buttons, presets, Refresh and expanded Sync controls](images/vlc.png)

*VLC 3.0.24 on Windows with sample track data. The second screenshot shows
the dialog after clicking Sync. Click **Hide sync** to collapse it.*

- Click **−5** in the **Effects** row to take the edge off an explosion.
  **−25** makes a larger change. The **0 %** button mutes just that row.
- Choose **Night** to restore the starting mix. Use **Original** and
  **Enable AI** for a quick comparison.
- Select **Sync** to reveal the timing buttons. Choose **Slider** for the
  [Windows panel](#sync). After changing tracks or adjusting the slider,
  click **Refresh** in the VLC dialog to read the latest values.

**Upgrading from alpha.4?** [Reconnect VLC using the new Setup](../README.md#updating-vlc).
If the menu entry is missing, check the exact VLC version in **Help → About**
and confirm that Setup had write access to the selected VLC folder.
[Installation details](../README.md#installation-details)

## MPC-HC

**Play → Filters → CinemaMixer** while the movie is playing. This opens the
active filter's property page. Look for **AI mix** and **Original** above the
three sliders and the playback status below them. You can also use
**Ctrl+Alt+M** to open the [shared panel](#find-cinemamixer-in-your-player).

If dialogue gets lost when the score swells, keep **Dialogue** at 100% and
lower **Music** first. Switch to **Original** to check the same passage.
If CinemaMixer is missing from **Filters**, check that your audio decoder
outputs PCM and that another preferred filter has not taken its place.

## MPC-BE

**Play → Filters → CinemaMixer** opens the filter controls during playback.
Use **Night**, then fine-tune **Effects** while the dialogue continues.
**Sync** expands the timing controls below the three faders.

Check the status before judging the result. On MPC-BE 1.9.3 some integer
PCM paths stayed on the original audio. An AC-3 track through Windows
Resampler DMO worked in testing. Try another embedded track with passthrough
off if the panel never reaches **AI active**.
[DirectShow test details](../players/directshow/README.md)

## PotPlayer

**Press Ctrl+Alt+M** with the video in focus, or right-click the CinemaMixer
icon near the clock and choose **Open mixer**. A separate Windows panel
opens with the three sliders [shown above](#find-cinemamixer-in-your-player).
You can do this without opening PotPlayer Preferences.

Try **Night** before increasing the master volume. Wait for **AI active**
and move **Music** or **Effects** up if the room sounds too quiet.
The test used stereo PCM. The in-player property page and switching between
multiple audio tracks have yet to be verified in PotPlayer.

## mpv

**Alt+M** briefly shows the track number, state, three levels, delay and
shortcuts over the video. **Alt+S** opens the [Windows sliders](#sync).
Try **Alt+7** for Night, then **Alt+0** to compare with the original audio.

![The Alt+M overlay in mpv showing the active track, levels, delay and keyboard controls](images/mpv.png)

*Captured in mpv during playback of a synthetic test video with Night active.*

If you see an extra CinemaMixer audio track, that is the mix playing from
memory. Select an embedded track to change languages. Give the mixer time
to follow the new track. [All mpv keys](#keyboard-controls)

## mpv.net

**Alt+M** shows the same on-screen controls as [mpv](#mpv). Press **Alt+S**
for sliders or **Alt+5** to turn effects down by five percentage points.
While CinemaMixer is loaded, **Alt+0** switches audio between AI and the
original. This takes priority over mpv.net's window scaling shortcut.

If the overlay is missing, confirm that you selected **mpvnet.exe** in Setup
and that automatic script loading is enabled in the active profile.

### Keyboard controls

These shortcuts apply to both mpv and mpv.net. For each pair the first key
lowers the level and the second raises it.

| Action | Keys |
| --- | --- |
| Show current levels and shortcuts | **Alt+M** |
| Open the panel with Sync | **Alt+S** |
| Dialogue / Music / Effects | **Alt+1 / 2** · **Alt+3 / 4** · **Alt+5 / 6** |
| Night / Dialogue only / Reset | **Alt+7** · **Alt+8** · **Alt+9** |
| Switch between the AI mix and Original | **Alt+0** |
| Earlier / later by 10 ms | **Alt+minus** / **Alt+equals** |
| Earlier / later by 50 ms | **Ctrl+Alt+minus** / **Ctrl+Alt+equals** |
| Clear the offset for this track | **Alt+Backspace** |

## Sync

**If you see someone speak before you hear them**, try **−50 ms**.
If you hear them before their lips move, try **+50 ms**. Let the player
finish its queued audio before adjusting again. Move the slider in 10 ms
steps for a finer correction, up to one second either way.

![Sync expanded, with Earlier and Later labels. The status shows AI active and a saved offset of minus 50 milliseconds.](images/sync.png)

*In this example the whole AI mix plays 50 ms earlier. Original stays unchanged.*

In any supported player press **Ctrl+Alt+M** and expand **Sync** if needed.
In VLC, use **Sync → Slider** in the extension dialog. In either MPC player,
use **Sync** on the filter page. In mpv or mpv.net, press **Alt+S**.

Wait for **Saved**. The same movie and embedded track share that offset
across connected players in your Windows account. Press **0** in the Sync
section to clear it. Use the player's own delay control if you want to
adjust the original soundtrack.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| **Waiting for sync…** or **Syncing after seek…** | Let playback continue while the mixer aligns with the track. |
| **Low buffer** or **Buffering** | Let the buffer refill. If it keeps happening, check CPU load and return to 1× speed. |
| **Original audio** | Select **Night**. Check the track, stereo PCM output and passthrough settings. |
| No response to **Ctrl+Alt+M** | Click the video first. Try the tray icon, then check that Setup enabled this exact executable. |
| The mix sounds wrong after switching languages | Wait for the new track to become active. Check its own offset under **Sync**. |

This alpha supports local files with embedded audio. Use stereo output,
preferably at 48 kHz. Streaming URLs, DRM, external soundtracks and variable
playback speeds are outside this release. [Setup and logs](../README.md#installation-details)

## Tested versions

| Player on Windows x64 | Select in Setup | Playback check |
| --- | --- | --- |
| VLC 3.0.24, x86 or x64 | `vlc.exe` | Mixing, seeking and track changes on both builds |
| MPC-HC 2.8.5 x64 | `mpc-hc64.exe` | Mixed PCM on the second track |
| MPC-BE 1.9.3 x64 | `mpc-be64.exe` | AC-3 through Windows Resampler DMO |
| PotPlayer 1.7.23172.0 x64 | `PotPlayerMini64.exe` | Stereo PCM |
| mpv x64 build afd386480 | `mpv.exe` | Switching and seeking |
| mpv.net 7.1.2.0 x64 | `mpvnet.exe` | Switching, shortcuts and seeking |

The automated playback tests used silent output. They confirm that the AI
mix became active. Check listening quality and lip sync on your own setup.

[Back to CinemaMixer](../README.md) · [Download the alpha](https://github.com/honinst/CinemaMixer/releases/tag/v0.1.0-alpha.5)
