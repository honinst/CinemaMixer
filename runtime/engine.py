"""Preemptible local separation on an absolute, one-second stereo ring."""
from pathlib import Path
import time,threading
import math
from concurrent.futures import ThreadPoolExecutor,CancelledError
import numpy as np
from bridge import N,RATE,ROOT
import core,fastcore
M_RATE=44100
def convert(x,rate):
    src=RATE if rate==M_RATE else M_RATE
    pad=src//10
    padded=np.pad(x,[(0,0)]*(x.ndim-1)+[(pad,pad)],mode='reflect')
    spectrum=np.fft.rfft(padded,axis=-1)
    length=padded.shape[-1]*rate//src
    if length<padded.shape[-1]:spectrum[...,length//2]=0
    else:spectrum[...,-1]=0
    y=np.fft.irfft(spectrum,n=length,axis=-1)
    return np.ascontiguousarray(y[...,rate//10:-rate//10]*(rate/src),np.float32)

class Job:
    def __init__(self):
        self.cancelled=False
        self.opts=core.ort.RunOptions()
    def cancel(self):
        self.cancelled=True
        self.opts.terminate=True
    def check(self):
        if self.cancelled:raise CancelledError()

class Engine:
    def __init__(self):
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(-1,0x4000)
        self.session=core.load_model(ROOT/'mrx.int8.onnx',3)
        self.workers=ThreadPoolExecutor(max_workers=2,thread_name_prefix='MRX')
        fastcore.configure(4)
        self.fade={n:np.sin(np.linspace(0,np.pi/2,n,dtype=np.float32))**2 for n in [RATE,RATE//2]}
    def infer(self,x,quick=False,abort=None):
        if abort:abort.check()
        if np.max(np.abs(x))<1.e-7:
            return np.zeros((3,2,x.shape[1]),dtype=np.float32)
        orig=convert(x,M_RATE)
        power=np.mean(orig.reshape(2,-1,M_RATE//10)**2,axis=(0,2))
        power=power[power>=max(1.e-12,float(power.mean())*.1)]
        gain=min(10.,max(.12,.034/float(np.sqrt(power.mean())))) if power.size else 1.
        y,_=fastcore.separate(self.session,orig*gain,quick,abort)
        return convert(y/gain,RATE)
    def close(self):
        self.workers.shutdown(wait=True,cancel_futures=True)
        fastcore._pool.shutdown(wait=True,cancel_futures=True)

class Buffer:
    def __init__(self,engine,source,track,link,at=0,paused=False):
        self.engine,self.source,self.track,self.link=engine,source,track,link
        self.stop=threading.Event()
        self.mu=threading.Lock()
        self.sec=at
        self.paused=paused
        self.suspended=False
        self.epoch=1
        self.jobs=[]
        self.error=self.last=None
        self.written=self.cancelled=0
        self.quick=True
        self.first_ready=None
        self.times=[]
        self.thread=threading.Thread(target=self.fill,name='MRX-buffer',daemon=True)
        self.thread.start()
    def update(self,at,paused,seek):
        with self.mu:
            self.sec=at
            self.paused=paused
            if seek:
                self.epoch+=1
                self.cancelled+=len(self.jobs)
                for req in self.jobs:req.cancel()
    def close(self):
        self.stop.set()
        with self.mu:
            for req in self.jobs:req.cancel()
        self.thread.join()
    def fill(self):
        epoch=-1
        next_sec=0
        try:
            while not self.stop.is_set():
                if self.suspended:
                    self.stop.wait(.07)
                    continue
                with self.mu:
                    at=self.sec
                    pause=self.paused
                    changed=epoch!=self.epoch
                    epoch=self.epoch
                pos=max(0,int(at))
                if changed:
                    self.last=None
                    self.quick=True
                    next_sec=max(0,pos-1) if pause else pos
                    fresh=True
                if next_sec<pos and not (pause and fresh and next_sec==pos-1):
                    next_sec=pos
                    fresh=True
                    self.last=None
                k=next_sec
                while k<pos+32 and self.link.has(k):k+=1
                if k>=pos+30 or k>=self.source.duration:
                    self.stop.wait(.07)
                    continue
                reserve=k-at
                # The small first task is delivered as soon as it is ready. When a decoder
                # is already moving, schedule the following tasks ahead of its cursor.
                if fresh and k==pos and not pause and not self.link.has(k):
                    # The first snapshot is already current. A seek needs more lead time
                    # because decoding and stale work may still be winding down.
                    lead = (5 if self.source.duration>600 else 3) + int(self.source.tracks[self.track]["channels"]>2)
                    if self.first_ready is not None:
                        lead = max(2, min(12, math.ceil(self.first_ready+.55)))
                    if self.source.duration-pos < lead+3:
                        lead = max(0,int(self.source.duration-pos)-3)
                    k=min(pos+lead,int(self.source.duration-.001))
                if fresh and k>pos+3:fresh=False
                if reserve<8:self.quick=True
                if reserve>=16:self.quick=False
                quick=self.quick
                size=3 if fresh else 4
                overlap=RATE//2 if quick else RATE
                count=1 if k+size>=self.source.duration or k>pos+24 else 2
                if not pause and self.first_ready is not None and self.first_ready>size*1.5 and reserve<6:
                    # On a busy CPU the two concurrent passes may both finish
                    # behind playback. Give the next short window priority.
                    count=1
                    size=3
                started=time.monotonic()
                x=self.source.read(self.track,k,size*count+overlap/RATE,RATE,continuous=True)
                read_sec=time.monotonic()-started
                with self.mu:
                    if self.stop.is_set():return
                    if epoch!=self.epoch:continue
                    tokens=self.jobs=[Job() for _ in range(count)]
                length=size*RATE
                futures=[self.engine.workers.submit(self.engine.infer,x[:,j*length:(j+1)*length+overlap],quick,tok)
                         for j,tok in enumerate(tokens)]
                try:
                    for j,f in enumerate(futures):
                        try:result=f.result()
                        except Exception:
                            if tokens[j].cancelled or self.stop.is_set():continue
                            raise
                        if epoch!=self.epoch or self.stop.is_set():continue
                        current=k+j*size
                        if j==0 and quick:
                            elapsed=time.monotonic()-started
                            self.first_ready=elapsed if self.first_ready is None else .55*self.first_ready+.45*elapsed
                        if self.last and self.last[0]==current:
                            tail=self.last[1]
                            n=tail.shape[-1]
                            a=self.engine.fade[n]
                            result[:,:,:n]*=a
                            result[:,:,:n]+=tail*(1-a)
                        self.last=(current+size,result[:,:,length:].copy())
                        for sub in range(size):
                            b=np.empty((N,8),np.float32)
                            i=sub*N
                            b[:,:2]=x[:,j*length+i:j*length+i+N].T
                            for z,chan in enumerate((1,0,2)):
                                b[:,2+z*2:4+z*2]=result[chan,:,i:i+N].T
                            if epoch!=self.epoch:break
                            self.link.publish(current+sub,b)
                            self.written+=1
                        next_sec=current+size
                        self.times.append((epoch,current,size,quick,round(read_sec,3),round(time.monotonic()-started,3)))
                        if len(self.times)>120:del self.times[:60]
                        fresh=False
                        del result
                finally:
                    with self.mu:self.jobs=[]
                del x,futures,f
                # If playback overtook us, do not spend another pass on a discarded second.
                if epoch==self.epoch and not self.paused and next_sec<self.sec+1:
                    # Schedule past the measured decode+inference cost instead
                    # of chasing a moving cursor by the same two seconds.
                    lead=max(2,min(12,math.ceil((self.first_ready or 1.5)+.55)))
                    remaining=int(self.source.duration-self.sec)
                    if remaining>2:
                        next_sec=int(self.sec)+min(lead,remaining-2)
                        self.last=None
                        self.quick=True
        except Exception as e:
            if not self.stop.is_set():self.error=e
