// Standalone host for the existing property page when the player hides it.
// Only local CinemaMixer session markers in the adjacent KinoMRX folder are used.
#include "api.h"
#include <cstdio>
#include <string>
#include <cwchar>
#include <cstdlib>
#include <cwctype>
#include <commctrl.h>
#include <shellapi.h>
#pragma comment(lib, "shell32.lib")

static std::wstring directory;
static bool testing = false;
static std::wstring current, selected;
static ULONGLONG session = 0;
static ULONGLONG lastSearch = 0;
HINSTANCE KinoInstance() { return GetModuleHandleW(nullptr); }

static std::wstring latestSession() {
    WIN32_FIND_DATAW f{};
    HANDLE it = FindFirstFileW((directory + (testing ? L"test-*.txt" : L"active-*.txt")).c_str(), &f);
    if (it == INVALID_HANDLE_VALUE) return {};
    FILETIME last{};
    std::wstring found;
    do {
        if (f.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) continue;
        if (f.nFileSizeHigh || f.nFileSizeLow != 32 || CompareFileTime(&f.ftLastWriteTime, &last) < 0) continue;
        FILE *file = nullptr;
        if (_wfopen_s(&file, (directory + f.cFileName).c_str(), L"rb") != 0 || !file) continue;
        char raw[32];
        size_t n = fread(raw, 1, sizeof(raw), file);
        fclose(file);
        if (n != sizeof(raw)) continue;
        std::wstring name = L"Local\\KinoMRX_";
        for (char c : raw) {
            if ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')) name += wchar_t(c);
            else { name.clear(); break; }
        }
        if (name.empty() || (!selected.empty() && selected != name)) continue;
        HANDLE map = OpenFileMappingW(FILE_MAP_READ, FALSE, name.c_str());
        if (!map) continue;
        CloseHandle(map);
        last = f.ftLastWriteTime;
        found = name;
    } while (FindNextFileW(it, &f));
    FindClose(it);
    return found;
}

struct Header {
    LONG* h = nullptr;
    explicit Header(bool validate = false) {
        const auto now = GetTickCount64();
        if (validate || current.empty() || now - lastSearch >= 500) {
            auto latest = latestSession();
            if (latest != current) ++session;
            current = latest;
            lastSearch = now;
        }
        if (current.empty()) return;
        HANDLE map = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, current.c_str());
        if (!map) { current.clear(); return; }
        h = static_cast<LONG*>(MapViewOfFile(map, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, 1024));
        CloseHandle(map);
        if (h && h[0] != 0x4B4D5258) { UnmapViewOfFile(h); h = nullptr; }
    }
    ~Header() { if (h) UnmapViewOfFile(h); }
};

void KinoMix(bool original, int speech, int music, int effects) {
    Header link;
    if (!link.h) return;
    InterlockedExchange(link.h+33, speech);
    InterlockedExchange(link.h+34, music);
    InterlockedExchange(link.h+35, effects);
    InterlockedExchange(link.h+32, original ? 0 : 1);
}
bool KinoSetTiming(const KinoTiming& visible, int value, bool relative) {
    Header link(true);
    return KinoSendTiming(link.h, session, visible, value, relative);
}
void KinoGet(bool* original, int* speech, int* music, int* effects, wchar_t* msg, int cap, KinoTiming& timing) {
    timing = {};
    Header link;
    if (!link.h) {
        wcsncpy_s(msg, cap, KinoText(L"Start a local movie in this player",L"Запустите фильм в плеере"), _TRUNCATE);
        return;
    }
    *original = KinoRead(link.h+32) == 0;
    *speech = KinoRead(link.h+33); *music = KinoRead(link.h+34); *effects = KinoRead(link.h+35);
    timing = KinoReadTiming(link.h, session);
    wcsncpy_s(msg, cap, reinterpret_cast<const wchar_t*>(link.h + 128), 121);
}

static LRESULT CALLBACK host(HWND w, UINT message, WPARAM a, LPARAM b) {
    if (message == WM_CLOSE) { PostQuitMessage(0); return 0; }
    return DefWindowProcW(w, message, a, b);
}

static bool arguments(bool& expand) {
    int argc = 0;
    auto args = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!args) return false;
    int i = 1;
    testing = i < argc && !wcscmp(args[i], L"--selftest");
    if (testing) ++i;
    expand = i < argc && !wcscmp(args[i], L"--sync");
    if (expand) ++i;
    if (expand && i < argc) {
        std::wstring token(args[i++]);
        if (token.size() != 32 || token.find_first_not_of(L"0123456789abcdef") != std::wstring::npos) {
            LocalFree(args);
            return false;
        }
        selected = L"Local\\KinoMRX_" + token;
    }
    LocalFree(args);
    return i == argc;
}

