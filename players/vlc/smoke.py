"""Headless check of an installed CinemaMixer VLC copy with synthetic media.

Only a temporary, uniquely named Lua test interface is added to the private
player. The default test uses real menu callbacks and a simulated dialog.
The --seek test decodes video, jumps forward and checks per-track offsets.
No movie, Python packages, audio device or window manager are needed by the test.
The installed local worker must already be functional.
"""
import argparse
import array
import mmap
import os
from pathlib import Path
import random
import re
import secrets
import struct
import subprocess
import tempfile
import time
import wave


DIALOG = """
local buttons = {}
local sync_label
do
    local function widget(text)
        return {text=text, set_text=function(self, t) self.text=t end}
    end
    local test_dialog={}
    function test_dialog:add_button(name, callback, ...)
        local w=widget(name)
        w.cb=callback
        table.insert(buttons,w)
        return w
    end
    function test_dialog:add_label(text, col, row, ...)
        local w=widget(text)
        if col==3 and row==7 then sync_label=w end
        return w
    end
    function test_dialog:del_widget(w) w.removed=true end
    function test_dialog:update() end
    function test_dialog:show() end
    local vlc=setmetatable({dialog=function() return test_dialog end},{__index=vlc})
"""
CALLBACKS = """
end
local function press(name)
    for _,b in ipairs(buttons) do
        if not b.removed and b.text==name then b.cb();return end
    end
    error("Missing callback: "..name)
end
local function shown(prefix,save)
    assert(sync_label and sync_label.text:find(prefix.." · ",1,true)==1,
           "Unexpected offset display: "..(sync_label and sync_label.text or "missing"))
    if save then assert(sync_label.text:find(save,1,true),"Missing save status: "..sync_label.text) end
end
local function read_state(base)
    local f=vlc.io.open(base..".state","r")
    if not f then return end
    local state=f:read("*l")
    local status=f:read("*l")
    local timing=f:read("*l")
    local info=f:read("*l")
    f:close()
    if not state or not status or not timing then return end
    local ms,gen,mode=timing:match("^([+-]?%d+) (%d+) ([0-3])%s*$")
    if not ms or tonumber(gen)==0 then return end
    local save=(info or ""):match("^([0-4]) ")
    return state:match("^%s*(.-)%s*$"),status,tonumber(ms),tonumber(gen),tonumber(mode),tonumber(save)
end
"""
SMOKE = """
local stage=0
local function test_step(base)
    local state,status,ms,gen,mode,save=read_state(base)
    if not state then return end
    local live_ru=status:find("ИИ работает",1,true)
    local before=stage
    if stage==0 then
        activate();press("Sync");shown("0 ms")
        press("+50");press("−10");press("Dialogue only");stage=1
    elseif stage==1 and state=="1 100 0 0" and ms==40 and mode==1 and save==2 then
        press("Refresh");shown("+40 ms","Saved");press("EN / RU");stage=2
    elseif stage==2 and live_ru and ms==40 then
        press("Обновить");shown("+40 мс","Сохранено")
        press("Оригинал");stage=3
    elseif stage==3 and state=="0 100 0 0" and ms==40 and mode==3 then
        press("Ночью");stage=4
    elseif stage==4 and state=="1 100 40 25" and live_ru and ms==40 then
        press("0");stage=5
    elseif stage==5 and ms==0 and save==4 then
        press("Обновить");shown("0 мс","Сброшено")
        press("Свернуть");press("Синхронизация");shown("0 мс");stage=6
    end
    if before~=stage then vlc.msg.info("CM-SMOKE-"..tostring(stage)) end
end
"""
STEP = """
    if bus then
        local ok,err=pcall(test_step,bus)
        if not ok then
            vlc.msg.err("CM-CHECK-ERROR "..tostring(err))
            vlc.misc.quit();break
        end
    end
    if stage==LAST_STAGE then vlc.misc.quit();break end
"""

