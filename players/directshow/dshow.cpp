// DirectShow PCM transform for KinoMRX. Use DllGetClassObject for registration-free loading.
// No DirectShow BaseClasses dependency. Link with strmiids.lib, uuid.lib, ole32.lib.
#include "api.h"
#include <mmreg.h>
#include <atomic>
#include <mutex>
#include <new>
#include <algorithm>
#include <cstring>
#include <cwchar>

namespace {
using Guard = std::lock_guard<std::recursive_mutex>;
template<class T> struct Ref {
    T *p = nullptr;
    Ref() = default;
    Ref(const Ref& x) { reset(x.p); }
    Ref& operator=(const Ref& x) { reset(x.p); return *this; }
    ~Ref() { if (p) p->Release(); }
    void reset(T *v=nullptr) {
        if (v) v->AddRef();
        auto old=p; p=v;
        if (old) old->Release();
    }
    T* operator->() const { return p; }
    HRESULT give(T **out) const {
        if (!out) return E_POINTER;
        if ((*out=p)) { p->AddRef(); return S_OK; }
        return VFW_E_NOT_CONNECTED;
    }
};

void freeType(AM_MEDIA_TYPE& t) {
    CoTaskMemFree(t.pbFormat);
    if(t.pUnk) t.pUnk->Release();
    t={};
}
HRESULT copyType(AM_MEDIA_TYPE& dst, const AM_MEDIA_TYPE& src) {
    AM_MEDIA_TYPE t=src;
    t.pbFormat=nullptr;
    if(t.cbFormat) {
        if(!src.pbFormat) return E_INVALIDARG;
        t.pbFormat=static_cast<BYTE*>(CoTaskMemAlloc(t.cbFormat));
        if(!t.pbFormat) return E_OUTOFMEMORY;
        memcpy(t.pbFormat,src.pbFormat,t.cbFormat);
    }
    if(t.pUnk)t.pUnk->AddRef();
    dst=t;
    return S_OK;
}
struct Media {
    AM_MEDIA_TYPE type{};
    Media()=default;
    Media(const Media&)=delete;
    ~Media(){freeType(type);}
    HRESULT set(const AM_MEDIA_TYPE& t) {
        AM_MEDIA_TYPE fresh{};
        HRESULT hr=copyType(fresh,t);
        if(SUCCEEDED(hr)){freeType(type);type=fresh;}
        return hr;
    }
};
struct SampleType {
    AM_MEDIA_TYPE* p=nullptr;
    ~SampleType(){if(p){freeType(*p);CoTaskMemFree(p);}}
};
bool isPCM(const AM_MEDIA_TYPE *t) {
    if(!t || t->majortype!=MEDIATYPE_Audio || t->formattype!=FORMAT_WaveFormatEx ||
        !t->pbFormat || t->cbFormat<sizeof(PCMWAVEFORMAT) || t->cbFormat>65536) return false;
    auto w=reinterpret_cast<const WAVEFORMATEX*>(t->pbFormat);
    if (!w->nSamplesPerSec || !w->nChannels || w->nChannels>32 ||
        w->nBlockAlign!=w->nChannels*(w->wBitsPerSample/8))return false;
    if(w->wFormatTag==WAVE_FORMAT_EXTENSIBLE) {
        if(t->cbFormat<sizeof(WAVEFORMATEXTENSIBLE) || w->cbSize<22 ||
           reinterpret_cast<const WAVEFORMATEXTENSIBLE*>(w)->SubFormat!=t->subtype)return false;
    } else if(w->wFormatTag!=t->subtype.Data1) return false;
    return (t->subtype==MEDIASUBTYPE_PCM && (w->wBitsPerSample==16 || w->wBitsPerSample==24 || w->wBitsPerSample==32))
        || (t->subtype==MEDIASUBTYPE_IEEE_FLOAT && w->wBitsPerSample==32);
}
bool compatible(const AM_MEDIA_TYPE& source,const AM_MEDIA_TYPE *q) {
    if(!q) return true;
    if((q->majortype!=GUID_NULL && q->majortype!=source.majortype) ||
       (q->subtype!=GUID_NULL && q->subtype!=source.subtype) ||
       (q->formattype!=GUID_NULL && q->formattype!=source.formattype))return false;
    return !q->cbFormat || (q->pbFormat && q->cbFormat==source.cbFormat &&
           memcmp(source.pbFormat,q->pbFormat,q->cbFormat)==0);
}

struct Filter;
struct Pin final: IPin, IMemInputPin {
    Filter& f;
    const PIN_DIRECTION direction;
    const wchar_t* name;
    Ref<IPin> peer;
    Ref<IUnknown> seeker;
    Pin(Filter& owner,PIN_DIRECTION dir):f(owner),direction(dir),name(dir==PINDIR_INPUT?L"Input":L"Output"){}
    bool input() const { return direction==PINDIR_INPUT; }
    STDMETHODIMP QueryInterface(REFIID id,void **out) override;
    STDMETHODIMP_(ULONG) AddRef() override;
    STDMETHODIMP_(ULONG) Release() override;
    STDMETHODIMP Connect(IPin*,const AM_MEDIA_TYPE*) override;
    STDMETHODIMP ReceiveConnection(IPin*,const AM_MEDIA_TYPE*) override;
    STDMETHODIMP Disconnect() override;
    STDMETHODIMP ConnectedTo(IPin**) override;
    STDMETHODIMP ConnectionMediaType(AM_MEDIA_TYPE*) override;
    STDMETHODIMP QueryPinInfo(PIN_INFO*) override;
    STDMETHODIMP QueryDirection(PIN_DIRECTION *dir) override {
        if(!dir)return E_POINTER;
        *dir=direction;return S_OK;
    }
    STDMETHODIMP QueryId(LPWSTR *out) override {
        if(!out)return E_POINTER;
        size_t n=(wcslen(name)+1)*sizeof(wchar_t);
        *out=static_cast<LPWSTR>(CoTaskMemAlloc(n));
        if(!*out)return E_OUTOFMEMORY;
        memcpy(*out,name,n);return S_OK;
    }
    STDMETHODIMP QueryAccept(const AM_MEDIA_TYPE*) override;
    STDMETHODIMP EnumMediaTypes(IEnumMediaTypes**) override;
    STDMETHODIMP QueryInternalConnections(IPin**,ULONG*) override { return E_NOTIMPL; }
    STDMETHODIMP EndOfStream() override;
    STDMETHODIMP BeginFlush() override;
    STDMETHODIMP EndFlush() override;
    STDMETHODIMP NewSegment(REFERENCE_TIME,REFERENCE_TIME,double) override;
    STDMETHODIMP GetAllocator(IMemAllocator**) override;
    STDMETHODIMP NotifyAllocator(IMemAllocator*,BOOL) override;
    STDMETHODIMP GetAllocatorRequirements(ALLOCATOR_PROPERTIES*) override;
    STDMETHODIMP Receive(IMediaSample*) override;
    STDMETHODIMP ReceiveMultiple(IMediaSample **samples,long count,long *done) override {
        if(!done || !samples)return E_POINTER;
        *done=0;
        if(count<0)return E_INVALIDARG;
        for(;*done<count;++*done) {
            HRESULT hr=Receive(samples[*done]);
            if(hr!=S_OK)return hr;
        }
        return S_OK;
    }
    STDMETHODIMP ReceiveCanBlock() override { return S_OK; }
};
struct Filter final: IBaseFilter, IKinoSpecifyPages2 {
    std::atomic<ULONG> refs{1};
    std::recursive_mutex lock;
    FILTER_STATE state=State_Stopped;
    IFilterGraph* graph=nullptr; // The graph owns the filter, this pointer is borrowed.
    wchar_t name[MAX_FILTER_NAME]=L"CinemaMixer";
    Ref<IReferenceClock> clock;
    Pin in{*this,PINDIR_INPUT},out{*this,PINDIR_OUTPUT};
    Media format;
    Ref<IMemInputPin> sink;
    Ref<IMemAllocator> alloc,copyAlloc;
    bool readonly=false, flushing=false;
    Kino *engine=KinoCreate();
    ~Filter() { if(engine) KinoDestroy(engine); }
    HRESULT negotiate();
    HRESULT changeState(FILTER_STATE);
    STDMETHODIMP QueryInterface(REFIID id,void **res) override {
        if(!res)return E_POINTER;
        *res=nullptr;
        if(id==IID_IUnknown || id==IID_IPersist || id==IID_IMediaFilter || id==IID_IBaseFilter)
            *res=static_cast<IBaseFilter*>(this);
        else if(id==__uuidof(IKinoSpecifyPages2)) *res=static_cast<IKinoSpecifyPages2*>(this);
        else if(id==IID_ISpecifyPropertyPages) *res=static_cast<ISpecifyPropertyPages*>(this);
        else return E_NOINTERFACE;
        AddRef();return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override {return ++refs;}
    STDMETHODIMP_(ULONG) Release() override {ULONG n=--refs;if(!n)delete this;return n;}
    STDMETHODIMP GetClassID(CLSID *id) override {
        if(!id)return E_POINTER;
        *id=CLSID_KinoMRX;return S_OK;
    }
    STDMETHODIMP Stop() override {return changeState(State_Stopped);}
    STDMETHODIMP Pause() override {return changeState(State_Paused);}
    STDMETHODIMP Run(REFERENCE_TIME) override {return changeState(State_Running);}
    STDMETHODIMP GetState(DWORD,FILTER_STATE *s) override {
        if(!s)return E_POINTER;
        Guard g(lock);*s=state;return S_OK;
    }
    STDMETHODIMP SetSyncSource(IReferenceClock *p) override {
        Guard g(lock);clock.reset(p);return S_OK;
    }
    STDMETHODIMP GetSyncSource(IReferenceClock **p) override {
        if(!p)return E_POINTER;
        Guard g(lock);clock.give(p);return S_OK;
    }
    STDMETHODIMP EnumPins(IEnumPins**) override;
    STDMETHODIMP FindPin(LPCWSTR id,IPin **p) override {
        if(!id || !p)return E_POINTER;
        *p=wcscmp(id,in.name)==0?&in:wcscmp(id,out.name)==0?&out:nullptr;
        if(!*p)return VFW_E_NOT_FOUND;
        AddRef();return S_OK;
    }
    STDMETHODIMP QueryFilterInfo(FILTER_INFO *info) override {
        if(!info)return E_POINTER;
        Guard g(lock);wcscpy_s(info->achName,name);
        if((info->pGraph=graph))graph->AddRef();
        return S_OK;
    }
    STDMETHODIMP JoinFilterGraph(IFilterGraph *p,LPCWSTR n) override {
        {
            Guard g(lock); graph=p;
            wcsncpy_s(name,n?n:L"CinemaMixer",_TRUNCATE);
        }
        if(engine)KinoGraph(engine,p);
        return S_OK;
    }
    STDMETHODIMP QueryVendorInfo(LPWSTR *p) override {if(p)*p=nullptr;return E_NOTIMPL;}
    STDMETHODIMP CreatePage(const GUID& id, IPropertyPage** dest) override {
        if(!dest)return E_POINTER;
        *dest=nullptr;
        if(id!=CLSID_KinoPage)return CLASS_E_CLASSNOTAVAILABLE;
        return CreateKinoPage(IID_IPropertyPage,reinterpret_cast<void**>(dest));
    }
    STDMETHODIMP GetPages(CAUUID *pages) override {
        if(!pages)return E_POINTER;
        pages->cElems=0;
        pages->pElems=static_cast<GUID*>(CoTaskMemAlloc(sizeof(GUID)));
        if(!pages->pElems)return E_OUTOFMEMORY;
        *pages->pElems=CLSID_KinoPage;pages->cElems=1;return S_OK;
    }
};
template<class Interface, class Item> struct Enumerator final: Interface {
    std::atomic<ULONG> refs{1};
    Filter& owner;
    ULONG position=0,count=0;
    Media media;
    Enumerator(Filter& f,ULONG n):owner(f),count(n){f.AddRef();}
    ~Enumerator(){owner.Release();}
    STDMETHODIMP QueryInterface(REFIID id,void **out) override {
        if(!out)return E_POINTER;
        *out=nullptr;
        if(id!=IID_IUnknown && id!=__uuidof(Interface))return E_NOINTERFACE;
        *out=static_cast<Interface*>(this);AddRef();return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override {return ++refs;}
    STDMETHODIMP_(ULONG) Release() override {ULONG n=--refs;if(!n)delete this;return n;}
    HRESULT get(IPin **p) {
        *p=position==0?&owner.in:&owner.out;(*p)->AddRef();return S_OK;
    }
    HRESULT get(AM_MEDIA_TYPE **p) {
        *p=static_cast<AM_MEDIA_TYPE*>(CoTaskMemAlloc(sizeof(AM_MEDIA_TYPE)));
        if(!*p)return E_OUTOFMEMORY;
        HRESULT hr=copyType(**p,media.type);
        if(FAILED(hr)){CoTaskMemFree(*p);*p=nullptr;}
        return hr;
    }
    STDMETHODIMP Next(ULONG n, Item **items, ULONG *fetched) override {
        if(fetched)*fetched=0;
        if(!items || (!fetched && n!=1))return E_POINTER;
        ULONG j=0;
        while(j<n && position<count){
            HRESULT hr=get(&items[j]);
            if(FAILED(hr))return hr;
            ++position;++j;
        }
        if(fetched)*fetched=j;
        return j==n?S_OK:S_FALSE;
    }
    STDMETHODIMP Skip(ULONG n) override {
        ULONG skip=std::min(n,count-position);
        position+=skip;return skip==n?S_OK:S_FALSE;
    }
    STDMETHODIMP Reset() override {position=0;return S_OK;}
    STDMETHODIMP Clone(Interface** out) override {
        if(!out)return E_POINTER;
        *out=nullptr;
        auto e=new(std::nothrow) Enumerator(owner,count);
        if(!e)return E_OUTOFMEMORY;
        e->position=position;
        HRESULT hr=e->media.set(media.type);
        if(FAILED(hr)){e->Release();return hr;}
        *out=e;return S_OK;
    }
};
STDMETHODIMP Filter::EnumPins(IEnumPins **outPins) {
    if(!outPins)return E_POINTER;
    *outPins=new(std::nothrow) Enumerator<IEnumPins,IPin>(*this,2);
    return *outPins?S_OK:E_OUTOFMEMORY;
}
STDMETHODIMP Pin::EnumMediaTypes(IEnumMediaTypes **types) {
    if(!types)return E_POINTER;
    *types=nullptr;
    Guard g(f.lock);
    auto e=new(std::nothrow) Enumerator<IEnumMediaTypes,AM_MEDIA_TYPE>(f,f.format.type.pbFormat?1:0);
    if(!e)return E_OUTOFMEMORY;
    HRESULT hr=e->media.set(f.format.type);
    if(FAILED(hr)){e->Release();return hr;}
    *types=e;return S_OK;
}
STDMETHODIMP_(ULONG) Pin::AddRef(){return f.AddRef();}
STDMETHODIMP_(ULONG) Pin::Release(){return f.Release();}
STDMETHODIMP Pin::QueryInterface(REFIID id,void **res) {
    if(!res)return E_POINTER;
    *res=nullptr;
    if(id==IID_IUnknown || id==IID_IPin)*res=static_cast<IPin*>(this);
    else if(input() && id==IID_IMemInputPin)*res=static_cast<IMemInputPin*>(this);
    else if(!input() && (id==IID_IMediaSeeking || id==IID_IMediaPosition)) {
        Guard g(f.lock);
        if(!seeker.p){
            Ref<ISeekingPassThru> pass;
            HRESULT hr=CoCreateInstance(CLSID_SeekingPassThru,static_cast<IPin*>(this),CLSCTX_INPROC_SERVER,
                                        IID_IUnknown,reinterpret_cast<void**>(&seeker.p));
            if(FAILED(hr))return hr;
            hr=seeker->QueryInterface(IID_PPV_ARGS(&pass.p));
            if(SUCCEEDED(hr))hr=pass->Init(FALSE,&f.in);
            if(FAILED(hr)){pass.reset();seeker.reset();return hr;}
        }
        return seeker->QueryInterface(id,res);
    } else return E_NOINTERFACE;
    AddRef();return S_OK;
}
STDMETHODIMP Pin::QueryPinInfo(PIN_INFO *info) {
    if(!info)return E_POINTER;
    info->dir=direction;info->pFilter=&f;f.AddRef();wcscpy_s(info->achName,name);return S_OK;
}
STDMETHODIMP Pin::ConnectedTo(IPin **other) {
    Guard g(f.lock);return peer.give(other);
}
STDMETHODIMP Pin::ConnectionMediaType(AM_MEDIA_TYPE *type) {
    if(!type)return E_POINTER;
    Guard g(f.lock);
    if(!peer.p)return VFW_E_NOT_CONNECTED;
    return copyType(*type,f.format.type);
}
STDMETHODIMP Pin::QueryAccept(const AM_MEDIA_TYPE *t) {
    if(!isPCM(t))return S_FALSE;
    Ref<IPin> down;
    {
        Guard g(f.lock);
        if(!input())return !f.in.peer.p||compatible(f.format.type,t)?S_OK:S_FALSE;
        down=f.out.peer;
        if(!down.p || compatible(f.format.type,t))return S_OK;
    }
    return down->QueryAccept(t)==S_OK?S_OK:S_FALSE;
}
STDMETHODIMP Pin::ReceiveConnection(IPin *up,const AM_MEDIA_TYPE *t) {
    if(!up || !t)return E_POINTER;
    if(!input())return VFW_E_INVALID_DIRECTION;
    PIN_DIRECTION dir;
    if(FAILED(up->QueryDirection(&dir)) || dir!=PINDIR_OUTPUT)return VFW_E_INVALID_DIRECTION;
    if(!isPCM(t))return VFW_E_TYPE_NOT_ACCEPTED;
    Guard g(f.lock);
    if(peer.p)return VFW_E_ALREADY_CONNECTED;
    if(f.state!=State_Stopped)return VFW_E_NOT_STOPPED;
    if(f.out.peer.p && !compatible(f.format.type,t))return VFW_E_TYPE_NOT_ACCEPTED;
    HRESULT hr=f.format.set(*t);
    if(FAILED(hr))return hr;
    peer.reset(up);return S_OK;
}
STDMETHODIMP Pin::Connect(IPin *down,const AM_MEDIA_TYPE *t) {
    if(!down)return E_POINTER;
    if(input())return VFW_E_INVALID_DIRECTION;
    Guard g(f.lock);
    if(peer.p)return VFW_E_ALREADY_CONNECTED;
    if(f.state!=State_Stopped)return VFW_E_NOT_STOPPED;
    if(!f.in.peer.p)return VFW_E_NOT_CONNECTED;
    if(!compatible(f.format.type,t))return VFW_E_TYPE_NOT_ACCEPTED;
    Ref<IMemInputPin> sink;
    HRESULT hr=down->QueryInterface(IID_PPV_ARGS(&sink.p));
    if(FAILED(hr))return hr;
    peer.reset(down);
    hr=down->ReceiveConnection(this,&f.format.type);
    if(hr!=S_OK){peer.reset();return FAILED(hr)?hr:VFW_E_TYPE_NOT_ACCEPTED;}
    f.sink=sink;
    hr=f.negotiate();
    if(FAILED(hr)){
        down->Disconnect();peer.reset();f.sink.reset();f.copyAlloc.reset();
    }
    return hr;
}
STDMETHODIMP Pin::Disconnect() {
    Guard g(f.lock);
    if(!peer.p)return S_FALSE;
    if(f.state!=State_Stopped)return VFW_E_NOT_STOPPED;
    if(input()){f.alloc.reset();f.readonly=false;} else {f.sink.reset();}
    f.copyAlloc.reset();
    peer.reset();
    if(!f.in.peer.p && !f.out.peer.p)freeType(f.format.type);
    return S_OK;
}
STDMETHODIMP Pin::GetAllocator(IMemAllocator **a) {
    if(!a)return E_POINTER;
    Guard g(f.lock);
    *a=nullptr;
    if(!f.alloc.p){
        HRESULT hr=CoCreateInstance(CLSID_MemoryAllocator,nullptr,CLSCTX_INPROC_SERVER,
                                    IID_PPV_ARGS(&f.alloc.p));
        if(FAILED(hr))return hr;
    }
    return f.alloc.give(a);
}
STDMETHODIMP Pin::GetAllocatorRequirements(ALLOCATOR_PROPERTIES *p) {
    if(!p)return E_POINTER;
    Guard g(f.lock);
    *p={};
    return f.sink.p?f.sink->GetAllocatorRequirements(p):E_NOTIMPL;
}
STDMETHODIMP Pin::NotifyAllocator(IMemAllocator *a,BOOL readOnly) {
    if(!a)return E_POINTER;
    Guard g(f.lock);
    f.alloc.reset(a);f.readonly=readOnly!=FALSE;
    return f.negotiate();
}
HRESULT Filter::negotiate() {
    if(!sink.p || !alloc.p)return S_OK;
    // Most decoder outputs allow in-place updates. If the samples are read-only
    // or the renderer insists on its own allocator, deliver a writable copy.
    if(!readonly && sink->NotifyAllocator(alloc.p,FALSE)==S_OK){
        copyAlloc.reset();return S_OK;
    }
    Ref<IMemAllocator> writable;
    HRESULT hr=sink->GetAllocator(&writable.p);
    if(FAILED(hr) || !writable.p || writable.p==alloc.p) {
        writable.reset();
        hr=CoCreateInstance(CLSID_MemoryAllocator,nullptr,CLSCTX_INPROC_SERVER,
                            IID_PPV_ARGS(&writable.p));
        if(FAILED(hr))return hr;
    }
    ALLOCATOR_PROPERTIES needed{},req{},actual{};
    hr=alloc->GetProperties(&needed);
    if(FAILED(hr))return hr;
    if(FAILED(sink->GetAllocatorRequirements(&req)))req={};
    needed.cBuffers=std::max(2L,std::max(req.cBuffers,needed.cBuffers));
    needed.cbBuffer=std::max(65536L,std::max(req.cbBuffer,needed.cbBuffer));
    needed.cbAlign=std::max(1L,req.cbAlign);
    needed.cbPrefix=std::max(0L,req.cbPrefix);
    hr=writable->SetProperties(&needed,&actual);
    if(FAILED(hr))return hr;
    if(actual.cbBuffer<needed.cbBuffer)return VFW_E_BUFFER_OVERFLOW;
    hr=sink->NotifyAllocator(writable.p,FALSE);
    if(hr!=S_OK)return FAILED(hr)?hr:VFW_E_NO_ALLOCATOR;
    if(state!=State_Stopped && FAILED(hr=writable->Commit()))return hr;
    copyAlloc=writable;
    return S_OK;
}
HRESULT Filter::changeState(FILTER_STATE target) {
    {
        Guard g(lock);
        if(state==target)return S_OK;
        if(target==State_Stopped){
            if(copyAlloc.p)copyAlloc->Decommit();
            flushing=false;
        }else if(state==State_Stopped && copyAlloc.p){
            HRESULT hr=copyAlloc->Commit();
            if(FAILED(hr))return hr;
        }
        state=target;
    }
    if(engine)KinoState(engine,target);
    return S_OK;
}
STDMETHODIMP Pin::BeginFlush() {
    if(!input())return E_UNEXPECTED;
    Ref<IPin> next;
    {
        Guard g(f.lock);f.flushing=true;next=f.out.peer;
        if(f.copyAlloc.p)f.copyAlloc->Decommit();
    }
    if(f.engine)KinoFlush(f.engine);
    return next.p?next->BeginFlush():S_OK;
}
STDMETHODIMP Pin::EndFlush() {
    if(!input())return E_UNEXPECTED;
    Ref<IPin> next;
    {Guard g(f.lock);next=f.out.peer;}
    HRESULT hr=next.p?next->EndFlush():S_OK;
    Guard g(f.lock);
    if(f.copyAlloc.p && f.state!=State_Stopped && SUCCEEDED(hr))hr=f.copyAlloc->Commit();
    f.flushing=false;
    return hr;
}
STDMETHODIMP Pin::EndOfStream() {
    if(!input())return E_UNEXPECTED;
    Ref<IPin> next;
    {Guard g(f.lock);if(f.flushing)return S_FALSE;next=f.out.peer;}
    return next.p?next->EndOfStream():S_OK;
}
STDMETHODIMP Pin::NewSegment(REFERENCE_TIME start,REFERENCE_TIME stop,double rate) {
    if(!input())return E_UNEXPECTED;
    Ref<IPin> next;
    {Guard g(f.lock);next=f.out.peer;}
    if(f.engine)KinoSegment(f.engine,start,rate);
    return next.p?next->NewSegment(start,stop,rate):S_OK;
}
HRESULT writableSample(IMediaSample* src,IMediaSample* dst,AM_MEDIA_TYPE* newType) {
    const LONG len=src->GetActualDataLength();
    if(len<0 || len>src->GetSize() || len>dst->GetSize())return VFW_E_BUFFER_OVERFLOW;
    BYTE *a=nullptr,*b=nullptr;
    HRESULT hr;
    if(FAILED(hr=src->GetPointer(&a)) || FAILED(hr=dst->GetPointer(&b)))return hr;
    if(!a || !b)return E_POINTER;
    memcpy(b,a,len);
    if(FAILED(hr=dst->SetActualDataLength(len)))return hr;
    REFERENCE_TIME t{},stop{};
    hr=src->GetTime(&t,&stop);
    if(hr==S_OK)dst->SetTime(&t,&stop);
    else if(hr==VFW_S_NO_STOP_TIME)dst->SetTime(&t,nullptr);
    else dst->SetTime(nullptr,nullptr);
    if(src->GetMediaTime(&t,&stop)==S_OK)dst->SetMediaTime(&t,&stop);
    else dst->SetMediaTime(nullptr,nullptr);
    dst->SetSyncPoint(src->IsSyncPoint()==S_OK);
    dst->SetDiscontinuity(src->IsDiscontinuity()==S_OK);
    dst->SetPreroll(src->IsPreroll()==S_OK);
    if(newType)return dst->SetMediaType(newType);
    return S_OK;
}
STDMETHODIMP Pin::Receive(IMediaSample *s) {
    if(!s)return E_POINTER;
    SampleType changed;
    HRESULT hr=s->GetMediaType(&changed.p);
    if(FAILED(hr))return hr;
    Ref<IMemInputPin> sink;
    Ref<IMemAllocator> alloc;
    WAVEFORMATEXTENSIBLE wave{};
    DWORD size;
    {
        Guard g(f.lock);
        if(f.flushing)return S_FALSE;
        if(f.state==State_Stopped)return VFW_E_WRONG_STATE;
        if(!f.sink.p)return VFW_E_NOT_CONNECTED;
        if(changed.p) {
            if(!isPCM(changed.p))return VFW_E_TYPE_NOT_ACCEPTED;
            if(FAILED(hr=f.format.set(*changed.p)))return hr;
        }
        const auto& type=f.format.type;
        size=std::min<DWORD>(type.cbFormat,sizeof(wave));
        if(!type.pbFormat || size<sizeof(PCMWAVEFORMAT))return VFW_E_TYPE_NOT_ACCEPTED;
        memcpy(&wave,type.pbFormat,size);
        sink=f.sink;alloc=f.copyAlloc;
    }
    // Never hold the graph/state lock across renderer calls. Receive may wait
    // until another thread flushes or restarts the graph.
    Ref<IMediaSample> copy;
    if(alloc.p){
        hr=alloc->GetBuffer(&copy.p,nullptr,nullptr,0);
        if(FAILED(hr))return hr;
        hr=writableSample(s,copy.p,changed.p);
        if(FAILED(hr))return hr;
        s=copy.p;
    }
    if(f.engine && s->GetActualDataLength()>0 && s->GetActualDataLength()<=s->GetSize())
        KinoAudio(f.engine,s,&wave.Format,size);
    return sink->Receive(s);
}
struct Factory final: IClassFactory {
    std::atomic<ULONG> refs{1};
    const bool page;
    explicit Factory(bool p):page(p){}
    STDMETHODIMP QueryInterface(REFIID id,void **res) override {
        if(!res)return E_POINTER;
        *res=nullptr;
        if(id!=IID_IUnknown && id!=IID_IClassFactory)return E_NOINTERFACE;
        *res=static_cast<IClassFactory*>(this);AddRef();return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override {return ++refs;}
    STDMETHODIMP_(ULONG) Release() override {ULONG n=--refs;if(!n)delete this;return n;}
    STDMETHODIMP CreateInstance(IUnknown *outer,REFIID id,void **res) override {
        if(!res)return E_POINTER;
        *res=nullptr;
        if(outer)return CLASS_E_NOAGGREGATION;
        try{
            if(page)return CreateKinoPage(id,res);
            auto f=new(std::nothrow) Filter;
            if(!f)return E_OUTOFMEMORY;
            HRESULT hr=f->QueryInterface(id,res);
            f->Release();
            return hr;
        } catch (const std::bad_alloc&){return E_OUTOFMEMORY;}
          catch (...) {return E_FAIL;}
    }
    STDMETHODIMP LockServer(BOOL) override {return S_OK;}
};
} // namespace
#pragma comment(linker,"/EXPORT:DllGetClassObject,PRIVATE")
#pragma comment(linker,"/EXPORT:DllCanUnloadNow,PRIVATE")
extern "C" HRESULT WINAPI DllGetClassObject(REFCLSID cls,REFIID id,void **res) {
    if(!res)return E_POINTER;
    *res=nullptr;
    if(cls!=CLSID_KinoMRX && cls!=CLSID_KinoPage)return CLASS_E_CLASSNOTAVAILABLE;
    auto factory=new(std::nothrow) Factory(cls==CLSID_KinoPage);
    if(!factory)return E_OUTOFMEMORY;
    HRESULT hr=factory->QueryInterface(id,res);
    factory->Release();
    return hr;
}
// The property page and asynchronous engine also own code in this module.
extern "C" HRESULT WINAPI DllCanUnloadNow(){return S_FALSE;}
