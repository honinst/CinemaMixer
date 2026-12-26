#pragma once
#include <windows.h>
#include <dshow.h>
#include <ocidl.h>

inline constexpr CLSID CLSID_KinoMRX={0x8f3c2773,0x8466,0x47f5,{0x9e,0x34,0x78,0x4e,0x2f,0x96,0x6d,0x13}};
inline constexpr CLSID CLSID_KinoPage={0x3aedad02,0x70bf,0x410d,{0x8b,0xa8,0x3c,0x5e,0x5b,0x1e,0xe3,0x42}};
HRESULT CreateKinoPage(REFIID riid,void** out);
struct Kino;
Kino* KinoCreate();
void KinoDestroy(Kino*);
void KinoGraph(Kino*,IFilterGraph*);
void KinoState(Kino*, FILTER_STATE);
void KinoSegment(Kino*, REFERENCE_TIME start, double rate);
void KinoAudio(Kino*,IMediaSample*, const WAVEFORMATEX*, DWORD formatSize);
void KinoFlush(Kino*);
// IPC state for the property page and the standalone panel. A generation is
// only unique within one worker. The local session serial prevents a click
// on an old page from affecting a newer player with the same generation.
struct KinoTiming {
    ULONGLONG session = 0;
    LONG generation = 0;
    int milliseconds = 0;
    LONG lockState = 0;
    bool pending = false;
    LONG saveState = 0;
    LONG seekSerial = 0;
    bool matches(const KinoTiming& other) const {
        return session == other.session && generation == other.generation;
    }
};
inline int KinoSnap(int value) {
    if (value >= 1000) return 1000;
    if (value <= -1000) return -1000;
    return ((value + (value < 0 ? -5 : 5)) / 10) * 10;
}
inline LONG KinoRead(volatile LONG* p) {
    return InterlockedCompareExchange(p, 0, 0);
}
inline KinoTiming KinoReadTiming(volatile LONG* h, ULONGLONG session) {
    if (!h) return {};
    for (int n = 0; n < 4; ++n) {
        LONG generation = KinoRead(h + 43);
        if (generation <= 0 || generation > 32767) return {};
        LONG request = KinoRead(h + 42);
        LONG applied = KinoRead(h + 41);
        LONG status = KinoRead(h + 46);
        LONG saved = KinoRead(h + 51);
        LONG seek = KinoRead(h + 50);
        if (generation != KinoRead(h + 43) || request != KinoRead(h + 42)) continue;
        bool pending = HIWORD(request) == generation;
        int offset = pending ? static_cast<SHORT>(LOWORD(request)) : applied;
        return {session, generation, KinoSnap(offset), status, pending && offset != applied, saved, seek};
    }
    return {};
}
inline bool KinoSendTiming(volatile LONG* h, ULONGLONG session,
                           const KinoTiming& visible, int value, bool relative) {
    if (!h || !visible.generation || session != visible.session) return false;
    for (int i = 0; i < 32; ++i) {
        LONG generation = KinoRead(h + 43);
        if (generation != visible.generation || generation < 1 || generation > 32767) return false;
        LONG previous = KinoRead(h + 42);
        int from = HIWORD(previous) == generation
                 ? static_cast<SHORT>(LOWORD(previous)) : KinoRead(h + 41);
        int offset = KinoSnap(relative ? KinoSnap(from) + KinoSnap(value) : value);
        LONG packed = (generation << 16) | (offset & 65535);
        if (generation != KinoRead(h + 43)) return false;
        // h[42] retains the latest request until the track changes. CAS
        // lets two open panels safely apply increments to the same request.
        if (InterlockedCompareExchange(h + 42, packed, previous) == previous)
            return generation == KinoRead(h + 43);
    }
    return false;
}
void KinoGet(bool* original,int* speech,int* music,int* fx,wchar_t* msg,int capacity,KinoTiming& timing);
bool KinoSetTiming(const KinoTiming& visible, int value, bool relative);

// Control IDs shared with the hidden-window UI tests and standalone host.
enum KinoSyncControl {
    SYNC_TOGGLE = 4500, SYNC_BAR, SYNC_EARLIER, SYNC_LATER,
    SYNC_MINUS, SYNC_VALUE, SYNC_PLUS, SYNC_ZERO,
    SYNC_INDICATOR, SYNC_SUMMARY
};
void KinoMix(bool original,int speech,int music,int fx);
HINSTANCE KinoInstance();

// ISpecifyPropertyPages2, supported by both MPC variants for private filters.
struct __declspec(uuid("03481710-D73E-4674-839F-03EDE2D60ED8"))
IKinoSpecifyPages2 : ISpecifyPropertyPages {
    virtual HRESULT STDMETHODCALLTYPE CreatePage(const GUID& id, IPropertyPage** page) = 0;
};

inline bool KinoRussian() {
    wchar_t lang[8]{};
    DWORD n=GetEnvironmentVariableW(L"CINEMAMIXER_LANG", lang, _countof(lang));
    if (n && n<_countof(lang)) {
        if (!_wcsicmp(lang,L"en")) return false;
        if (!_wcsicmp(lang,L"ru")) return true;
    }
    return false;
}
inline const wchar_t* KinoText(const wchar_t* english,const wchar_t* russian) {
    static const bool useRussian = KinoRussian();
    return useRussian ? russian : english;
}
