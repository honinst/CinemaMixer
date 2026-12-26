// Native, in-process property page for the KinoMRX DirectShow filter.
// This is a live mixer. No changes are queued for the host's Apply button.
#include "api.h"
#include <commctrl.h>
#include <cwchar>
#include <new>
#include <initializer_list>

#pragma comment(lib, "comctl32.lib")
#pragma comment(lib, "user32.lib")
#pragma comment(lib, "gdi32.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "uuid.lib")

namespace {
constexpr int WIDTH = 480, HEIGHT = 300;
constexpr UINT_PTR POLL = 1;
enum Control {
    AI = 4101, ORIGINAL, NIGHT, SPEECH_ONLY, RESET,
    STATUS, RULE, LOW, MID, HIGH,
    LABEL = 4200, SLIDER = 4300, VALUE = 4400
};

int clampLevel(int value) { return value < 0 ? 0 : value > 200 ? 200 : value; }

void updateText(HWND item, const wchar_t* text) {
    wchar_t previous[512]{};
    GetWindowTextW(item, previous, _countof(previous));
    if (wcscmp(previous, text) != 0) SetWindowTextW(item, text);
}

class Page final : public IPropertyPage {
    LONG refs = 1;
    IPropertyPageSite* site = nullptr;
    IUnknown* object = nullptr;
    HWND window = nullptr;
    HFONT regular = nullptr, bold = nullptr;
    int level[3] = {100, 40, 25};
    bool original = false, ready = false, expanded = false;
    KinoTiming timing{};
    bool ignoreDrag = false, waitingAfterSeek = false;

