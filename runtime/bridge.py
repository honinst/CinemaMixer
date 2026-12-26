"""Memory layout shared by the Windows audio adapters and the x64 worker."""
import ctypes, mmap
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
N = 48000
SLOTS = 48
SLOT = 64
RATE = 48000
NAMES = "signature enable speech music effects hint opened blocks locked pos score live relocks channels errors peak_in peak_out gain overrun active touch tick first_audio first_live".split()
gettick = ctypes.windll.kernel32.GetTickCount
gettick.restype = ctypes.c_int32
class Link:
    def __init__(self,token):
        self.name = "Local\\KinoMRX_"+token
        self.mem = mmap.mmap(-1,4096+SLOTS*N*8*4,tagname=self.name)
        self.h = np.ndarray((1024,),np.int32,self.mem)
        self.data = np.ndarray((SLOTS,N,8),np.float32,self.mem,4096)
        if self.h[0]!=0x4B4D5258:
            raise RuntimeError('No active player mapping')
    def reset(self):
        self.h[1]=0
        self.h[SLOT:SLOT+SLOTS]=0
        self.h[19]=0
    def close(self):
        self.h[1]=0
        del self.data,self.h
        self.mem.close()
    def mix(self,original,v,m,e):
        self.h[2:5]=[min(2000,max(0,round(float(x)*1000))) for x in (v,m,e)]
        self.h[1]=int(not original)
    def status(self):
        return dict(zip(NAMES,self.h[:len(NAMES)].tolist()))
    def update(self,sec):
        self.h[5]=max(0,round(sec*RATE))
        self.h[20]=gettick()
    def has(self,k):
        return k>=0 and self.h[SLOT+k%SLOTS]==k+1
    def publish(self,k,data):
        assert 0<=k<=44000 and data.shape==(N,8) and np.isfinite(data).all()
        i=k%SLOTS
        self.h[SLOT+i]=0
        self.data[i]=data
        self.h[SLOT+i]=k+1
    def ahead(self,t):
        k=max(0,int(t))
        for j in range(k,k+SLOTS):
            if not self.has(j):return max(0,j-t)
        return max(0,(k+SLOTS)-t)
