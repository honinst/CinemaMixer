// Silent DirectShow integration test for the transport, with a stub DSP.
// Compile only this file with dshow.cpp, strmiids.lib, uuid.lib, ole32.lib.
#include "api.h"
#include <cstdio>
#include <cstdlib>
#include <atomic>
#include <vector>
#include <wrl/client.h>
using Microsoft::WRL::ComPtr;
#define CHECK(call) do { HRESULT rc=(call); if (FAILED(rc)) {fprintf(stderr,"FAIL: %d %s hr=%08lx\n",__LINE__,#call,rc);exit(1);} }while(0)
const CLSID wavParser={0xD51BD5A1,0x7548,0x11cf,{0xa5,0x20,0x00,0x80,0xc7,0x7e,0xf5,0x8a}};
const CLSID nullRenderer={0xc1f400a4,0x3f08,0x11d3,{0x9f,0x0b,0x00,0x60,0x08,0x03,0x9e,0x37}};
struct Kino {};
std::atomic<int> alive{},received{},segments{},frames{};
HRESULT CreateKinoPage(REFIID,void**) {return E_NOINTERFACE;}
Kino* KinoCreate(){++alive;return new Kino;}
void KinoDestroy(Kino *p){--alive;delete p;}
void KinoGraph(Kino*,IFilterGraph*){}
void KinoState(Kino*,FILTER_STATE){}
void KinoSegment(Kino*,REFERENCE_TIME start,double rate){
    printf("segment %lld rate %.2f\n",start,rate);++segments;
}
void KinoFlush(Kino*){}
void KinoAudio(Kino*,IMediaSample *s,const WAVEFORMATEX *w,DWORD) {
    BYTE *p;
    CHECK(s->GetPointer(&p));
    if(s->GetActualDataLength()>0) p[0]=0;
    if(++received==1)printf("sample tag %d, %d ch, %d bit, %lu Hz\n",w->wFormatTag,w->nChannels,w->wBitsPerSample,w->nSamplesPerSec);
    frames+=s->GetActualDataLength()/w->nBlockAlign;
}
ComPtr<IPin> pin(IBaseFilter *f,PIN_DIRECTION d){
    ComPtr<IEnumPins> e; CHECK(f->EnumPins(&e));
    ComPtr<IPin> p;
    while(e->Next(1,p.ReleaseAndGetAddressOf(),nullptr)==S_OK){
        PIN_DIRECTION x; CHECK(p->QueryDirection(&x));
        if(x==d)return p;
    }
    fprintf(stderr,"pin missing\n");exit(1);
}
void run(const wchar_t* path) {
    ComPtr<IGraphBuilder> graph;
    CHECK(CoCreateInstance(CLSID_FilterGraph,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&graph)));
    ComPtr<IBaseFilter> source,decoder,fx,sink;
    CHECK(graph->AddSourceFilter(path,L"Source",&source));
    CHECK(CoCreateInstance(wavParser,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&decoder)));
    CHECK(CoCreateInstance(nullRenderer,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&sink)));
    ComPtr<IClassFactory> factory;
    CHECK(DllGetClassObject(CLSID_KinoMRX,IID_PPV_ARGS(&factory)));
    CHECK(factory->CreateInstance(nullptr,IID_PPV_ARGS(&fx)));
    ComPtr<ISpecifyPropertyPages> pages;
    CHECK(fx.As(&pages));
    CAUUID uuids{};
    CHECK(pages->GetPages(&uuids));
    if(uuids.cElems!=1 || uuids.pElems[0]!=CLSID_KinoPage)exit(2);
    CoTaskMemFree(uuids.pElems);
    CHECK(graph->AddFilter(decoder.Get(),L"Wave"));
    CHECK(graph->AddFilter(fx.Get(),L"MRX"));
    CHECK(graph->AddFilter(sink.Get(),L"Null"));
    CHECK(graph->ConnectDirect(pin(source.Get(),PINDIR_OUTPUT).Get(),pin(decoder.Get(),PINDIR_INPUT).Get(),nullptr));
    CHECK(graph->ConnectDirect(pin(decoder.Get(),PINDIR_OUTPUT).Get(),pin(fx.Get(),PINDIR_INPUT).Get(),nullptr));
    CHECK(graph->ConnectDirect(pin(fx.Get(),PINDIR_OUTPUT).Get(),pin(sink.Get(),PINDIR_INPUT).Get(),nullptr));
    ComPtr<IMediaFilter> clock;CHECK(graph.As(&clock));CHECK(clock->SetSyncSource(nullptr));
    ComPtr<IMediaControl> ctl; CHECK(graph.As(&ctl));
    ComPtr<IMediaEvent> evt;CHECK(graph.As(&evt));
    ComPtr<IMediaSeeking> seek; CHECK(graph.As(&seek));
    LONGLONG total=0;CHECK(seek->GetDuration(&total));
    LONGLONG begin=total/2;
    CHECK(seek->SetPositions(&begin,AM_SEEKING_AbsolutePositioning,nullptr,AM_SEEKING_NoPositioning));
    CHECK(ctl->Run());
    long ev=0;
    CHECK(evt->WaitForCompletion(3500,&ev));
    CHECK(ctl->Stop());
    printf("event=%ld total=%lld blocks=%d frames=%d\n",ev,total,received.load(),frames.load());
    if(ev!=EC_COMPLETE || !received || !segments || frames!=48000)exit(3);
}
int wmain(int argc,wchar_t**argv){
    if(argc!=2)return 1;
    CHECK(CoInitializeEx(nullptr,COINIT_MULTITHREADED));
    run(argv[1]);
    CoUninitialize();
    printf("filters still alive=%d\n",alive.load());
    return alive.load()!=0;
}
