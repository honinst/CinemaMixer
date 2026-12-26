/* Optional connection from a player profile to the current user's runtime.
   The plug-in folder contains only a 20-digit installation ID, never an
   arbitrary executable path. A shared profile must match the selected EXE. */
#pragma once
#include <windows.h>
#include <wchar.h>

#ifdef __cplusplus
extern "C" IMAGE_DOS_HEADER __ImageBase;
#else
extern IMAGE_DOS_HEADER __ImageBase;
#endif

static int cm_small_file(const wchar_t *name, void *data, DWORD length) {
    HANDLE f = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (f == INVALID_HANDLE_VALUE) return 0;
    DWORD n = 0;
    int ok = GetFileSize(f, NULL) == length && ReadFile(f, data, length, &n, NULL) && n == length;
    CloseHandle(f);
    return ok;
}
static int cm_runtime(wchar_t *root, DWORD capacity) {
    wchar_t host[2048], local[2048], other[2048], *slash;
    DWORD n = GetModuleFileNameW(NULL, host, 2048);
    if (!n || n >= 2048 || n + 90 >= capacity) return 0;
    DWORD k = GetModuleFileNameW((HMODULE)&__ImageBase, local, 2048);
    if (!k || k > 2000 || !(slash = wcsrchr(local, L'\\'))) return 0;
#ifdef CM_MPV_PLUGIN
    /* mpv tries every file in scripts, including unknown extensions. */
    *slash = 0;
    if (!(slash = wcsrchr(local,L'\\'))) return 0;
#endif
    wcscpy_s(slash+1, 2048-(slash+1-local), L"cinemamixer.id");
    if (GetFileAttributesW(local) == INVALID_FILE_ATTRIBUTES) {
        /* Separate portable copies store the runtime beside the player. */
        if (!(slash = wcsrchr(host,L'\\'))) return 0;
        *slash = 0;
        return swprintf_s(root, capacity, L"%ls\\KinoMRX",host) > 0;
    }
    char key[21] = {0};
    if (!cm_small_file(local,key,20)) return 0;
    for (int i=0;i<20;++i)
        if (!((key[i]>='0' && key[i]<='9') || (key[i]>='a' && key[i]<='f'))) return 0;
    k = GetEnvironmentVariableW(L"LOCALAPPDATA",local,2048);
    if (k<3 || k+145>=capacity || k>1900 || local[1]!=L':') return 0;
    if (swprintf_s(root,capacity,L"%ls\\CinemaMixer\\integrations\\%hs\\KinoMRX",local,key)<0) return 0;
    if (swprintf_s(local,2048,L"%ls\\player.path",root)<0) return 0;
    if (!cm_small_file(local,other,n*(DWORD)sizeof(wchar_t))) return 0;
    other[n] = 0;
    return !_wcsicmp(other, host);
}
