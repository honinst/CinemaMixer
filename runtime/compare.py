"""Create an offline A/B listening page for an excerpt you may use. Never uploads audio."""
import argparse
from base64 import b64encode
import io
import os
from pathlib import Path
import sys
import wave

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root/'deps'), str(root)]
os.environ.update(OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
import numpy as np
from decode import Source
from engine import Engine
from worker import local_path

PAGE = """<!doctype html>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; media-src data:; style-src 'unsafe-inline'">
<title>CinemaMixer • A/B</title>
<style>
body{background:#11171e;color:#eff5fa;font:17px/1.6 system-ui;max-width:47em;padding:6vw;margin:auto}
h1{font-size:clamp(2.1em,6vw,4em);letter-spacing:-.06em;line-height:1.1;margin:.3em 0}
b{color:#7eedd7;text-transform:uppercase;font-size:.8em;letter-spacing:.14em}
section{border-top:1px solid #40505c;padding:1.3em 0}audio{width:100%}
p,small{color:#b2c5d4}h2{margin:0;font-size:1.4em}p{margin:.15em 0 .8em}
</style>
<b>CinemaMixer · Local preview</b><h1>Listen to the same scene.</h1>
<p>Pause one clip before you play the other. Both use the same output gain.</p>
<section><h2>A &nbsp; Original</h2><p>Stereo reference</p>
<audio controls preload="metadata" src="data:audio/wav;base64,@ORIGINAL@"></audio></section>
<section><h2>B &nbsp; Night</h2><p>Dialogue 100% &nbsp; Music 40% &nbsp; Effects 25%</p>
<audio controls preload="metadata" src="data:audio/wav;base64,@NIGHT@"></audio></section>
<small>This local page contains audio. Share it only if you have the rights to that material.</small>
"""


def wav(data):
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as w:
        w.setparams((2, 2, 48000, 0, 'NONE', ''))
        w.writeframes(np.rint(data.T * 32767).clip(-32768, 32767).astype('<i2').tobytes())
    return b64encode(stream.getvalue()).decode('ascii')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('file', type=Path)
    p.add_argument('output', type=Path, help='A new .html file')
    p.add_argument('--track', type=int, default=1, help='1-based embedded audio track')
    p.add_argument('--start', type=float, default=0, help='Start in seconds')
    p.add_argument('--seconds', type=int, default=8, choices=range(2, 16))
    a = p.parse_args()
    source = str(a.file.resolve(strict=True))
    if not local_path(source) or a.output.suffix.lower() != '.html' or a.output.exists():
        p.error('Choose a local input file and a new .html output')
    with Source(source) as src:
        if not (1 <= a.track <= len(src.tracks) and 0 <= a.start <= src.duration - a.seconds):
            p.error('Audio track or interval outside the file')
        x = src.read(a.track-1, a.start, a.seconds)
    engine = Engine()
    try:
        music, speech, _ = engine.infer(x)
    finally:
        engine.close()
    # Keep the common part of the mix exactly as recorded, including the residual.
    night = .25*x + .75*speech + .15*music
    scale = .98/max(.98, float(np.max(np.abs(x))), float(np.max(np.abs(night))))
    html = PAGE.replace('@ORIGINAL@', wav(x*scale)).replace('@NIGHT@', wav(night*scale))
    with a.output.open('x', encoding='utf8') as out:
        out.write(html)
    print(a.output.resolve())


if __name__ == '__main__':
    main()
