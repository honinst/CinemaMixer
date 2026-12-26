// Smoke-test the actual .ax COM classes in a hidden, private window.
// cl /std:c++17 /EHsc /MT /utf-8 /DUNICODE /D_UNICODE page_test.cpp
// page_test.exe <full-path-to-KinoMRX.ax> [--controls-only]
// Normal mode additionally re-reads each mix through IPropertyPage::Show / KinoGet.
#include "api.h"
#include <commctrl.h>
#include <cstdio>
#include <cwchar>
#include <cstdlib>
#include <thread>
#include <atomic>
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "uuid.lib")
#pragma comment(lib, "strmiids.lib")

namespace {
enum : int {
    AI=4101, ORIGINAL, NIGHT, SPEECH_ONLY, RESET, STATUS,
    SLIDER=4300, VALUE=4400
};
using FactoryFn = HRESULT (STDAPICALLTYPE*)(REFCLSID, REFIID, void**);
void expect(bool ok, int line, const char* what) {
    if (ok) return;
    fprintf(stderr, "FAIL page_test.cpp:%d %s (win32=%lu)\n", line, what, GetLastError());
    throw 1;
}
#define REQUIRE(x) expect(!!(x),__LINE__,#x)
#define CALL(x) do { HRESULT r_ = (x); if (FAILED(r_)) { \
    fprintf(stderr, "HRESULT 0x%08lX ", (unsigned long)r_); \
    expect(false,__LINE__,#x); }} while (false)

template<class T> struct Hold {
    T* ptr = nullptr;
    ~Hold() { if (ptr) ptr->Release(); }
    T* operator->() const { return ptr; }
};
struct Window {
    HWND handle;
    ~Window() { if (handle) DestroyWindow(handle); }
};
// Stack-owned by the test. The property page must balance its references.
struct Site final : IPropertyPageSite {
    LONG refs = 1;
    STDMETHODIMP QueryInterface(REFIID iid, void** out) override {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (iid != IID_IUnknown && iid != IID_IPropertyPageSite) return E_NOINTERFACE;
        *out = static_cast<IPropertyPageSite*>(this);
        AddRef();
        return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&refs); }
    STDMETHODIMP_(ULONG) Release() override { return InterlockedDecrement(&refs); }
    STDMETHODIMP OnStatusChange(DWORD) override { return S_OK; }
    STDMETHODIMP GetLocaleID(LCID* value) override {
        if (!value) return E_POINTER;
        *value = GetUserDefaultLCID();
        return S_OK;
    }
    STDMETHODIMP GetPageContainer(IUnknown** value) override {
        if (!value) return E_POINTER;
        *value = nullptr;
        return E_NOINTERFACE;
    }
    STDMETHODIMP TranslateAccelerator(MSG*) override { return S_FALSE; }
};
struct Mixer {
    HWND parent, window;
    IPropertyPage* page;
    bool readBack;
    HWND control(int id) const {
        HWND child = GetDlgItem(window, id);
        REQUIRE(child && GetParent(child) == window);
        return child;
    }
    void click(int id) const {
        HWND button = control(id);
        REQUIRE(IsWindowEnabled(button));
        SendMessageW(window, WM_COMMAND, MAKEWPARAM(id, BN_CLICKED), LPARAM(button));
    }
    void drag(int index, int pct) const {
        HWND track = control(SLIDER+index);
        REQUIRE(SendMessageW(track, TBM_GETRANGEMIN, 0, 0) == 0);
        REQUIRE(SendMessageW(track, TBM_GETRANGEMAX, 0, 0) == 200);
        SendMessageW(track, TBM_SETPOS, TRUE, pct);
        SendMessageW(window, WM_HSCROLL, MAKEWPARAM(TB_THUMBTRACK,pct), LPARAM(track));
        SendMessageW(window, WM_HSCROLL, MAKEWPARAM(TB_ENDTRACK,0), LPARAM(track));
    }
    void check(bool original, int speech, int music, int fx) const {
        const int levels[] = {speech,music,fx};
        for (int read = 0; read <= int(readBack); ++read) {
            // Show refreshes the controls *from the filter*. The top-level
            // parent is never shown, so the page remains invisible.
            if (read) CALL(page->Show(SW_SHOWNA));
            REQUIRE(!IsWindowVisible(parent) && !IsWindowVisible(window));
            REQUIRE(SendMessageW(control(ORIGINAL),BM_GETCHECK,0,0) == (original ? BST_CHECKED : BST_UNCHECKED));
            REQUIRE(SendMessageW(control(AI),BM_GETCHECK,0,0) == (original ? BST_UNCHECKED : BST_CHECKED));
            for (int i = 0; i < 3; ++i) {
                int got = int(SendMessageW(control(SLIDER+i),TBM_GETPOS,0,0));
                if (got != levels[i])
                    fprintf(stderr,"i=%d expected=%d got=%d readBack=%d\n",i,levels[i],got,read);
                REQUIRE(got == levels[i]);
                wchar_t label[32]{}, expected[32]{};
                swprintf_s(expected, L"%d %%", levels[i]);
                REQUIRE(GetWindowTextW(control(VALUE+i),label,_countof(label)) > 0);
                REQUIRE(wcscmp(label,expected)==0);
            }
        }
    }
};
void testTiming() {
    LONG h[64]{};
    const ULONGLONG session = 31;
    REQUIRE(!KinoReadTiming(h, session).generation);
    h[43] = 777;
    h[41] = -160;
    h[46] = 2;
    h[42] = (776 << 16) | 590; // Retired track's request.
    auto visible = KinoReadTiming(h, session);
    REQUIRE(visible.generation==777 && !visible.pending && visible.milliseconds==-160 && visible.lockState==2);
    REQUIRE(!KinoSendTiming(h, session+1, visible, 50, true));
    REQUIRE(KinoSendTiming(h, session, visible, -50, true));
    REQUIRE(KinoSendTiming(h, session, visible, -50, true));
    auto next = KinoReadTiming(h, session);
    REQUIRE(next.pending && next.milliseconds==-260 && h[41]==-160);
    h[41] = -260;
    REQUIRE(!KinoReadTiming(h, session).pending);
    REQUIRE(KinoSendTiming(h, session, visible, 239, false));
    REQUIRE(KinoReadTiming(h, session).milliseconds==240);
    h[43] = 778;
    h[41] = 0;
    LONG previous = h[42];
    REQUIRE(!KinoSendTiming(h, session, visible, 50, true));
    REQUIRE(previous==h[42]);
    auto fresh = KinoReadTiming(h, session);
    REQUIRE(!fresh.pending && fresh.milliseconds==0);
    std::atomic<int> failures{0};
    auto step = [&] {
        for (int i=0; i<8; ++i)
            if (!KinoSendTiming(h, session, fresh, 50, true)) ++failures;
    };
    std::thread other(step);
    step();
    other.join();
    REQUIRE(!failures && KinoReadTiming(h, session).milliseconds==800);
    h[43] = 0;
    REQUIRE(!KinoSendTiming(h, session, fresh, 0, false));
    REQUIRE(KinoReadTiming(h, session).milliseconds==0);
    printf("PASS sync requests, acknowledgement, concurrent steps, session and track isolation\n");
}

void test(FactoryFn factory, bool readBack) {
    Hold<IClassFactory> filterFactory;
    Hold<IBaseFilter> filter;
    Hold<ISpecifyPropertyPages> pages;
    CALL(factory(CLSID_KinoMRX,IID_PPV_ARGS(&filterFactory.ptr)));
    CALL(filterFactory->CreateInstance(nullptr,IID_PPV_ARGS(&filter.ptr)));
    CALL(filter->QueryInterface(IID_PPV_ARGS(&pages.ptr)));
    CAUUID list{};
    CALL(pages->GetPages(&list));
    bool found = false;
    for (ULONG i=0; list.pElems && i<list.cElems; ++i)
        if (list.pElems[i] == CLSID_KinoPage) found = true;
    CoTaskMemFree(list.pElems);
    REQUIRE(found);
    Hold<IKinoSpecifyPages2> pages2;
    CALL(filter->QueryInterface(IID_PPV_ARGS(&pages2.ptr)));
    Hold<IPropertyPage> direct;
    CALL(pages2->CreatePage(CLSID_KinoPage,&direct.ptr));
    REQUIRE(direct.ptr);

    Hold<IClassFactory> pageFactory;
    CALL(factory(CLSID_KinoPage,IID_PPV_ARGS(&pageFactory.ptr)));
    Site site;
    Window container{CreateWindowExW(0,L"STATIC",L"MRX hidden page test",
        WS_POPUP | WS_CLIPCHILDREN,0,0,1,1,nullptr,nullptr,GetModuleHandleW(nullptr),nullptr)};
    REQUIRE(container.handle && !IsWindowVisible(container.handle));
    Hold<IPropertyPage> page;
    CALL(pageFactory->CreateInstance(nullptr,IID_PPV_ARGS(&page.ptr)));
    CALL(page->SetPageSite(&site));
    IUnknown* selected = filter.ptr;
    CALL(page->SetObjects(1,&selected));
    PROPPAGEINFO info{};
    info.cb = sizeof(info);
    CALL(page->GetPageInfo(&info));
    const bool title = info.pszTitle && wcscmp(info.pszTitle,L"CinemaMixer")==0;
    CoTaskMemFree(info.pszTitle);
    CoTaskMemFree(info.pszDocString);
    CoTaskMemFree(info.pszHelpFile);
    REQUIRE(title && info.size.cx>0 && info.size.cy>0);
    RECT rect{0,0,info.size.cx,info.size.cy};
    REQUIRE(MoveWindow(container.handle,0,0,rect.right,rect.bottom,FALSE));
    CALL(page->Activate(container.handle,&rect,FALSE));
    CALL(page->Move(&rect));
    CALL(page->Show(SW_SHOWNA));
    HWND child=GetWindow(container.handle,GW_CHILD);
    REQUIRE(child && GetParent(child)==container.handle);
    REQUIRE(!IsWindowVisible(child));
    Mixer mix{container.handle,child,page.ptr,readBack};
    wchar_t txt[50]{};
    GetWindowTextW(mix.control(4200),txt,_countof(txt));
    wchar_t forced[8]{};
    DWORD len=GetEnvironmentVariableW(L"CINEMAMIXER_LANG",forced,_countof(forced));
    bool ru=false;
    if(len==2 && !_wcsicmp(forced,L"ru"))ru=true;
    if(len==2 && !_wcsicmp(forced,L"en"))ru=false;
    REQUIRE(wcscmp(txt,ru ? L"Речь" : L"Dialogue")==0);
    REQUIRE(GetWindowTextLengthW(mix.control(STATUS))>0);
    auto shown = [&](int id) { return bool(GetWindowLongPtrW(mix.control(id), GWL_STYLE) & WS_VISIBLE); };
    REQUIRE(!shown(SYNC_BAR));
    mix.click(SYNC_TOGGLE);
    REQUIRE(shown(SYNC_BAR) && shown(SYNC_ZERO) && !IsWindowEnabled(mix.control(SYNC_BAR)));
    HWND sync = mix.control(SYNC_BAR);
    REQUIRE(SendMessageW(sync, TBM_GETRANGEMIN, 0, 0)==-1000);
    REQUIRE(SendMessageW(sync, TBM_GETRANGEMAX, 0, 0)==1000);
    REQUIRE(SendMessageW(sync, TBM_GETLINESIZE, 0, 0)==10);
    REQUIRE(SendMessageW(sync, TBM_GETPAGESIZE, 0, 0)==50);
    GetWindowTextW(mix.control(SYNC_EARLIER),txt,_countof(txt));
    REQUIRE(wcscmp(txt,ru ? L"Раньше" : L"Earlier")==0);
    GetWindowTextW(mix.control(SYNC_LATER),txt,_countof(txt));
    REQUIRE(wcscmp(txt,ru ? L"Позже" : L"Later")==0);
    mix.drag(1,65); mix.check(false,100,65,25);
    mix.click(SYNC_TOGGLE);
    REQUIRE(!shown(SYNC_BAR) && !shown(SYNC_ZERO));
    mix.check(false,100,65,25);
    mix.click(NIGHT);        mix.check(false,100,40,25);
    mix.drag(0,177);         mix.check(false,177,40,25);
    mix.drag(1,23);          mix.check(false,177,23,25);
    mix.drag(2,200);         mix.check(false,177,23,200);
    mix.click(ORIGINAL);     mix.check(true,177,23,200);
    mix.click(AI);           mix.check(false,177,23,200);
    mix.click(ORIGINAL);
    mix.drag(0,0);           mix.check(false,0,23,200);
    mix.click(SPEECH_ONLY);  mix.check(false,100,0,0);
    mix.click(RESET);        mix.check(false,100,100,100);
    mix.click(NIGHT);        mix.check(false,100,40,25);
    REQUIRE(page->IsPageDirty()==S_FALSE);
    CALL(page->Apply());
    CALL(page->Show(SW_HIDE));
    CALL(page->Deactivate());
    REQUIRE(!IsWindow(child) && !GetWindow(container.handle,GW_CHILD));
    CALL(page->SetObjects(0,nullptr));
    CALL(page->SetPageSite(nullptr));
    REQUIRE(site.refs==1);
    printf("PASS panel %ldx%ld, sliders, presets, bypass, status, deactivate, filter readback=%s\n",
           rect.right,rect.bottom,readBack?"yes":"skipped");
}
} // namespace
int wmain(int argc,wchar_t** argv) {
    if (argc<2 || argc>3 || (argc==3 && wcscmp(argv[2],L"--controls-only"))) {
        fprintf(stderr,"Usage: page_test.exe <path-to-filter.ax> [--controls-only]\n");
        return 2;
    }
    if (FAILED(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED))) return 3;
    HMODULE module=LoadLibraryW(argv[1]);
    int error=0;
    try {
        REQUIRE(module);
        FactoryFn factory{};
        FARPROC proc=GetProcAddress(module,"DllGetClassObject");
        static_assert(sizeof(factory)==sizeof(proc));
        CopyMemory(&factory,&proc,sizeof(proc));
        REQUIRE(factory);
        testTiming();
        test(factory,argc==2);
    } catch (...) { error=1; }
    if (module) FreeLibrary(module);
    CoUninitialize();
    return error;
}
