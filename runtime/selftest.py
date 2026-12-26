"""Minimal, completely offline runtime check using deterministic synthetic noise."""
from pathlib import Path
import os
import subprocess
import sys
root = Path(__file__).resolve().parent
sys.path[:0] = [str(root/'deps'), str(root)]
os.environ['OPENBLAS_NUM_THREADS']='1'
os.environ['OMP_NUM_THREADS']='1'
import numpy as np
from engine import Engine
import worker

def main():
    result = subprocess.run([str(root/'ffmpeg.exe'),'-version'],stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,check=True)
    if not result.stdout.startswith(b'ffmpeg version'):
        raise RuntimeError('ffmpeg -version failed')
    engine = Engine()
    try:
        x = np.random.default_rng(11).normal(0.,.02,(2,48000)).astype(np.float32)
        for quick in (True,False):
            out = engine.infer(x, quick=quick)
            if out.shape != (3,2,48000) or not np.isfinite(out).all() or not np.any(out):
                raise RuntimeError('Invalid model output')
        print('PASS  FFmpeg, NumPy, ONNX Runtime, stereo + shared-mask inference')
    finally:
        engine.close()

if __name__ == '__main__':
    main()
