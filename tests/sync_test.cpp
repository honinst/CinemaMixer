// Drive the shared VLC / DirectShow signal processor with sample-indexed noise.
#include <windows.h>
#include <cstdio>
#include <cstdint>
#include <memory>
#include <array>
#include <cmath>
#include "../players/directshow/mix.h"

#define REQUIRE(x) do { if (!(x)) {fprintf(stderr, "FAIL sync:%d %s\n", __LINE__,#x); std::exit(1);} } while(0)
static constexpr int chunk=1536;
static std::unique_ptr<Shared> ring;
static State dsp{};
static std::array<float,chunk*2> pcm;
static uint32_t seed=711;
static float noise(){
    seed ^= seed<<13; seed ^= seed>>17; seed ^= seed<<5;
    return (float(int(seed%20001)-10000))*.000019f;
}
static void populate(int k,bool side=false){
    for(int j=0;j<N;j++){
        auto a=frame(ring.get(),k*N+j)->lr;
        a[0]=noise();a[1]=side?-a[0]:noise();
        for(int c=0;c<2;c++){a[c+2]=a[c]*.50f; a[c+4]=a[c]*.30f;a[c+6]=a[c]*.20f;}
    }
    ring->h[SLOT+k%SLOTS]=k+1;
}
static void play(int p,int offset,bool locked=true){
    auto h=ring->h;
    h[CM_OFFSET]=offset;h[HINT]=p+1998;h[TOUCH]=(LONG)GetTickCount();
    for(int i=0;i<chunk;++i){
        float* v=frame(ring.get(),p+i)->lr;
        pcm[i*2]=v[0];pcm[i*2+1]=v[1];
    }
    Block b={};b.n=chunk;b.pcm=pcm.data();b.size=sizeof(pcm);
    Process(&dsp,&b);
    if(locked){
        REQUIRE(h[CM_LOCK]==1);
        REQUIRE(h[POS]==p+chunk);
        REQUIRE(h[CM_RENDERED]==offset);
    }
}
static void check(int p,int ms,float ratio,int first=0){
    for(int j=first;j<chunk;j++)for(int c=0;c<2;c++){
        int k=p+j-48*ms;
        float wanted=k<0 || k>=ring->h[CM_LENGTH]?0.f:ratio*frame(ring.get(),k)->lr[c];
        REQUIRE(std::fabs(pcm[j*2+c]-wanted)<.00002f);
    }
}
int main(){
    ring=std::make_unique<Shared>();
    auto h=ring->h;
    dsp.s=ring.get();dsp.next=-1;dsp.level=1;dsp.gain[0]=1;
    h[CM_LENGTH]=12*N; h[ENABLE]=1;
    h[SPEECH]=1000;h[MUSIC]=400;h[FX]=250;
    for(int k=0;k<12;++k)populate(k,k==7);
    int p=3*N-313;  // crossing two decoded seconds, deliberately off the millisecond grid
    play(p,0);check(p,0,.67f,1250);
    for(int ms:{10,60,200,-50,1000,-1000,0}){
        p+=chunk;
        play(p,ms);check(p,ms,.67f,CM_FADE+1);
    }
    p+=chunk+9;
    play(p,0);check(p,0,.67f);
    REQUIRE(h[CM_DRIFT]==9);
    h[CM_EPOCH]++;
    p=7*N+723;play(p,0);check(p,0,.67f,1250);
    h[CM_EPOCH]++;
    p=2*N+121;play(p,500);check(p,500,.67f,1250);
    h[ENABLE]=0;
    p+=chunk;play(p,500,false);check(p,0,1.f);
    REQUIRE(h[CM_LOCK]==3);
    h[ENABLE]=1;h[CM_EPOCH]++;
    // One missing shifted second must bypass rather than leak an expired slot.
    h[SLOT+1]=0;
    play(p,1000,false);check(p,0,1.f);
    REQUIRE(h[CM_LOCK]==2);
    h[SLOT+1]=2;
    p+=chunk;play(p,1000);check(p,1000,.67f,1250);
    h[CM_EPOCH]++;
    p=0;play(p,1000);check(p,1000,.67f,1250);
    h[CM_EPOCH]++;
    p=12*N-chunk;play(p,-1000);check(p,-1000,.67f,1250);
    // The tail of a delayed word must extend into a silent reference block.
    h[CM_EPOCH]++;p=4*N+100;play(p,100);p+=chunk;
    for(int i=0;i<chunk;i++)*frame(ring.get(),p+i)=Frame{};
    play(p,100);check(p,100,.67f);
    // Slot 47 -> slot 0, after wrapping more than once.
    for(int k=94;k<=97;k++)populate(k);
    h[CM_LENGTH]=98*N;h[CM_EPOCH]++;
    p=96*N-337;play(p,-150);check(p,-150,.67f,1250);
    REQUIRE(h[ERR]==0 && h[OVERRUN]==0);
    printf("PASS PCM offset positions, both limits, drift, stale slots, silence, epoch, phase, wrap and original\n");
}
