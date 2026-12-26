"""Cache complex spectra and synthesize independent sources in parallel on CPU."""
import numpy as np
from time import perf_counter
from concurrent.futures import ThreadPoolExecutor
import core
from core import _NFFT,_HOP,_PAD,_WINDOW,_BLOCK,_inverse_window_sum

_pool=None
def configure(workers):
    global _pool
    if _pool is not None:
        _pool.shutdown()
    _pool=ThreadPoolExecutor(max_workers=workers)

def _forward(x,n):
    frames=np.lib.stride_tricks.sliding_window_view(
        np.pad(x, (n//2,n//2),mode='reflect'), n)[::_HOP]
    stft=np.empty((len(frames),n//2+1),dtype=np.complex64)
    for i in range(0,len(frames),_BLOCK):
        sl=slice(i,i+_BLOCK)
        stft[sl]=np.fft.rfft(frames[sl]*_WINDOW[n],axis=-1,norm='ortho')
    return stft,np.abs(stft).T.copy()

def _backward(length,specs,masks,inv,ch,source):
    output=np.zeros(length,dtype=np.float32)
    for n in _NFFT:
        spec=specs[n,ch]
        mask=masks[n][ch,source]
        w=_WINDOW[n]
        stride=n//_HOP
        acc=np.zeros((len(spec)-1)*_HOP+n,dtype=np.float32)
        for start in range(0,len(spec),_BLOCK):
            sl=slice(start,start+_BLOCK)
            prod=spec[sl]*mask[:,sl].T
            frames=np.fft.irfft(prod,n=n,axis=-1,norm='ortho')
            frames*=w
            for phase in range(min(stride,len(frames))):
                block=frames[phase::stride].reshape(-1)
                pos=(start+phase)*_HOP
                acc[pos:pos+block.size]+=block
        output+=acc[n//2:n//2+length]*inv[n]
    return output

def separate(session,x,quick=False,abort=None):
    def check():
        if abort is not None:abort.check()
    check()
    t=perf_counter()
    length=x.shape[1]
    count=1+length//_HOP
    # Queue large transforms first.
    jobs={(n,c):_pool.submit(_forward,x[c],n) for n in reversed(_NFFT) for c in (0,1)}
    specs={}
    inputs={}
    for n in _NFFT:
        mag=np.empty((2,n//2+1,count),np.float32)
        for c in (0,1):
            specs[n,c],val=jobs.pop((n,c)).result()
            mag[c]=val
        # For a low reserve, infer one common mask using both channel magnitudes.
        # Preserve the phase and spectrum of each original channel at synthesis.
        inputs[f'mag_{n}']=(mag[:1]+mag[1:])*.5 if quick else mag
    del val,mag
    t1=perf_counter()
    check()
    masks=dict(zip(_NFFT,session.run([f'mask_{n}' for n in _NFFT],inputs,
                   abort.opts if abort is not None else None)))
    check()
    if quick:
        masks={n:np.broadcast_to(m,(2,*m.shape[1:])) for n,m in masks.items()}
    t2=perf_counter()
    del inputs
    norms={n:_inverse_window_sum(n,count,length) for n in _NFFT}
    futures=[_pool.submit(_backward,length,specs,masks,norms,c,s)
             for s in range(3) for c in range(2)]
    result=np.stack([f.result() for f in futures]).reshape(3,2,length)
    check()
    return result,dict(stft=t1-t,onnx=t2-t1,istft=perf_counter()-t2)
