"""Windows test for a prepared, private mpv or mpv.net copy. No physical audio output."""
import argparse
import contextlib
import json
import mmap
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import uuid


class Player:
    def __init__(self, process, pipe, marker):
        self.process = process
        self.pipe = pipe
        self.marker = marker
        self.token = None
        self.memory = None

    def call(self, *args):
        request = json.dumps(dict(command=args, request_id=123)) + "\n"
        self.pipe.write(request.encode("utf8"))
        while line := self.pipe.readline():
            reply = json.loads(line)
            if reply.get("request_id") == 123:
                if reply.get("error") not in (None, "success", "property unavailable"):
                    raise RuntimeError(f"{args[0]} failed: {reply.get('error')}")
                return reply.get("data")
        raise RuntimeError("IPC closed before the player replied")

    def get(self, key):
        return self.call("get_property", key)

    def close_map(self):
        if self.memory:
            self.memory.close()
            self.memory = None

    def header(self):
        try:
            token = self.marker.read_text("ascii").strip()
        except OSError:
            return None
        if not re.fullmatch("[a-f0-9]{32}", token):
            return None
        if token != self.token:
            self.close_map()
            self.memory = mmap.mmap(-1, 4096, tagname="Local\\KinoMRX_" + token, access=mmap.ACCESS_READ)
            self.token = token
        return struct.unpack_from("<64i", self.memory)

    def wait(self, what, condition, timeout=30):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            if self.process.poll() is not None:
                raise RuntimeError(f"Player exited with code {self.process.returncode}")
            if condition():
                print(f"PASS {what} ({time.monotonic()-start:.2f} s)", flush=True)
                return
            time.sleep(.05)
        raise TimeoutError(f"{what} timed out. Check KinoMRX/session.log")

    def live(self):
        h = self.header()
        return bool(h and h[11] > 0 and h[19] == 2 and h[46] == 1
                    and self.get("current-tracks/audio/title") == "CinemaMixer")


@contextlib.contextmanager
def launch(exe):
    profile = exe.parent / "portable_config"
    scripts = profile / "scripts"
    if not (scripts/"cinemamixer.dll").is_file() or not (scripts/"cinemamixer_keys.lua").is_file():
        raise FileNotFoundError("Supply the player executable in a prepared CinemaMixer folder")
    with tempfile.TemporaryDirectory(prefix="cm-mpv-test-") as tmp:
        cfg = Path(tmp) / "portable_config"
        (cfg/"scripts").mkdir(parents=True)
        for name in ("cinemamixer.dll", "cinemamixer_keys.lua"):
            shutil.copyfile(scripts/name, cfg/"scripts"/name)
        shutil.copyfile(profile/"mpv.conf", cfg/"mpv.conf")
        env = os.environ.copy()
        env.update(MPVNET_HOME=str(cfg), CINEMAMIXER_SYNC_DIR=str(Path(tmp)/"sync"),
                   LOCALAPPDATA=tmp, APPDATA=tmp)
        name = "cm_mpv_" + uuid.uuid4().hex
        args = [str(exe), "--window-minimized=yes", "--ao=null", "--vo=null",
                "--video=no", "--audio-display=no", "--idle=yes", "--keep-open=no",
                "--config-dir=" + str(cfg), "--input-ipc-server=" + name]
        if exe.name.lower() in ("mpvnet.exe", "mpv.net.exe"):
            args.append("--process-instance=multi")
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
        with subprocess.Popen(args, cwd=exe.parent, env=env, startupinfo=startup,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as p:
            # Bound stalled pipe reads and only terminate the process we launched.
            watchdog = threading.Timer(150, p.terminate)
            watchdog.start()
            try:
                for _ in range(150):
                    if p.poll() is not None:
                        raise RuntimeError(f"Player startup failed ({p.returncode})")
                    try:
                        pipe = open("\\\\.\\pipe\\" + name, "r+b", buffering=0)
                        break
                    except OSError:
                        time.sleep(.1)
                else:
                    raise TimeoutError("Could not open the test IPC pipe")
                with pipe:
                    player = Player(p, pipe, exe.parent/"KinoMRX"/f"active-{p.pid}.txt")
                    try:
                        if "null" not in str(player.get("ao")):
                            raise RuntimeError("Null output not selected")
                        print(player.get("mpv-version"))
                        yield player
                    finally:
                        player.close_map()
                        with contextlib.suppress(OSError):
                            pipe.write(b'{"command":["quit"]}\n')
            finally:
                watchdog.cancel()
                try:
                    p.wait(5)
                except subprocess.TimeoutExpired:
                    p.terminate()


def smoke(player, media, track, start, target):
    player.call("loadfile", str(media), "replace")
    # mpv.net may publish a duration before the demuxer accepts seeks.
    player.wait("file opened", lambda: player.get("duration") and (player.get("time-pos") or 0) > .25)
    if min(target, start) < 0 or max(target, start) > player.get("duration") - 12:
        raise ValueError("Choose positions at least 12 seconds before the end")
    player.call("set_property", "aid", track)
    player.wait("audio selected", lambda: str(player.get("aid")) == str(track)
                and not player.get("seeking"), 5)
    player.call("seek", start, "absolute+exact")
    player.wait("AI stream", player.live)
    if player.header()[25] != track - 1:
        raise RuntimeError("Unexpected source track")
    player.call("keypress", "Alt+m")
    player.call("keypress", "Ctrl+Alt+=")
    player.call("keypress", "Alt+=")
    player.wait("+60 ms rendered", lambda: player.header()[45] == 60, 5)
    player.call("keypress", "Alt+BS")
    player.wait("zero delay", lambda: player.header()[41] == player.header()[45] == 0, 5)
    player.call("keypress", "Alt+0")
    player.wait("original track", lambda: str(player.get("aid")) == str(track), 5)
    player.call("keypress", "Alt+0")
    player.wait("AI restored", player.live)
    for position in (target, start):
        serial = player.header()[50]
        epoch = player.header()[44]
        player.call("seek", position, "absolute+exact")
        player.wait("seek registered", lambda: player.header()[50] != serial, 5)
        player.wait(f"AI after seek to {position:g} s",
                    lambda: player.live() and player.header()[44] != epoch)
    if player.header()[14]:
        raise RuntimeError("Adapter reported audio errors")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("player", type=Path)
    parser.add_argument("media", type=Path)
    parser.add_argument("--track", type=int, default=1, help="1-based embedded audio track")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--seek", type=float, default=60)
    options = parser.parse_args()
    if os.name != "nt" or options.player.name.lower() not in ("mpv.exe", "mpvnet.exe", "mpv.net.exe"):
        parser.error("Use the Windows player executable")
    if options.track < 1 or abs(options.start-options.seek) < 15:
        parser.error("Select a valid audio track and positions at least 15 seconds apart")
    with launch(options.player.resolve(strict=True)) as client:
        smoke(client, options.media.resolve(strict=True), options.track, options.start, options.seek)
