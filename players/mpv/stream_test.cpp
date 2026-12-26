#include "stream.h"
#include <cassert>
#include <cstdio>

using namespace cinema;

int main(){
    // Verify the actual DLL has the exports the mpv loader resolves.
    auto dll=LoadLibraryW(L".\\cinemamixer.dll");
    assert(dll);
    for(auto name:{"mpv_open_cplugin","pfn_mpv_stream_cb_add_ro","pfn_mpv_command",
                   "pfn_mpv_client_api_version","pfn_mpv_get_property",
                   "pfn_mpv_get_property_string","pfn_mpv_wait_event","pfn_mpv_free"}){
        assert(GetProcAddress(dll,name));
    }
    FreeLibrary(dll);

    auto s=std::make_shared<Session>();
    s->mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Shared),nullptr);
    assert(s->mapping);
    s->shared=static_cast<Shared*>(MapViewOfFile(s->mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Shared)));
    assert(s->shared);
    s->token=L"ad8c19";s->frames=21000LL*N;
    auto h=s->shared->h;
    h[timelineFrames]=LONG(s->frames);h[trackGeneration]=3;h[seekEpoch]=5;h[loadedTrack]=1;
    h[TOUCH]=GetTickCount();h[ENABLE]=1;h[SPEECH]=1000;h[MUSIC]=0;h[FX]=0;
    for(int k:{2,3,4,5,6,20800,20801}){
        for(int i=0;i<N;++i){
            auto* p=frame(s->shared,k*N+i)->lr;
            p[0]=.5f; p[1]=-.35f;
            p[2]=.25f; p[3]=-.125f;
            p[4]=.1875f; p[5]=-.125f;
            p[6]=.0625f; p[7]=-.1f;
        }
        h[SLOT+k%SLOTS]=k+1;
    }
    assert(s->ready(2.25,3.25));
    s->expectedTrack=2;assert(!s->ready(2.25,3.25));s->expectedTrack=1;
    assert(!s->ready(5.1,4));
    assert(!s->ready(.1,1));
    sessions[1]=s;
    StreamCallbacks cb{};
    void *key=reinterpret_cast<void*>(1);
    char wrong[]="cinemamixer://other/0.wav";
    assert(openStream(key,wrong,&cb)==kNoStream);
    auto url=s->url();
    assert(openStream(key,url.data(),&cb)==0);
    void* c=cb.cookie;
    char bytes[8192];
    assert(cb.size(c)==kHeader+kBytes*s->frames);
    assert(cb.read(c,bytes,44)==44);
    assert(!memcmp(bytes,"RIFF",4) && !memcmp(bytes+8,"WAVEfmt ",8));
    assert(!memcmp(bytes+36,"data",4));
    assert(cb.read(c,bytes,32)==32);
    for(int j=0;j<32;j++)assert(bytes[j]==0);
    auto go=[&](int sec,int extra=0){
        int64_t offset=kHeader+int64_t(sec)*N*kBytes+extra;
        assert(cb.seek(c,offset)==offset);
    };
    auto verify=[&](int16_t l,int16_t r){
        assert(cb.read(c,bytes,4)==4);
        int16_t pair[2];memcpy(pair,bytes,4);
        assert(pair[0]==l && pair[1]==r);
    };
    go(2);verify(8192,-4096); // dialogue only
    go(20800);verify(8192,-4096); // >2 GiB
    go(3,-4);assert(cb.read(c,bytes,8)==8);
    assert(!memcmp(bytes,bytes+4,4));
    go(3,1);assert(cb.read(c,bytes,3)==3);
    assert(bytes[0]==32 && bytes[1]==0 && (unsigned char)bytes[2]==240);
    h[SPEECH]=0;h[MUSIC]=1000;go(3);verify(6144,-4096);
    h[MUSIC]=0;h[FX]=1000;go(3);verify(2048,-3277);
    h[ENABLE]=0;go(3);verify(0,0);
    h[ENABLE]=1;h[FX]=0;go(3);verify(0,0);
    h[TOUCH]=GetTickCount()-5000;go(3);verify(0,0);
    h[TOUCH]=GetTickCount();assert(!s->ready(1,1));
    go(3+SLOTS);verify(0,0);
    assert(cb.seek(c,cb.size(c))==cb.size(c));assert(cb.read(c,bytes,8)==0);
    assert(cb.seek(c,-1)<0 && cb.seek(c,cb.size(c)+1)<0);
    cb.cancel(c);assert(cb.read(c,bytes,8)<0);cb.close(c);
    ++s->view;
    assert(openStream(key,url.data(),&cb)==kNoStream);
    url=s->url();
    assert(openStream(key,url.data(),&cb)==0);
    // The worker normalizes the track PTS to the file start. Simulate a
    // 12.50s container start and delayed 15.875s audio packet at 3.375s.
    const int pulse=int(wavPosition(15.875-12.50));
    assert(pulse==162000);
    assert(wavPosition(1./48000)==1);
    for(int j=0;j<7;++j){
        memset(s->shared->data[j],0,sizeof(s->shared->data[j]));
        h[SLOT+j]=j+1;
    }
    auto raw=frame(s->shared,pulse)->lr;
    raw[0]=.5f;raw[1]=-.25f;raw[2]=.125f;raw[3]=.25f;
    c=cb.cookie;
    h[ENABLE]=1;
    for(int ms:{-1000,-990,-50,-10,0,10,50,970,1000}){
        h[TOUCH]=GetTickCount();
        assert(!requestDelay(h,2,ms));
        assert(requestDelay(h,3,ms));
        assert((h[requestedMs]>>16)==3 && int16_t(h[requestedMs]&65535)==ms);
        h[appliedMs]=ms;
        int shifted=pulse+ms*48;
        s->cursor=shifted;
        h[SPEECH]=h[MUSIC]=h[FX]=1000; // original base travels too
        go(0,(shifted-1)*4);verify(0,0);verify(16384,-8192);verify(0,0);
        h[MUSIC]=h[FX]=0;
        go(0,(shifted-1)*4);verify(0,0);verify(4096,8192);verify(0,0);
    }
    h[appliedMs]=1000;
    assert(s->ready(.1,1.2));go(0);verify(0,0); // intentional leading silence
    h[appliedMs]=-1000;
    h[timelineFrames]=6*N;
    go(5);verify(0,0); // trailing silence
    assert(!s->ready(6.,.1));
    h[appliedMs]=0;
    assert(s->ready(3.25,1.1));
    h[SLOT+4]=99;
    assert(!s->ready(3.25,1.1)); // old data in wraparound slot
    h[SLOT+4]=5;
    for(int i=N;i<N*2;++i)frame(s->shared,i)->lr[2]=.5f;
    go(1);verify(16384,0);
    h[appliedMs]=-1000;
    assert(cb.read(c,bytes,960*4)==960*4);
    int previous=16384;
    for(int i=0;i<960;++i){
        int16_t value;memcpy(&value,bytes+i*4,2);
        assert(value<=previous && previous-value<=18);
        previous=value;
    }
    assert(previous==0);
    ++h[seekEpoch];assert(cb.read(c,bytes,8)<0);cb.close(c);
    assert(openStream(key,url.data(),&cb)==0);
    ++h[trackGeneration];assert(cb.read(cb.cookie,bytes,8)<0);cb.close(cb.cookie);
    assert(openStream(key,url.data(),&cb)==0);
    s->finish();assert(cb.read(cb.cookie,bytes,8)<0);cb.close(cb.cookie);
    sessions.clear();
    puts("PASS mpv DLL, WAV reads, 64-bit seek, levels, PTS impulses, delay, crossfade, wrap and epochs.");
}