SEEK = """
local stage, hits = 0, 0
local generation
local function select_track(input, index)
    for _,choice in ipairs(vlc.var.get_list(input,"audio-es")) do
        if choice>=0 then
            index=index-1
            if index==0 then vlc.var.set(input,"audio-es",choice);return end
        end
    end
    error("Audio track not found")
end
local function test_step(base)
    local input=vlc.object.input()
    if not input then return end
    local state,status,ms,gen,mode,save=read_state(base)
    if not state or mode~=1 then return end
    local second=stage==3 or stage==4 or stage==6
    if not status:find(second and "Track 2" or "Track 1",1,true) then return end
    local t=vlc.var.get(input,"time") or 0
    if (stage<2 and t>=90000000) or (stage>=2 and stage<=6 and t<107000000) then return end
    if stage==7 and not vlc.input.item():uri():match("%.wav$") then return end
    if stage==1 and ms~=50 or stage==4 and ms~=-50 then return end
    if ms~=0 and save~=2 then return end
    -- Give the external observer time to confirm live audio from each position.
    hits=hits+1
    if hits<5 then return end
    if stage==0 then
        activate();press("Sync");shown("0 ms");press("+50")
    elseif stage==1 then
        press("Refresh");shown("+50 ms")
        vlc.var.set(input,"time",108000000)
    elseif stage==2 then
        assert(generation==gen and ms==50,"Seek lost the track offset")
        select_track(input,2)
    elseif stage==3 then
        assert(generation~=gen and ms==0,"First track leaked into the second")
        press("+10");shown("0 ms") -- stale generation must not write the offset
        press("Refresh");shown("0 ms");press("−50")
    elseif stage==4 then
        press("Refresh");shown("−50 ms")
        select_track(input,1)
    elseif stage==5 then
        assert(generation~=gen and ms==50,"First track did not retain its offset")
        press("Refresh");shown("+50 ms","Saved");select_track(input,2)
    elseif stage==6 then
        assert(generation~=gen and ms==-50,"Second track did not retain its offset")
        press("Refresh");shown("−50 ms","Saved");vlc.playlist.next()
    elseif stage==7 then
        assert(generation~=gen and ms==0,"New file inherited the previous offset")
        input_changed();press("Refresh");shown("0 ms")
    end
    generation=gen
    stage,hits=stage+1,0
    vlc.msg.info("CM-SEEK-"..tostring(stage))
end
"""


