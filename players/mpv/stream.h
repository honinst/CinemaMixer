#pragma once
#include "client_abi.h"
#include <windows.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <unordered_map>
#include <vector>
#pragma warning(push)
#pragma warning(disable:4505)
#include "../directshow/mix.h"
#pragma warning(pop)

static_assert(sizeof(void*)==8 && offsetof(Shared,data)==4096 && sizeof(Frame)==32);
namespace cinema {
constexpr int kBytes=4; // two 16-bit output channels
constexpr int kHeader=44;
constexpr int kNoStream=-13;
constexpr int kRate=N;
constexpr int kMaxSec=22000; // gap below unsigned RIFF length limit
inline bool sane(double t){return std::isfinite(t) && t>=0 && t<kMaxSec;}
// Source positions count frames on the same rebased timeline as the virtual
// WAV. The worker accounts for the embedded stream's first PTS and gaps.
enum HeaderIndex {
    appliedMs=41, requestedMs=42, trackGeneration=43, seekEpoch=44, renderedMs=45,
    captureState=46, timelineFrames=48, openSlider=49, seekSerial=50, savedState=51,
    loadedTrack=52
};
enum Capture : LONG { waiting=0, playing=1, buffering=2, bypass=3 };
inline int boundedMs(int ms){return std::clamp(ms,-1000,1000)/10*10;}
inline int delayFrames(int ms){return boundedMs(ms)*(N/1000);}
inline int64_t wavPosition(double seconds){return int64_t(std::llround(seconds*N));}
inline bool requestDelay(volatile LONG *h,LONG generation,int offset){
    if(generation<=0 || generation>32767 || generation!=h[trackGeneration])return false;
    LONG packet=(generation<<16)|(boundedMs(offset)&0xffff);
    InterlockedExchange(h+requestedMs,packet);
    return true;
}

// One map per file. Track changes reuse the model, never an old WAV view.
// The worker publishes loadedTrack only after reopening the selected audio.
struct Session {
    HANDLE mapping{}, stop{}, child{};
    Shared *shared{};
    std::wstring token;
    std::atomic_bool closed{false};
    int64_t frames{};
    std::atomic<uint64_t> view{0};
    std::atomic<uint64_t> starved{0};
    std::atomic<uint64_t> heard{0};
    std::atomic<int> cursor{0};
    std::atomic<int> expectedTrack{1};
    ~Session(){
        finish();
        if(shared)UnmapViewOfFile(shared);
        if(mapping)CloseHandle(mapping);
        if(stop)CloseHandle(stop);
        if(child)CloseHandle(child);
    }
    void finish(){
        if(closed.exchange(true))return;
        if(stop)SetEvent(stop);
    }
    bool alive() const {
        return !closed && child && WaitForSingleObject(child,0)==WAIT_TIMEOUT;
    }
    bool fresh() const {
        auto h=shared->h;
        return h[TOUCH] && DWORD(GetTickCount()-DWORD(h[TOUCH]))<3500;
    }
    int limit() const {
        const LONG length=shared->h[timelineFrames];
        return length>0?std::min<int>(length,int(frames)):int(frames);
    }
    // Ignore samples outside the file. They are intentional silence at
    // the ends of a shifted track. Inside the file every slot must match.
    bool contains(int first,int end) const {
        first=std::max(first,0);end=std::min(end,limit());
        if(end<=first)return true;
        if((end-1)/N-first/N>=SLOTS)return false;
        for(int j=first/N;j<=(end-1)/N;++j)
            if(shared->h[SLOT+j%SLOTS]!=j+1)return false;
        return true;
    }
    bool ready(double at,double seconds,double preroll=0.) const {
        auto h=shared->h;
        if(!sane(at)||!fresh()||!h[ENABLE]||!h[trackGeneration]||h[timelineFrames]<=0 ||
           h[loadedTrack]!=expectedTrack.load())return false;
        int p=int(wavPosition(at));
        if(p<0 || p>=limit())return false;
        int shift=delayFrames(h[appliedMs]);
        int first=std::max(0,p-int(wavPosition(preroll)))-shift;
        int end=std::min(int(frames),p+int(wavPosition(seconds))+1)-shift;
        return contains(first,end);
    }
    std::string url() const {
        std::string id;
        for(wchar_t c:token)id+=static_cast<char>(c); // ASCII GUID
        return "cinemamixer://"+id+"/"+std::to_string(view.load())+".wav";
    }
};

#pragma pack(push,1)
struct Wave {
    char riff[4]={'R','I','F','F'};
    uint32_t total{};
    char wavefmt[8]={'W','A','V','E','f','m','t',' '};
    uint32_t fmt=16;
    uint16_t pcm=1,channels=2;
    uint32_t rate=N,perSecond=N*kBytes;
    uint16_t align=kBytes,bits=16;
    char data[4]={'d','a','t','a'};
    uint32_t payload{};
    explicit Wave(int64_t frames):total(uint32_t(frames*kBytes+36)),payload(uint32_t(frames*kBytes)){}
};
#pragma pack(pop)
static_assert(sizeof(Wave)==kHeader);

struct Reader {
    std::shared_ptr<Session> s;
    uint64_t view;
    LONG generation,epoch;
    std::atomic_bool cancelled{false};
    Wave wave;
    int64_t pos=0;
    float gain[3]={1.f,.4f,.25f};
    bool initial=true;
    int delay=0,nextDelay=0,blend=0;
    static constexpr int fade=960; // 20 ms crossfade of both complete mixes
    explicit Reader(std::shared_ptr<Session> p):s(std::move(p)),view(s->view.load()),
        generation(s->shared->h[trackGeneration]),epoch(s->shared->h[seekEpoch]),wave(s->frames){}
    bool obsolete() const{
        auto h=s->shared->h;
        return h[trackGeneration]!=generation || h[seekEpoch]!=epoch ||
               h[loadedTrack]!=s->expectedTrack.load();
    }
    bool stopped() const {return cancelled || s->closed || s->view.load()!=view || obsolete();}
    static int64_t size(void *cookie){
        return kHeader+static_cast<Reader*>(cookie)->s->frames*kBytes;
    }
    static int64_t seek(void *cookie,int64_t where){
        auto r=static_cast<Reader*>(cookie);
        if(where<0 || where>size(cookie) || r->stopped())return -1;
        r->initial=true;
        return r->pos=where;
    }
    static void close(void *cookie){delete static_cast<Reader*>(cookie);}
    static void cancel(void *cookie){static_cast<Reader*>(cookie)->cancelled=true;}
    void render(char *out,int p,int n){
        auto sh=s->shared;
        auto h=sh->h;
        DWORD tick=GetTickCount();
        // mpv probes the start of the WAV even when playing hours later.
        // Ignore speculative reads for status, starvation, and gain history.
        const int ahead=p-s->cursor.load();
        const bool nearPlayhead=ahead>=-N/10 && ahead<N*3/2;
        auto miss=[&](){
            memset(out,0,n*kBytes);
            if(nearPlayhead && !stopped())s->starved=view;
        };
        if(!s->fresh() || !h[ENABLE] || stopped()){miss();return;}
        const int desired=delayFrames(h[appliedMs]);
        if(initial){delay=nextDelay=desired;blend=0;}
        if(!blend && desired!=delay){
            nextDelay=desired;blend=fade;
        }
        const int src=p-delay,other=p-nextDelay;
        auto validRange=[&](){
            return s->contains(src,src+n) && (src==other || s->contains(other,other+n));
        };
        if(!validRange()){miss();return;}
        const int end=s->limit();
        const float silence[8]={};
        auto samples=[&](int k)->const float*{
            return (k>=0 && k<end)?frame(sh,k)->lr:silence;
        };
        float target[3],delta[3];
        for(int c=0;c<3;++c){
            target[c]=std::clamp(h[SPEECH+c]*.001f,0.f,2.f);
            if(initial)gain[c]=target[c];
            delta[c]=(target[c]-gain[c])/std::min(n,960);
        }
        initial=false;
        float inpeak=0,outpeak=0;
        for(int i=0;i<n;++i){
            if(i<960)for(int c=0;c<3;++c)gain[c]+=delta[c];
            float base=std::min({1.f,gain[0],gain[1],gain[2]});
            const float *raw=samples(other+i);
            float temp[8];
            if(blend){
                const float* previous=samples(src+i);
                const float a=(fade-blend+1)*(1.f/fade);
                for(int j=0;j<8;j++)temp[j]=previous[j]+a*(raw[j]-previous[j]);
                raw=temp;
                if(!--blend)delay=nextDelay;
            }
            int16_t v[2];
            for(int c=0;c<2;c++){
                float y=raw[c]*base;
                for(int j=0;j<3;++j)y+=(gain[j]-base)*raw[2+j*2+c];
                if(!std::isfinite(y))y=0;
                y=soft(y);
                inpeak=std::max(inpeak,std::abs(raw[c]));
                outpeak=std::max(outpeak,std::abs(y));
                v[c]=int16_t(std::clamp(std::nearbyint(y*32768.f),-32768.f,32767.f));
            }
            memcpy(out+i*kBytes,v,kBytes);
        }
        memcpy(gain,target,sizeof(gain));
        if(!validRange() || stopped() || !h[ENABLE]){miss();return;}
        if(!nearPlayhead)return;
        if(!h[BLOCKS]++)h[22]=(LONG)tick;
        h[TICK]=(LONG)tick;
        h[PEAK_IN]=LONG(inpeak*1.e6f);h[PEAK_OUT]=LONG(outpeak*1.e6f);
        h[POS]=p+n;h[LOCKED]++;h[40]++;
        h[renderedMs]=delay/(N/1000);
        s->heard=view;
        if(!h[LIVE]++)h[23]=(LONG)tick;
    }
    static int64_t read(void *cookie,char *out,uint64_t request){
        auto r=static_cast<Reader*>(cookie);
        if(r->stopped())return -1;
        // A partial read is legal. Limit speculative reads to about 43 ms.
        int64_t bytes=std::min<int64_t>(std::min<uint64_t>(request,8192),size(cookie)-r->pos);
        if(bytes<=0)return 0;
        int64_t left=bytes;
        if(r->pos<kHeader){
            int64_t part=std::min<int64_t>(left,kHeader-r->pos);
            memcpy(out,reinterpret_cast<const char*>(&r->wave)+r->pos,size_t(part));
            out+=part;r->pos+=part;left-=part;
        }
        while(left){
            int p=int((r->pos-kHeader)/kBytes);
            int offset=int((r->pos-kHeader)%kBytes);
            int amount=int(std::min<int64_t>(left,(N-p%N)*kBytes-offset));
            if(offset || amount%kBytes){
                char scratch[8192+2*kBytes];
                r->render(scratch,p,(offset+amount+kBytes-1)/kBytes);
                memcpy(out,scratch+offset,amount);
            }else r->render(out,p,amount/kBytes);
            r->pos+=amount;out+=amount;left-=amount;
        }
        return bytes;
    }
};

// mpv keeps custom protocols registered for the lifetime of its core. Store
// an integer lookup key rather than a pointer to the plugin's stack frame.
static std::mutex tableLock;
static std::unordered_map<uintptr_t,std::weak_ptr<Session>> sessions;
static std::atomic<uintptr_t> nextKey{1};
static int openStream(void *user,char *uri,StreamCallbacks *cb){
    try{
        std::lock_guard<std::mutex> lock(tableLock);
        auto i=sessions.find(reinterpret_cast<uintptr_t>(user));
        if(i==sessions.end()||!uri||!cb)return kNoStream;
        auto s=i->second.lock();
        if(!s||s->closed||s->url()!=uri)return kNoStream;
        cb->cookie=new Reader(s);
        cb->read=Reader::read;cb->seek=Reader::seek;cb->size=Reader::size;
        cb->close=Reader::close;cb->cancel=Reader::cancel;
        return 0;
    }catch(...){return kNoStream;}
}
}