// --selftest only connects to test-*.txt fixtures and never shows a window.
static int selfTest(HWND dialog, bool expanded) {
    auto control = [dialog](int id) { return GetDlgItem(dialog, id); };
    auto click = [&](int id) { SendMessageW(control(id), BM_CLICK, 0, 0); };
    auto position = [&]() { return int(SendMessageW(control(SYNC_BAR), TBM_GETPOS, 0, 0)); };
    auto visible = [&]() { return (GetWindowLongPtrW(control(SYNC_BAR), GWL_STYLE) & WS_VISIBLE) != 0; };
    if (!control(4104) || !control(SYNC_TOGGLE) || !control(SYNC_BAR)) return 7;
    if (visible() != expanded) return 8;
    Header link(true);
    if (!link.h) return 9;
    auto h = link.h;
    auto fits = [&](int id) {
        HWND target = control(id);
        RECT box{};
        GetClientRect(target, &box);
        HDC dc = GetDC(target);
        HGDIOBJ old = SelectObject(dc, reinterpret_cast<HFONT>(SendMessageW(target, WM_GETFONT, 0, 0)));
        wchar_t text[256]{};
        int length = GetWindowTextW(target, text, _countof(text));
        SIZE size{};
        GetTextExtentPoint32W(dc, text, length, &size);
        SelectObject(dc, old);
        ReleaseDC(target, dc);
        return size.cx <= box.right && size.cy <= box.bottom;
    };
    if (!fits(SYNC_INDICATOR) || !fits(SYNC_SUMMARY)) return 20;
    if (!GetWindowTextLengthW(control(SYNC_INDICATOR))) return 21;
    if (h[43] && h[41] && !GetWindowTextLengthW(control(SYNC_SUMMARY))) return 22;
    if (h[128] && !GetWindowTextLengthW(control(4106))) return 23;
    for (int i = 0; i < 3; ++i) {
        if (SendMessageW(control(4300+i), TBM_GETPOS, 0, 0) != h[33+i]) return 10;
    }
    click(4104);
    if (!expanded) click(SYNC_TOGGLE);
    if (!visible()) return 11;
    KinoTiming before = KinoReadTiming(h, session);
    if (!before.generation) {
        if (IsWindowEnabled(control(SYNC_BAR)) || IsWindowEnabled(control(SYNC_ZERO))) return 12;
        return 0;
    }
    if (!IsWindowEnabled(control(SYNC_BAR)) || position() != before.milliseconds) return 13;
    click(SYNC_ZERO);
    for (int i = 0; i < 22; ++i) click(SYNC_PLUS);
    if (position() != 1000) return 14;
    if (!fits(SYNC_VALUE) || !fits(SYNC_SUMMARY)) return 24;
    for (int i = 0; i < 42; ++i) click(SYNC_MINUS);
    if (position() != -1000) return 15;
    click(SYNC_ZERO);
    if (position() != 0) return 16;
    HWND bar = control(SYNC_BAR);
    SendMessageW(bar, TBM_SETPOS, TRUE, -267);
    SendMessageW(dialog, WM_HSCROLL, MAKEWPARAM(TB_THUMBTRACK, -267), LPARAM(bar));
    SendMessageW(dialog, WM_HSCROLL, MAKEWPARAM(TB_ENDTRACK, 0), LPARAM(bar));
    if (position() != -270) return 17;
    click(SYNC_PLUS);
    click(SYNC_TOGGLE);
    if (visible()) return 18;
    if (!fits(SYNC_SUMMARY) || !GetWindowTextLengthW(control(SYNC_SUMMARY))) return 25;
    return h[42] == ((before.generation << 16) | (-220 & 65535)) ? 0 : 19;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR, int show) {
    bool expand = false;
    if (!arguments(expand)) return 1;
    wchar_t path[32768]{};
    const auto n = GetModuleFileNameW(nullptr, path, _countof(path));
    if (!n || n >= _countof(path)) return 2;
    directory = std::wstring(path);
    directory.resize(directory.find_last_of(L"\\/") + 1);
    directory += L"KinoMRX\\";
    SetProcessDPIAware();
    WNDCLASSW wc{};
    wc.lpfnWndProc = host;
    wc.lpszClassName = L"CinemaMixerControls";
    wc.hInstance = instance;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_3DFACE + 1);
    if (!RegisterClassW(&wc)) return 3;
    IPropertyPage* page = nullptr;
    if (FAILED(CreateKinoPage(IID_IPropertyPage, reinterpret_cast<void**>(&page)))) return 4;
    PROPPAGEINFO info{};
    if (FAILED(page->GetPageInfo(&info))) { page->Release(); return 5; }
    CoTaskMemFree(info.pszTitle);
    RECT rect{0,0,info.size.cx,info.size.cy}, frame = rect;
    const DWORD style = WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_CLIPCHILDREN;
    AdjustWindowRectEx(&frame, style, FALSE, WS_EX_CONTROLPARENT);
    HWND window = CreateWindowExW(WS_EX_CONTROLPARENT, wc.lpszClassName, L"CinemaMixer", style,
        CW_USEDEFAULT, CW_USEDEFAULT, frame.right-frame.left, frame.bottom-frame.top,
        nullptr, nullptr, instance, nullptr);
    if (!window || FAILED(page->Activate(window, &rect, FALSE))) { page->Release(); return 6; }
    page->Show(SW_SHOW);
    int exit = 0;
    HWND dialog = GetWindow(window, GW_CHILD);
    if (expand) SendMessageW(GetDlgItem(dialog, SYNC_TOGGLE), BM_CLICK, 0, 0);
    if (testing) {
        exit = selfTest(dialog, expand);
    } else {
        ShowWindow(window, show);
        MSG message{};
        while (GetMessageW(&message, nullptr, 0, 0) > 0) {
            if (page->TranslateAccelerator(&message) == S_OK) continue;
            if (message.message == WM_KEYDOWN && message.wParam == VK_ESCAPE) break;
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
    }
    page->Deactivate();
    page->Release();
    DestroyWindow(window);
    return exit;
}