def noise(path):
    rng = random.Random(42)
    with wave.open(str(path), 'wb') as out:
        out.setparams((2, 2, 48000, 0, 'NONE', ''))
        for _ in range(90):
            samples = array.array('h', rng.randbytes(48000 * 4))
            out.writeframes(array.array('h', (n // 8 for n in samples)).tobytes())


def movie(app, path):
    """Generate gray video and two independent AC-3 noise tracks."""
    subprocess.run([
        str(app/'ffmpeg.exe'), '-v', 'error', '-nostdin',
        '-f', 'lavfi', '-i', 'color=c=gray:s=160x96:r=24:d=240',
        '-f', 'lavfi', '-i', 'anoisesrc=a=0.1:d=240:r=48000:s=20',
        '-f', 'lavfi', '-i', 'anoisesrc=a=0.1:d=240:r=48000:s=42',
        '-filter_complex',
        '[1:a]pan=5.1|FL=0.7*c0|FR=0.6*c0|FC=c0|LFE=0.1*c0|BL=0.2*c0|BR=0.2*c0[surround];'
        '[2:a]pan=stereo|FL=0.8*c0|FR=0.9*c0[stereo]',
        '-map', '0:v:0', '-map', '[surround]', '-map', '[stereo]',
        '-disposition:a:0', 'default', '-disposition:a:1', '0',
        '-c:v', 'mpeg4', '-threads', '1', '-c:a', 'ac3', '-b:a:0', '384k', '-b:a:1', '192k', str(path)
    ], check=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)


def observe(proc, marker):
    """Validate each stage against the audio filter, independently of the Lua UI."""
    expected = [(1, False), (1, True), (2, True)]
    done = 0
    rendered = set()
    deadline = time.monotonic() + 155
    last_live = 0
    shared = None
    try:
        while proc.poll() is None:
            if time.monotonic() > deadline:
                raise TimeoutError(f'Video check stalled after {done} of 3 stages')
            time.sleep(.07)
            try:
                if shared is None:
                    token = marker.read_text(encoding='ascii').strip()
                    if not re.fullmatch('[0-9a-f]{32}', token):
                        continue
                    state = marker.parent / f'mix-{token}.state'
                    shared = mmap.mmap(-1, 4096 + 48 * 48000 * 32,
                                       tagname='Local\\KinoMRX_' + token, access=mmap.ACCESS_READ)
                status = state.read_text(encoding='utf-8')
            except OSError:
                continue
            # runtime/bridge.py header: timeline hint, matched sample, live blocks,
            # processing errors and active mode. A stale "AI mix" alone cannot pass.
            h = struct.unpack_from('<47i', shared)
            hint, pos, live, errors, active = h[5], h[9], h[11], h[14], h[19]
            if h[0] != 0x4B4D5258 or errors:
                raise RuntimeError(f'Invalid audio filter header or {errors} processing errors')
            if active != 2 or live <= last_live or abs(pos - hint) > 2*48000:
                continue
            lines = status.splitlines()
            if h[46] == 1 and h[45] == h[41] and h[45]:
                # Verify both signs in the DSP, independently of saved values.
                rendered.add(h[45])
            if done == 3:
                continue
            track, jumped = expected[done]
            if (len(lines) < 3 or f'Track {track}' not in lines[1]
                    or not lines[2].rstrip().endswith(' 1')):
                continue
            if (jumped and pos < 107*48000) or (not jumped and pos >= 90*48000):
                continue
            last_live = live
            done += 1
            print(f'Live track {track} at {pos/48000:.2f} s, {live} mixed blocks')
    finally:
        if shared is not None:
            shared.close()
    return done, rendered


def check(player, seek=False):
    player = player.resolve(strict=True)
    app = player / 'KinoMRX'
    lua = player / 'lua'
    for path in ('vlc.exe', 'portable/vlcrc', 'KinoMRX/worker.py',
                 'KinoMRX/pythonw.exe', 'KinoMRX/cinemamixer.json',
                 'plugins/control/libkinostart_plugin.dll',
                 'plugins/audio_filter/libkinomrx_plugin.dll'):
        if not (player/path).is_file():
            raise FileNotFoundError(f'Missing file in private VLC copy: {path}')
    menu = (lua/'extensions/kinomrx.lua').read_text(encoding='utf-8')
    sync = (lua/'intf/kinosync.lua').read_text(encoding='utf-8')
    anchor = '    -- VLC interrupts'
    if sync.count(anchor) != 1:
        raise ValueError('Unexpected timeline script version')
    name, count = ('SEEK', 8) if seek else ('SMOKE', 6)
    prefix = DIALOG + menu + CALLBACKS + (SEEK if seek else SMOKE)
    code = prefix + sync.replace(anchor, STEP.replace('LAST_STAGE', str(count)) + anchor)
    script = lua/'intf'/('cmtest' + secrets.token_hex(10) + '.lua')
    with tempfile.TemporaryDirectory(prefix='CinemaMixer-') as scratch:
        audio = Path(scratch) / 'Audio check 文字.wav'
        noise(audio)
        files = [str(audio)]
        if seek:
            media = Path(scratch) / 'Video check 文字.mkv'
            movie(app, media)
            files.insert(0, str(media))
        args = [str(player/'vlc.exe'), '--intf=dummy', '--no-one-instance',
                '--no-media-library', '--no-metadata-network-access',
                '--vout=dummy' if seek else '--no-video', '--no-osd',
                '--aout=dummy', '--play-and-exit', '--verbose=2',
                '--lua-intf=' + script.stem, *files]
        with script.open('x', encoding='utf-8') as f:
            f.write(code)
        try:
            offsets = Path(scratch)/'offsets'
            env = dict(os.environ, CINEMAMIXER_LANG='en', CINEMAMIXER_SYNC_DIR=str(offsets))
            with tempfile.TemporaryFile() as log, subprocess.Popen(
                    args, cwd=player, env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=log,
                    creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                marker = app / f'active-{proc.pid}.txt'
                try:
                    if seek:
                        observed, rendered = observe(proc, marker)
                    else:
                        proc.wait(timeout=120)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                log.seek(0)
                data = log.read()
                deadline = time.monotonic() + 10
                while marker.exists() and time.monotonic() < deadline:
                    time.sleep(.1)
                if marker.exists():
                    raise RuntimeError('Worker session is still present after VLC exited')
            for line in data.splitlines():
                if b'CM-CHECK-ERROR ' in line:
                    raise RuntimeError(line.split(b'CM-CHECK-ERROR ', 1)[1].decode('utf-8', 'replace'))
            stages = [i for i in range(1, count+1) if f'CM-{name}-{i}'.encode() in data]
            if proc.returncode or len(stages) != count:
                raise RuntimeError(f'VLC exit {proc.returncode}, completed steps {stages}. '
                                   'Check KinoMRX/session.log and the Windows installation path.')
            if seek and observed != 3:
                raise RuntimeError(f'Confirmed {observed} of 3 filter states. Check KinoMRX/session.log')
            if seek and rendered != {-50, 50}:
                raise RuntimeError(f'Expected both positive and negative DSP corrections, got {rendered}')
            stored = sorted(int(f.read_text(encoding='ascii')) for f in offsets.glob('*.ms'))
            if stored != ([-50, 50] if seek else []):
                raise RuntimeError(f'Unexpected stored offsets after playback: {stored}')
            if seek:
                print('PASS: seek and relock at 108 s, 5.1/stereo offsets, file switch, shutdown')
            else:
                print('PASS: AI mix, EN/RU, original, night, offset, refresh and reset, shutdown')
        finally:
            script.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('player', type=Path, help='Folder containing the private vlc.exe')
    parser.add_argument('--seek', action='store_true', help='Run the video and track switch test')
    args = parser.parse_args()
    check(args.player, args.seek)
