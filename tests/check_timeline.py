"""Check the real FFmpeg decoder against deterministic local timing fixtures.

Use the installed KinoMRX/python.exe to supply NumPy, and the decoder from the
source checkout. Does not play, retain or upload any media.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'runtime'))
os.environ.setdefault('MRX_FFMPEG', str(Path(sys.executable).with_name('ffmpeg.exe')))
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import numpy as np
from decode import Source, overlap_shift

RATE = 48000


def locate(sample, reference):
    # Locate the centre of a one-second test window within +/- 600 ms.
    x = sample[:RATE//2].astype(np.float64)
    reference = reference.astype(np.float64)
    length = 1 << (len(reference)+len(x)-1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(reference, length)*np.conj(np.fft.rfft(x, length)), length)
    index = int(np.argmax(corr[:len(reference)-len(x)+1]))
    norm = np.linalg.norm(x)*np.linalg.norm(reference[index:index+len(x)])
    assert norm > 0 and corr[index]/norm > .95, 'unreliable match'
    return index


def run(tmp):
    pcm = tmp/'input.wav'
    x = np.random.default_rng(24).integers(-5500,5500,size=(22*RATE,2),dtype=np.int16)
    with wave.open(str(pcm), 'wb') as out:
        out.setparams((2,2,RATE,0,'NONE',''))
        out.writeframes(x.astype('<i2').tobytes())
    for suffix, codec in [('mkv','pcm_s16le'), ('mp4','aac'), ('ts','ac3')]:
        movie = tmp/('sample.'+suffix)
        subprocess.run([os.environ['MRX_FFMPEG'], '-v','error','-nostdin','-f','lavfi',
                        '-i','color=c=black:s=160x90:r=25:d=23','-itsoffset','0.375',
                        '-i',str(pcm),'-map','0:v','-map','1:a','-c:v','mpeg2video',
                        '-threads','1','-g','25','-c:a',codec,'-b:a','384k',
                        '-output_ts_offset','2.4',str(movie)], check=True,timeout=40)
        with Source(movie) as source:
            full = source.read(0,0,21)
            if suffix=='mkv':
                assert np.array_equal(full[0,18000:30000], x[:12000,0]/32768.)
                assert not full[0,:18000].any()
            errors=[]
            for start in (3,15,7.321,1):
                block=source.read(0,start,2)
                offset=round((start+.75)*RATE)
                span=round(.60*RATE)
                delta=locate(block[0,36000:],full[0,offset-span:offset+span+RATE//2])-span
                errors.append(delta)
                assert abs(delta) <= 24, (suffix,start,delta)
            if suffix=='mkv':
                # Matroska timestamps round to the closest ms. Adjacent MRX
                # windows must nevertheless join without a sample slip.
                for start in (0,4,8,12):
                    block=source.read(0,start,4.5,continuous=True)
                    assert np.array_equal(block,full[:,start*RATE:start*RATE+block.shape[1]])
            print(suffix, 'seek error in frames at 48 kHz', errors)
    silence = np.zeros((2100,2),np.float32)
    assert overlap_shift(silence,silence,100)==0
    for offset in (-96,-37,0,14,96):
        assert overlap_shift(x[200+offset:3000+offset],x[:4000],200)==offset
    print('PASS movie origin, stream delay, packet rounding, overlapping chunks and backward seeks')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='CinemaMixer-timing-') as work:
        run(Path(work))
