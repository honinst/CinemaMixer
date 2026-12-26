#include "api.h"
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <cmath>
#include <cwchar>
#include <new>
#include <ks.h>
#include <ksmedia.h>
#include "mix.h"

static HINSTANCE instance;
BOOL WINAPI DllMain(HINSTANCE m,DWORD why,LPVOID) {
    if(why==DLL_PROCESS_ATTACH) instance=m;
    return TRUE;
}
HINSTANCE KinoInstance(){return instance;}
static SRWLOCK gate=SRWLOCK_INIT;
static LONG presets[4]={1,100,40,25};
static Kino* live=nullptr;
static ULONGLONG liveSession=0;
struct Kino {
    IFilterGraph *graph=nullptr; // weak, as required by JoinFilterGraph
    HANDLE mapping=nullptr,stop=nullptr,process=nullptr;
    Shared *s=nullptr;
    State dsp{};
    std::atomic<long long> segment{0};
    std::atomic<int> rate{1000},reset{1};
    std::atomic<int> state{0};
    std::atomic<LONG> lastSegmentBlock{0};
    float lr[16384*2];
};
static void setPreset(Kino *k) {
    if(!k||!k->s)return;
    for(int i=1;i<4;i++)k->s->h[32+i]=presets[i];
    k->s->h[32]=presets[0];
}
void KinoMix(bool original,int speech,int music,int fx) {
    AcquireSRWLockExclusive(&gate);
    presets[0]=!original;presets[1]=std::clamp(speech,0,200);
    presets[2]=std::clamp(music,0,200);presets[3]=std::clamp(fx,0,200);
    setPreset(live);
    ReleaseSRWLockExclusive(&gate);
}
bool KinoSetTiming(const KinoTiming& visible,int value,bool relative) {
    AcquireSRWLockShared(&gate);
    bool sent=live && live->s && KinoSendTiming(live->s->h,liveSession,visible,value,relative);
    ReleaseSRWLockShared(&gate);
    return sent;
}
void KinoGet(bool *orig,int *v,int *m,int *e,wchar_t *msg,int cap,KinoTiming& timing){
    timing={};
    AcquireSRWLockShared(&gate);
    *orig=presets[0]==0;*v=presets[1];*m=presets[2];*e=presets[3];
    const wchar_t *note=KinoText(L"Open a local movie",L"Откройте локальный фильм");
    if(live && live->s){
        auto h=live->s->h;
        *orig=KinoRead(h+32)==0;
        *v=KinoRead(h+33);*m=KinoRead(h+34);*e=KinoRead(h+35);
        timing=KinoReadTiming(h,liveSession);
        const auto line=reinterpret_cast<const wchar_t*>(reinterpret_cast<const unsigned char*>(live->s)+512);
        if(!live->process || WaitForSingleObject(live->process,0)!=WAIT_TIMEOUT)note=KinoText(L"Worker unavailable · original audio",L"Обработка недоступна · исходная дорожка");
        else if(*orig)note=KinoText(L"Original",L"Оригинал");
        else if(h[29] && h[29]!=48000)note=KinoText(L"48 kHz required · original audio",L"Нужен звук 48 кГц · исходная дорожка");
        else if(!h[24])note=KinoText(L"Waiting for a local file path",L"Ожидаю путь к фильму");
        else if(h[25]<0)note=KinoText(L"Unknown track · original audio",L"Не определена дорожка · оригинал");
        else if(h[7] && h[20] && DWORD(GetTickCount()-DWORD(h[20]))>5000)note=KinoText(L"No response · original audio",L"Нет ответа · исходная дорожка");
        else note=line[0]?line:KinoText(L"Starting…",L"Запуск обработки…");
    }
    if(msg && cap>0)wcsncpy_s(msg,cap,note,std::min<int>(122,cap-1));
    ReleaseSRWLockShared(&gate);
}
Kino* KinoCreate(){return new(std::nothrow) Kino;}
void KinoDestroy(Kino *k){
    AcquireSRWLockExclusive(&gate);
    if(live==k)live=nullptr;
    ReleaseSRWLockExclusive(&gate);
    if(k->stop){SetEvent(k->stop);CloseHandle(k->stop);}
    if(k->process)CloseHandle(k->process);
    if(k->s)UnmapViewOfFile(k->s);
    if(k->mapping)CloseHandle(k->mapping);
    delete k;
}
static void begin(Kino *k) {
    if(k->mapping)return;
    wchar_t root[1024],cmd[2048],token[33],mapname[96],eventname[96];
    DWORD len=GetModuleFileNameW(instance,root,1024);
    if(!len||len>920||!wcsrchr(root,L'\\'))return;
    *wcsrchr(root,L'\\')=0;
    GUID uid;
    if(FAILED(CoCreateGuid(&uid)))return;
    for(int i=0;i<16;i++)swprintf_s(token+i*2,33-2*i,L"%02x",((unsigned char*)&uid)[i]);
    swprintf_s(mapname,L"Local\\KinoMRX_%s",token);
    swprintf_s(eventname,L"Local\\KinoStop_%s",token);
    k->mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Shared),mapname);
    if(!k->mapping || GetLastError()==ERROR_ALREADY_EXISTS)return;
    k->s=(Shared*)MapViewOfFile(k->mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Shared));
    if(!k->s)return;
    auto h=k->s->h;
    h[SIGNATURE]=MAGIC;h[POS]=-1;h[OPENED]=1;h[25]=-1;h[28]=k->rate;
    k->dsp.s=k->s;k->dsp.next=-1;k->dsp.level=1.f;k->dsp.gain[0]=1.f;
    k->stop=CreateEventW(nullptr,TRUE,FALSE,eventname);
    if(!k->stop)return;
    wchar_t py[1024];
    swprintf_s(py,L"%ls\\pythonw.exe",root);
    swprintf_s(cmd,L"\"%s\" -I -B \"%s\\worker.py\" %lu %s",py,root,GetCurrentProcessId(),token);
    STARTUPINFOW si={sizeof(si)};
    PROCESS_INFORMATION pi={};
    if(CreateProcessW(py,cmd,nullptr,nullptr,FALSE,CREATE_NO_WINDOW|BELOW_NORMAL_PRIORITY_CLASS,nullptr,root,&si,&pi)){
        CloseHandle(pi.hThread);k->process=pi.hProcess;
    }
    AcquireSRWLockExclusive(&gate);
    live=k;
    ++liveSession;
    setPreset(k);
    ReleaseSRWLockExclusive(&gate);
}
static void discard(AM_MEDIA_TYPE &t){
    if(t.pbFormat)CoTaskMemFree(t.pbFormat);
    if(t.pUnk)t.pUnk->Release();
}
static int audioIndex(IBaseFilter *filter) {
    IAMStreamSelect *sel=nullptr;
    if(FAILED(filter->QueryInterface(IID_PPV_ARGS(&sel))))return -1;
    DWORD total=0;
    int idx=-1,count=0;
    if(SUCCEEDED(sel->Count(&total)) && total<4096){
        for(DWORD i=0;i<total;i++){
            DWORD flags=0,group=0;
            AM_MEDIA_TYPE* mt=nullptr;
            HRESULT hr=sel->Info((long)i,&mt,&flags,nullptr,&group,nullptr,nullptr,nullptr);
            bool audio=mt ? mt->majortype==MEDIATYPE_Audio : group==1;
            if(mt){discard(*mt);CoTaskMemFree(mt);}
            if(hr!=S_OK||!audio)continue;
            if(flags&(AMSTREAMSELECTINFO_ENABLED|AMSTREAMSELECTINFO_EXCLUSIVE)){idx=count;break;}
            count++;
        }
    }
    sel->Release();return idx;
}
// Demuxers can expose one pin per track (MPC-BE Matroska) or one
// switchable audio pin (LAV). Ignore unrelated subtitle/video sources.
static int connectedAudioPins(IBaseFilter *filter, bool& stream) {
    IEnumPins *it=nullptr;
    if(FAILED(filter->EnumPins(&it)))return 0;
    int count=0;
    IPin *pin=nullptr;
    while(it->Next(1,&pin,nullptr)==S_OK){
        PIN_DIRECTION d;
        AM_MEDIA_TYPE t{};
        if(pin->QueryDirection(&d)==S_OK && d==PINDIR_OUTPUT &&
           pin->ConnectionMediaType(&t)==S_OK){
            if(t.majortype==MEDIATYPE_Audio)++count;
            if(t.majortype==MEDIATYPE_Stream)stream=true;
        }
        discard(t);
        pin->Release();
    }
    it->Release();
    return count;
}
static bool localFile(const wchar_t* name){
    if(!name || !*name)return false;
    if(!((name[0]>=L'a' && name[0]<=L'z') || (name[0]>=L'A' && name[0]<=L'Z')))return false;
    return name[1]==L':' && (name[2]==L'\\' || name[2]==L'/') &&
           !wcschr(name+2,L':') && wcslen(name)<1536;
}
/* The graph control thread owns this call. The render callback only touches PCM and memory. */
static void describe(Kino *k){
    if(!k->graph||!k->s)return;
    IEnumFilters *it=nullptr;
    if(FAILED(k->graph->EnumFilters(&it)))return;
    wchar_t path[1536]={};
    int index=-1,alt=-1,pins=0,rank=0;
    bool ambiguous=false;
    IBaseFilter* f=nullptr;
    while(it->Next(1,&f,nullptr)==S_OK){
        IFileSourceFilter *source=nullptr;
        if(SUCCEEDED(f->QueryInterface(IID_PPV_ARGS(&source)))){
            LPOLESTR name=nullptr;
            AM_MEDIA_TYPE t={};
            if(SUCCEEDED(source->GetCurFile(&name,&t)) && name){
                const wchar_t* local=wcsncmp(name,L"\\\\?\\",4)==0 ? name+4 : name;
                if(localFile(local)){
                    bool stream=false;
                    int n=connectedAudioPins(f,stream);
                    int track=audioIndex(f);
                    int weight=n>0 || track>=0 ? 3 : stream ? 2 : 1;
                    if(weight>rank){
                        rank=weight;
                        wcscpy_s(path,local);
                        pins=n;
                        index=track;
                        ambiguous=false;
                    }else if(weight==rank && _wcsicmp(local,path)){
                        // External audio and a movie can be active in the
                        // same graph. Avoid separating an unrelated track.
                        ambiguous=true;
                    }
                }
            }
            if(name)CoTaskMemFree(name);
            discard(t);source->Release();
        }else if(alt<0)alt=audioIndex(f);
        f->Release();
    }
    it->Release();
    if(index<0)index=alt>=0 ? alt : pins>1 ? -1 : 0;
    if(ambiguous || !path[0])index=-1;
    auto h=k->s->h;
    if(!path[0]){
        h[36]++;
        if(!h[24])return;
    }
    const auto oldPath=reinterpret_cast<const wchar_t*>(reinterpret_cast<const unsigned char*>(k->s)+1024);
    if(h[25]!=index || wcscmp(oldPath,path))k->lastSegmentBlock=h[7];
    InterlockedIncrement(h+24);
    wcscpy_s((wchar_t*)((unsigned char*)k->s+1024),1536,path);
    h[25]=index;h[37]++;h[38]=alt;
    InterlockedIncrement(h+24);
}
void KinoGraph(Kino *k,IFilterGraph* graph){k->graph=graph;}
void KinoState(Kino *k,FILTER_STATE st) {
    k->state=(int)st;
    if(st!=State_Stopped && k->graph){
        if(!k->s)begin(k);
        if(k->s)describe(k);
    }
    if(k->s)k->s->h[26]=st;
    if(st==State_Stopped){
        k->reset=1;
        if(k->s)k->lastSegmentBlock=k->s->h[7];
    }
}
void KinoSegment(Kino *k,REFERENCE_TIME start,double rate){
    k->segment=start;
    k->rate=(int)std::clamp(rate*1000.,0.,50000.);
    k->reset=1;
    if(k->s){
        auto h=k->s->h;
        h[28]=k->rate;
        h[27]=(LONG)std::clamp<long long>(start/10000,0,43000000);
        InterlockedIncrement(h+39);
        // Opening a graph or rebuilding it can deliver several NewSegments
        // before the first audio sample. Only signal a seek after playback.
        LONG blocks=KinoRead(h+7);
        if(k->lastSegmentBlock.exchange(blocks)!=blocks && blocks && h[26] && KinoRead(h+43)>0)
            InterlockedIncrement(h+50);
    }
}
void KinoFlush(Kino *k){k->reset=1;}
static float readPCM(const unsigned char* p,int stride,bool fp){
    if(fp){float a;memcpy(&a,p,4);return std::isfinite(a)?a:0.f;}
    if(stride==2){int16_t a;memcpy(&a,p,2);return a/32768.f;}
    int32_t a=0;memcpy(reinterpret_cast<unsigned char*>(&a)+4-stride,p,stride);return a/2147483648.f;
}
static void writePCM(unsigned char *p,float x,int stride,bool fp){
    if(fp){memcpy(p,&x,4);return;}
    double scale=stride==2?32768.:stride==3?8388608.:2147483648.;
    int32_t z=(int32_t)std::clamp(std::nearbyint(x*scale),-scale,scale-1);
    memcpy(p,&z,stride);
}
void KinoAudio(Kino *k,IMediaSample *sample,const WAVEFORMATEX *fmt,DWORD bytes) {
    if(!k->s || !fmt || bytes<16 || !sample)return;
    int ch=fmt->nChannels,bits=fmt->wBitsPerSample,stride=bits/8;
    auto h=k->s->h;
    h[29]=fmt->nSamplesPerSec;h[30]=ch;h[31]=bits;h[TRACK_CH]=ch;
    REFERENCE_TIME a=0,z=0;
    if(SUCCEEDED(sample->GetTime(&a,&z))){
        long long pos=std::clamp<long long>(a/10000+k->segment/10000,0,43000000);
        h[27]=(LONG)pos;
    }
    if(k->rate!=1000||fmt->nSamplesPerSec!=48000||!(ch==1||ch==2||ch==6||ch==8)||
       !(bits==16||bits==24||bits==32)||fmt->nBlockAlign!=stride*ch)return;
    DWORD tag=fmt->wFormatTag;
    if(tag==WAVE_FORMAT_EXTENSIBLE && bytes>=sizeof(WAVEFORMATEXTENSIBLE))
        tag=reinterpret_cast<const WAVEFORMATEXTENSIBLE*>(fmt)->SubFormat.Data1;
    bool fp=tag==0x0003u /* WAVE_FORMAT_IEEE_FLOAT */;
    if((fp&&stride!=4)||(!fp&&tag!=WAVE_FORMAT_PCM))return;
    BYTE* data=nullptr;
    long amount=sample->GetActualDataLength();
    if(amount<=0 || amount>sample->GetSize() || FAILED(sample->GetPointer(&data)) || !data)return;
    if(k->reset.exchange(0)||sample->IsDiscontinuity()==S_OK)k->dsp.next=-1;
    int n=amount/fmt->nBlockAlign;
    while(n>0){
        int count=std::min(n,8192);
        for(int j=0;j<count;j++){
            auto p=data+j*fmt->nBlockAlign;
            float l=readPCM(p,stride,fp),r=ch==1?l:readPCM(p+stride,stride,fp);
            if(ch>=6){
                float c=readPCM(p+2*stride,stride,fp);
                l=.55f*l+.38890873f*(c+readPCM(p+4*stride,stride,fp));
                r=.55f*r+.38890873f*(c+readPCM(p+5*stride,stride,fp));
                if(ch==8){l+=.275f*readPCM(p+6*stride,stride,fp);r+=.275f*readPCM(p+7*stride,stride,fp);}
            }
            k->lr[2*j]=l;k->lr[2*j+1]=r;
        }
        Block b={};b.pcm=k->lr;b.n=count;b.size=count*8;
        bool enabled=h[ENABLE]!=0;
        Process(&k->dsp,&b);
        if(enabled&&h[ENABLE] && (h[ACTIVE]==2 || (!h[ACTIVE]&&k->dsp.gain[0]<.99999f&&DWORD(GetTickCount()-DWORD(h[TOUCH]))<=5000))){
            for(int j=0;j<count;j++){
                auto p=data+j*fmt->nBlockAlign;
                float l=k->lr[j*2],r=k->lr[j*2+1];
                writePCM(p,ch==1?(l+r)*.5f:l,stride,fp);
                if(ch>1)writePCM(p+stride,r,stride,fp);
                if(ch>2)memset(p+2*stride,0,(ch-2)*stride);
            }
            h[40]++;
        }
        data+=count*fmt->nBlockAlign;n-=count;
    }
}
