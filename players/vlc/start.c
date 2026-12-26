/* CinemaMixer VLC interface. One local worker is owned by one player.
   A movie name is never part of the worker command line. */
#define WIN32_LEAN_AND_MEAN
#include "vlc_abi.h"
#include <objbase.h>
#include <stdio.h>
#include <wchar.h>
#include "../location.h"

#define MAP_BYTES (4096 + 48 * 48000 * 32)
#define CM_PATH 1024
static HANDLE mapping;
static HANDLE parentStop;
static LONG *header;
static int published;

static void hex_encode(const unsigned char *src, size_t n, char *dst) {
    static const char digits[] = "0123456789abcdef";
    for(size_t i=0;i<n;i++){
        *dst++=digits[src[i]>>4];
        *dst++=digits[src[i]&15];
    }
    *dst='\0';
}

/* VLC Lua 3 uses the MSVCRT copy of environ. Keep the native environment and
   loaded CRTs in sync, also when another VLC module initialized Lua first.
   Pass the UTF-8 path as hex to avoid loss under Windows ANSI code pages. */
static int publish_ascii(const char *key, const char *value) {
    char pair[CM_PATH*8+64];
    if(sprintf_s(pair,sizeof(pair),"%s=%s",key,value)<0)return 0;
    const wchar_t *runtimes[]={L"msvcrt.dll",L"ucrtbase.dll"};
    typedef int (__cdecl *Put)(const char *);
    for(size_t i=0;i<_countof(runtimes);++i){
        HMODULE crt=GetModuleHandleW(runtimes[i]);
        if(!crt)continue;
        Put put=(Put)GetProcAddress(crt,"_putenv");
        if(put)put(pair);
    }
    return SetEnvironmentVariableA(key,*value?value:NULL)!=0;
}

static void Finish(void *unused) {
    (void)unused;
    if(parentStop){SetEvent(parentStop);CloseHandle(parentStop);parentStop=NULL;}
    if(header){InterlockedExchange(header+1,0);UnmapViewOfFile(header);header=NULL;}
    if(mapping){CloseHandle(mapping);mapping=NULL;}
    if(published){
        publish_ascii("KINO_MRX_BUS_UTF8","");
        SetEnvironmentVariableA("KINO_MRX_MAP",NULL);
        published=0;
    }
}

static int Start(void *unused) {
    if(mapping||!cm_vlc_version_ok())return -1;
    wchar_t root[CM_PATH],command[CM_PATH*2+150],bus[CM_PATH],python[CM_PATH],worker[CM_PATH];
    char token[33],map[64],event[64],utf8[CM_PATH*4],encoded[CM_PATH*8+1],lang[16]={0};
    GUID id;
    if(FAILED(CoCreateGuid(&id)))return -1;
    hex_encode((const unsigned char*)&id,sizeof(id),token);
    if(!cm_runtime(root,_countof(root)))return -1;
    swprintf_s(python,_countof(python),L"%ls\\pythonw.exe",root);
    swprintf_s(worker,_countof(worker),L"%ls\\worker.py",root);
    if(GetFileAttributesW(python)==INVALID_FILE_ATTRIBUTES||
       GetFileAttributesW(worker)==INVALID_FILE_ATTRIBUTES)return -1;
    swprintf_s(bus,_countof(bus),L"%ls\\mix-%hs",root,token);
    int len=WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,bus,-1,utf8,sizeof(utf8),NULL,NULL);
    if(len<=0)return -1;
    hex_encode((const unsigned char*)utf8,(size_t)len-1,encoded);
    swprintf_s(command,_countof(command),L"\"%ls\" -I -B \"%ls\" %lu %hs",
               python,worker,GetCurrentProcessId(),token);
    sprintf_s(map,sizeof(map),"Local\\KinoMRX_%s",token);
    sprintf_s(event,sizeof(event),"Local\\KinoStop_%s",token);
    mapping=CreateFileMappingA(INVALID_HANDLE_VALUE,NULL,PAGE_READWRITE,0,MAP_BYTES,map);
    if(!mapping)return -1;
    if(GetLastError()==ERROR_ALREADY_EXISTS){Finish(unused);return -1;}
    header=MapViewOfFile(mapping,FILE_MAP_ALL_ACCESS,0,0,MAP_BYTES);
    parentStop=CreateEventA(NULL,TRUE,FALSE,event);
    if(!header||!parentStop){Finish(unused);return -1;}
    header[0]=0x4B4D5258;header[9]=-1;

    const char *ui="en";
    if(GetEnvironmentVariableA("CINEMAMIXER_LANG",lang,sizeof(lang))==2){
        if(!_stricmp(lang,"en"))ui="en";
        if(!_stricmp(lang,"ru"))ui="ru";
    }
    published=1;
    if(!publish_ascii("CINEMAMIXER_LANG",ui)||
       !publish_ascii("KINO_MRX_BUS_UTF8",encoded)||
       !SetEnvironmentVariableA("KINO_MRX_MAP",map)){
        Finish(unused);return -1;
    }
    STARTUPINFOW si={0};si.cb=sizeof(si);
    PROCESS_INFORMATION pi={0};
    if(!CreateProcessW(python,command,NULL,NULL,FALSE,CREATE_NO_WINDOW|BELOW_NORMAL_PRIORITY_CLASS,
                       NULL,root,&si,&pi)){Finish(unused);return -1;}
    CloseHandle(pi.hThread);CloseHandle(pi.hProcess);
    return 0;
}
__declspec(dllexport) int vlc_entry__3_0_0f(Setter set,void *data) {
    void *mod=NULL;
    if(set(data,NULL,0,&mod)||set(data,mod,0x107,"kinostart")||set(data,mod,0x108,"CinemaMixer")||
       set(data,mod,0x109,"CinemaMixer local audio processor")||set(data,mod,0x102,"interface")||
       set(data,mod,0x103,0)||set(data,mod,0x104,"Start",Start)||set(data,mod,0x105,"Finish",Finish))return -1;
    return 0;
}
__declspec(dllexport) const char *vlc_entry_license__3_0_0f(void){return "MIT";}
__declspec(dllexport) const char *vlc_entry_copyright__3_0_0f(void){return "CinemaMixer contributors";}