    HWND item(int id) const { return GetDlgItem(window, id); }
    void check(int id, bool checked) {
        const LRESULT value = checked ? BST_CHECKED : BST_UNCHECKED;
        if (SendDlgItemMessageW(window, id, BM_GETCHECK, 0, 0) != value)
            SendDlgItemMessageW(window, id, BM_SETCHECK, value, 0);
    }
    void displayMix() {
        check(AI, !original);
        check(ORIGINAL, original);
        for (int i = 0; i < 3; ++i) {
            HWND control = item(SLIDER+i);
            if (SendMessageW(control, TBM_GETPOS, 0, 0) != level[i])
                SendMessageW(control, TBM_SETPOS, TRUE, level[i]);
            wchar_t value[20]{};
            swprintf_s(value, L"%d %%", level[i]);
            updateText(item(VALUE+i), value);
        }
    }
    void displayTiming(const KinoTiming& next) {
        HWND bar = item(SYNC_BAR);
        bool dragging = GetCapture() == bar;
        if (!timing.matches(next) && dragging) {
            // The pointer can still be down when playback changes tracks.
            // Ignore the remainder of that gesture, including thumb release.
            ignoreDrag = true;
        }
        if (!timing.matches(next) || next.lockState != 0) waitingAfterSeek = false;
        else if (timing.seekSerial != next.seekSerial) waitingAfterSeek = true;
        timing = next;
        int ms = timing.milliseconds;
        if ((!dragging || ignoreDrag) && SendMessageW(bar, TBM_GETPOS, 0, 0) != ms)
            SendMessageW(bar, TBM_SETPOS, TRUE, ms);
        wchar_t text[32]{};
        if (timing.generation) {
            swprintf_s(text, ms ? L"%+d %s%s" : L"%d %s%s", ms, KinoText(L"ms",L"мс"),
                       timing.pending ? L"…" : L"");
        } else {
            wcscpy_s(text, L"—");
        }
        updateText(item(SYNC_VALUE), text);
        for (int id : {SYNC_BAR, SYNC_MINUS, SYNC_PLUS, SYNC_ZERO}) {
            bool enable = timing.generation != 0;
            if (id == SYNC_MINUS) enable = enable && ms > -1000;
            if (id == SYNC_PLUS) enable = enable && ms < 1000;
            if (bool(IsWindowEnabled(item(id))) != enable) EnableWindow(item(id),enable);
        }
    }
    void displayStatus(bool bypass) {
        const wchar_t* phase;
        if (bypass || timing.lockState == 3) phase = KinoText(L"Original audio",L"Исходный звук");
        else if (!timing.generation) phase = KinoText(L"Waiting for audio",L"Ожидание звука");
        else if (timing.lockState == 1) phase = KinoText(L"AI active",L"ИИ активен");
        else if (timing.lockState == 2) phase = KinoText(L"Low buffer",L"Не хватает буфера");
        else if (waitingAfterSeek) phase = KinoText(L"Syncing after seek…",L"После перемотки…");
        else phase = KinoText(L"Waiting for sync…",L"Поиск синхронизации…");
        wchar_t state[80]{};
        swprintf_s(state, L"●  %s", phase);
        updateText(item(SYNC_INDICATOR), state);

        const wchar_t* saved = nullptr;
        if (timing.pending) saved = KinoText(L"Applying…",L"Применение…");
        else switch (timing.saveState) {
        case 1: saved = KinoText(L"Saving…",L"Сохранение…"); break;
        case 2: saved = KinoText(L"Saved",L"Сохранено"); break;
        case 3: saved = KinoText(L"Save failed",L"Не сохранено"); break;
        case 4: saved = KinoText(L"Reset",L"Сброшено"); break;
        }
        wchar_t summary[96]{};
        if (timing.generation && (saved || timing.milliseconds)) {
            swprintf_s(summary, timing.milliseconds ? L"%+d %s" : L"%d %s",
                       timing.milliseconds, KinoText(L"ms",L"мс"));
            if (saved) {
                wcscat_s(summary, L"  ·  ");
                wcscat_s(summary, saved);
            }
        }
        updateText(item(SYNC_SUMMARY), summary);
    }
    void refresh() {
        wchar_t msg[512]{};
        int v[3] = {level[0], level[1], level[2]};
        bool bypass = original;
        KinoTiming next{};
        KinoGet(&bypass, &v[0], &v[1], &v[2], msg, _countof(msg), next);
        displayTiming(next);
        msg[_countof(msg)-1] = 0;
        if (!msg[0]) wcscpy_s(msg, KinoText(L"Waiting for audio",L"Ожидаю звуковую дорожку"));
        displayStatus(bypass);
        // Keep the worker message on a dedicated row, including errors.
        updateText(item(STATUS), msg);
        // The timer must never move the thumb under the user's pointer.
        HWND capture = GetCapture();
        for (int i = 0; i < 3; ++i) if (capture == item(SLIDER+i)) return;
        original = bypass;
        for (int i = 0; i < 3; ++i) level[i] = clampLevel(v[i]);
        displayMix();
    }
    void commit() {
        KinoMix(original, level[0], level[1], level[2]);
        displayMix();
    }
    void adjust(int value, bool relative) {
        if (timing.generation) KinoSetTiming(timing, value, relative);
        refresh();
    }
    bool clicked(int id) {
        switch (id) {
        case SYNC_TOGGLE:
            expanded = !expanded;
            layout();
            refresh();
            return true;
        case SYNC_MINUS: case SYNC_PLUS: case SYNC_ZERO:
            if (expanded) adjust(id == SYNC_MINUS ? -50 : id == SYNC_PLUS ? 50 : 0, id != SYNC_ZERO);
            return true;
        case AI: original = false; break;
        case ORIGINAL: original = true; break;
        case NIGHT: case SPEECH_ONLY: case RESET:
            original = false;
            level[0] = 100;
            level[1] = id == NIGHT ? 40 : id == SPEECH_ONLY ? 0 : 100;
            level[2] = id == NIGHT ? 25 : id == SPEECH_ONLY ? 0 : 100;
            break;
        default: return false;
        }
        commit();
        return true;
    }
    bool add(int id, const wchar_t* type, const wchar_t* name, DWORD style, bool strong = false) {
        HWND c = CreateWindowExW(0, type, name, WS_CHILD | WS_VISIBLE | style,
                                  0, 0, 0, 0, window, reinterpret_cast<HMENU>(INT_PTR(id)),
                                  KinoInstance(), nullptr);
        if (!c) return false;
        HFONT font = strong && bold ? bold : regular;
        SendMessageW(c, WM_SETFONT, WPARAM(font ? font : GetStockObject(DEFAULT_GUI_FONT)), FALSE);
        return true;
    }
    bool build() {
        const DWORD toggle = BS_RADIOBUTTON | BS_PUSHLIKE | WS_TABSTOP;
        const DWORD label = SS_LEFT | SS_CENTERIMAGE | SS_NOPREFIX;
        if (!add(AI, L"BUTTON", KinoText(L"AI mix",L"Включить ИИ"), toggle | WS_GROUP) ||
            !add(ORIGINAL, L"BUTTON", KinoText(L"Original",L"Оригинал"), toggle) ||
            !add(SYNC_TOGGLE, L"BUTTON", L"", WS_GROUP | WS_TABSTOP | BS_PUSHBUTTON) ||
            !add(SYNC_EARLIER, L"STATIC", KinoText(L"Earlier",L"Раньше"), label) ||
            !add(SYNC_BAR, TRACKBAR_CLASSW, KinoText(L"Sync",L"Синхронизация"),
                 WS_GROUP | WS_TABSTOP | TBS_HORZ | TBS_BOTTOM | TBS_AUTOTICKS) ||
            !add(SYNC_LATER, L"STATIC", KinoText(L"Later",L"Позже"), SS_RIGHT | SS_CENTERIMAGE) ||
            !add(SYNC_MINUS, L"BUTTON", KinoText(L"−50 ms",L"−50 мс"), WS_TABSTOP | BS_PUSHBUTTON) ||
            !add(SYNC_VALUE, L"STATIC", L"", SS_CENTER | SS_CENTERIMAGE, true) ||
            !add(SYNC_PLUS, L"BUTTON", KinoText(L"+50 ms",L"+50 мс"), WS_TABSTOP | BS_PUSHBUTTON) ||
            !add(SYNC_ZERO, L"BUTTON", L"0", WS_TABSTOP | BS_PUSHBUTTON))
            return false;
        SendDlgItemMessageW(window, SYNC_BAR, TBM_SETRANGEMIN, FALSE, -1000);
        SendDlgItemMessageW(window, SYNC_BAR, TBM_SETRANGEMAX, FALSE, 1000);
        SendDlgItemMessageW(window, SYNC_BAR, TBM_SETTICFREQ, 250, 0);
        SendDlgItemMessageW(window, SYNC_BAR, TBM_SETLINESIZE, 0, 10);
        SendDlgItemMessageW(window, SYNC_BAR, TBM_SETPAGESIZE, 0, 50);
        const wchar_t* names[] = {KinoText(L"Dialogue",L"Речь"), KinoText(L"Music",L"Музыка"), KinoText(L"Effects",L"Эффекты")};
        for (int i = 0; i < 3; ++i) {
            if (!add(LABEL+i, L"STATIC", names[i], label) ||
                !add(SLIDER+i, TRACKBAR_CLASSW, names[i], WS_GROUP | WS_TABSTOP | TBS_HORZ | TBS_BOTTOM | TBS_AUTOTICKS) ||
                !add(VALUE+i, L"STATIC", L"", SS_RIGHT | SS_CENTERIMAGE, true)) return false;
            SendDlgItemMessageW(window, SLIDER+i, TBM_SETRANGE, FALSE, MAKELPARAM(0, 200));
            SendDlgItemMessageW(window, SLIDER+i, TBM_SETTICFREQ, 25, 0);
            SendDlgItemMessageW(window, SLIDER+i, TBM_SETLINESIZE, 0, 1);
            SendDlgItemMessageW(window, SLIDER+i, TBM_SETPAGESIZE, 0, 5);
        }
        return add(LOW, L"STATIC", L"0", SS_LEFT) &&
               add(MID, L"STATIC", L"100", SS_CENTER) &&
               add(HIGH, L"STATIC", L"200 %", SS_RIGHT) &&
               add(NIGHT, L"BUTTON", KinoText(L"Night",L"Ночью"), WS_GROUP | WS_TABSTOP | BS_PUSHBUTTON) &&
               add(SPEECH_ONLY, L"BUTTON", KinoText(L"Dialogue only",L"Только речь"), WS_TABSTOP | BS_PUSHBUTTON) &&
               add(RESET, L"BUTTON", KinoText(L"Reset",L"Сбросить"), WS_TABSTOP | BS_PUSHBUTTON) &&
               add(RULE, L"STATIC", L"", SS_ETCHEDHORZ) &&
               add(SYNC_INDICATOR, L"STATIC", L"", label | SS_ENDELLIPSIS, true) &&
               add(SYNC_SUMMARY, L"STATIC", L"", SS_RIGHT | SS_CENTERIMAGE | SS_ENDELLIPSIS, true) &&
               add(STATUS, L"STATIC", L"", label | SS_ENDELLIPSIS);
    }
    void layout() {
        RECT r{};
        GetClientRect(window, &r);
        if (!ready || r.right <= 0 || r.bottom <= 0) return;
        auto x = [&r](int v){ return MulDiv(v, r.right, WIDTH); };
        auto y = [&r](int v){ return MulDiv(v, r.bottom, HEIGHT); };
        auto place = [&](int id, int l, int t, int w, int h) {
            MoveWindow(item(id), x(l), y(t), x(l+w)-x(l), y(t+h)-y(t), TRUE);
        };
        HFONT oldRegular = regular, oldBold = bold;
        auto newFont = [&y](int weight) {
            return CreateFontW(-y(15), 0, 0, 0, weight, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
                DEFAULT_PITCH | FF_DONTCARE, L"Segoe UI");
        };
        regular = newFont(FW_NORMAL);
        bold = newFont(FW_SEMIBOLD);
        for (HWND c = GetWindow(window, GW_CHILD); c; c = GetWindow(c, GW_HWNDNEXT)) {
            int id = GetDlgCtrlID(c);
            HFONT f = ((id == SYNC_INDICATOR || id == SYNC_SUMMARY || id == SYNC_VALUE || (id >= VALUE && id < VALUE+3)) && bold) ? bold : regular;
            SendMessageW(c, WM_SETFONT, WPARAM(f ? f : GetStockObject(DEFAULT_GUI_FONT)), FALSE);
        }
        if (oldRegular) DeleteObject(oldRegular);
        if (oldBold) DeleteObject(oldBold);
        place(AI, 14, 10, 126, 31);
        place(ORIGINAL, 144, 10, 110, 31);
        place(SYNC_TOGGLE, 284, 10, 182, 31);
        updateText(item(SYNC_TOGGLE), expanded ? KinoText(L"Sync  ▲",L"Синхронизация  ▲")
                                               : KinoText(L"Sync  ▼",L"Синхронизация  ▼"));
        // Property page hosts own the frame size. Reflow within that frame
        // so expansion works even in a fixed-size DirectShow property sheet.
        for (int i = 0; i < 3; ++i) {
            const int top = expanded ? 48+33*i : 56+40*i;
            place(LABEL+i, 14, top-3, 80, 30);
            place(SLIDER+i, 96, top, 306, expanded ? 32 : 34);
            place(VALUE+i, 404, top-3, 62, 30);
        }
        place(LOW, 104, 168, 50, 22);
        place(MID, 219, 168, 60, 22);
        place(HIGH, 330, 168, 64, 22);
        for (int id : {LOW, MID, HIGH}) ShowWindow(item(id), expanded ? SW_HIDE : SW_SHOWNA);
        int row = expanded ? 149 : 200;
        place(NIGHT, 14, row, 144, 30);
        place(SPEECH_ONLY, 168, row, 144, 30);
        place(RESET, 322, row, 144, 30);
        place(SYNC_EARLIER, 14, 184, 75, 27);
        place(SYNC_BAR, 88, 186, 304, 30);
        place(SYNC_LATER, 392, 184, 74, 27);
        place(SYNC_MINUS, 94, 218, 80, 28);
        place(SYNC_VALUE, 174, 218, 106, 28);
        place(SYNC_PLUS, 280, 218, 80, 28);
        place(SYNC_ZERO, 372, 218, 44, 28);
        for (int id = SYNC_BAR; id <= SYNC_ZERO; ++id)
            ShowWindow(item(id), expanded ? SW_SHOWNA : SW_HIDE);
        place(RULE, 14, expanded ? 252 : 245, 452, 2);
        place(SYNC_INDICATOR, 14, 255, 220, 20);
        place(SYNC_SUMMARY, 238, 255, 228, 20);
        place(STATUS, 14, 276, 452, 20);
        RedrawWindow(window, nullptr, nullptr, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN);
    }
    static INT_PTR CALLBACK dialog(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
        auto* self = reinterpret_cast<Page*>(GetWindowLongPtrW(h, DWLP_USER));
        if (msg == WM_INITDIALOG) {
            self = reinterpret_cast<Page*>(lp);
            SetWindowLongPtrW(h, DWLP_USER, lp);
            self->window = h;
            self->ready = self->build();
            if (self->ready) {
                self->refresh();
                SetTimer(h, POLL, 250, nullptr);
            }
            return FALSE;
        }
        if (!self) return FALSE;
        switch (msg) {
        case WM_SIZE: self->layout(); break;
        case WM_TIMER:
            if (wp == POLL && self->ready && IsWindowVisible(h)) self->refresh();
            break;
        case WM_COMMAND:
            if (self->ready && HIWORD(wp) == BN_CLICKED && self->clicked(LOWORD(wp))) return TRUE;
            break;
        case WM_HSCROLL:
            if (!self->ready || !lp) break;
            if (self->item(SYNC_BAR) == reinterpret_cast<HWND>(lp)) {
                if (LOWORD(wp) == TB_ENDTRACK) {
                    self->ignoreDrag = false;
                    self->refresh();
                } else if (self->expanded && !self->ignoreDrag) {
                    int position = int(SendMessageW(self->item(SYNC_BAR), TBM_GETPOS, 0, 0));
                    self->adjust(position, false);
                }
                return TRUE;
            }
            if (LOWORD(wp) == TB_ENDTRACK) break;
            for (int i = 0; i < 3; ++i) {
                HWND control = self->item(SLIDER+i);
                if (control == reinterpret_cast<HWND>(lp)) {
                    self->level[i] = clampLevel(int(SendMessageW(control, TBM_GETPOS, 0, 0)));
                    self->original = false;
                    self->commit();
                    return TRUE;
                }
            }
            break;
        case WM_DESTROY: KillTimer(h, POLL); self->ready = false; break;
        case WM_NCDESTROY:
            SetWindowLongPtrW(h, DWLP_USER, 0);
            self->window = nullptr;
            break;
        }
        return FALSE;
    }
    ~Page() {
        Deactivate();
        if (regular) DeleteObject(regular);
        if (bold) DeleteObject(bold);
        if (object) object->Release();
        if (site) site->Release();
    }
public:
    STDMETHODIMP QueryInterface(REFIID id, void** result) override {
        if (!result) return E_POINTER;
        *result = nullptr;
        if (id != IID_IUnknown && id != IID_IPropertyPage) return E_NOINTERFACE;
        *result = static_cast<IPropertyPage*>(this);
        AddRef();
        return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&refs); }
    STDMETHODIMP_(ULONG) Release() override {
        ULONG n = InterlockedDecrement(&refs);
        if (n == 0) delete this;
        return n;
    }
    STDMETHODIMP SetPageSite(IPropertyPageSite* value) override {
        if (value) value->AddRef();
        auto* prev = site;
        site = value;
        if (prev) prev->Release();
        return S_OK;
    }
    STDMETHODIMP SetObjects(ULONG count, IUnknown** values) override {
        if (count > 1) return E_INVALIDARG;
        if (count && (!values || !*values)) return E_POINTER;
        IUnknown* next = count ? *values : nullptr;
        if (next) next->AddRef();
        auto* prev = object;
        object = next;
        if (prev) prev->Release();
        if (ready && object) refresh();
        return S_OK;
    }
    STDMETHODIMP GetPageInfo(PROPPAGEINFO* info) override {
        if (!info) return E_POINTER;
        *info = {};
        info->cb = sizeof(*info);
        constexpr wchar_t title[] = L"CinemaMixer";
        info->pszTitle = static_cast<LPOLESTR>(CoTaskMemAlloc(sizeof(title)));
        if (!info->pszTitle) return E_OUTOFMEMORY;
        CopyMemory(info->pszTitle, title, sizeof(title));
        HDC dc = GetDC(nullptr);
        int dpi = dc ? GetDeviceCaps(dc, LOGPIXELSY) : 96;
        if (dc) ReleaseDC(nullptr, dc);
        info->size = {MulDiv(WIDTH, dpi, 96), MulDiv(HEIGHT, dpi, 96)};
        return S_OK;
    }
    STDMETHODIMP Activate(HWND parent, LPCRECT rect, BOOL) override {
        if (window) return E_UNEXPECTED;
        if (!rect || !IsWindow(parent)) return E_INVALIDARG;
        INITCOMMONCONTROLSEX controls{sizeof(controls), ICC_BAR_CLASSES};
        if (!InitCommonControlsEx(&controls)) return E_FAIL;
        struct alignas(DWORD) Template {
            DLGTEMPLATE d;
            WORD menu, cls, title;
        } t{};
        t.d.style = WS_CHILD | WS_CLIPCHILDREN | WS_CLIPSIBLINGS | DS_CONTROL;
        t.d.dwExtendedStyle = WS_EX_CONTROLPARENT;
        t.d.cx = 250;
        t.d.cy = 160;
        if (!CreateDialogIndirectParamW(KinoInstance(), &t.d, parent, dialog, LPARAM(this)) || !ready) {
            Deactivate();
            return E_FAIL;
        }
        HRESULT hr = Move(rect);
        if (FAILED(hr)) { Deactivate(); return hr; }
        layout();
        return S_OK;
    }
    STDMETHODIMP Move(LPCRECT rect) override {
        if (!rect) return E_POINTER;
        if (!window) return E_UNEXPECTED;
        return MoveWindow(window, rect->left, rect->top, rect->right-rect->left,
                          rect->bottom-rect->top, TRUE) ? S_OK : E_FAIL;
    }
    STDMETHODIMP Show(UINT cmd) override {
        if (!window) return E_UNEXPECTED;
        if (cmd != SW_HIDE && ready) refresh();
        ShowWindow(window, int(cmd));
        return S_OK;
    }
    STDMETHODIMP Deactivate() override {
        if (window && !DestroyWindow(window)) return E_FAIL;
        return S_OK;
    }
    STDMETHODIMP IsPageDirty() override { return S_FALSE; }
    STDMETHODIMP Apply() override { return S_OK; }
    STDMETHODIMP Help(LPCOLESTR) override { return E_NOTIMPL; }
    STDMETHODIMP TranslateAccelerator(MSG* msg) override {
        if (!msg) return E_POINTER;
        if (window && msg->message == WM_KEYDOWN && IsChild(window, msg->hwnd)
                && msg->wParam != VK_ESCAPE && msg->wParam != VK_RETURN
                && IsDialogMessageW(window, msg)) return S_OK;
        return S_FALSE;
    }
};
} // namespace

HRESULT CreateKinoPage(REFIID riid, void** out) {
    if (!out) return E_POINTER;
    *out = nullptr;
    auto* page = new (std::nothrow) Page;
    if (!page) return E_OUTOFMEMORY;
    HRESULT hr = page->QueryInterface(riid, out);
    page->Release();
    return hr;
}
