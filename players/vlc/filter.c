/* CinemaMixer audio filter for VLC 3.0.24 on Windows x86 / x64.
 * No waits, computation of the neural network, or disk I/O on the playback thread. */
#include "vlc_abi.h"
#include <math.h>
#include <stdlib.h>
#include "../sync.h"
_Static_assert(sizeof(Shared)==4096+48*48000*32,"Shared PCM layout changed");
static Block* ProcessVLC(Filter* f,Block* b){
    return Process((State*)f->state,b);
}
static int Open(Filter* f){
    if(!cm_vlc_version_ok())return -1;
    char name[160];
    DWORD n=GetEnvironmentVariableA("KINO_MRX_MAP",name,sizeof(name));
    if(!n||n>=sizeof(name))return -1;
    void (*format)(void*)=(void*)GetProcAddress(GetModuleHandleA("libvlccore.dll"),"aout_FormatPrepare");
    if(!format)return -1;
    HANDLE map=OpenFileMappingA(FILE_MAP_ALL_ACCESS,FALSE,name);
    if(!map)return -1;
    Shared *s=(Shared*)MapViewOfFile(map,FILE_MAP_ALL_ACCESS,0,0,sizeof(Shared));CloseHandle(map);
    if(!s)return -1;
    if(s->h[SIGNATURE]!=MAGIC){UnmapViewOfFile(s);return -1;}
    State* st=(State*)calloc(1,sizeof(State));
    if(!st){UnmapViewOfFile(s);return -1;}
    st->s=s;st->level=1;st->next=-1;st->gain[0]=1;
    s->h[TRACK_CH]=(LONG)(f->in[8]&255);
    f->in[0]=0x6c323366u; f->in[1]=48000; f->in[2]=6; f->in[3]=0;
    format(f->in);
    memcpy(f->out,f->in,sizeof(f->in));
    f->state=st;f->process=ProcessVLC;s->h[OPENED]++;
    return 0;
}
static void Close(Filter* f){
    State*st=(State*)f->state;
    UnmapViewOfFile(st->s);
    free(st);
}
__declspec(dllexport) int vlc_entry__3_0_0f(Setter set,void* data) {
    void* mod=NULL;
    if(set(data,NULL,0,&mod)||set(data,mod,0x107,"kinomrx")||set(data,mod,0x108,"CinemaMixer")||
       set(data,mod,0x109,"CinemaMixer dialogue, music, effects")||set(data,mod,0x102,"audio filter")||
       set(data,mod,0x103,0)||set(data,mod,0x104,"Open",Open)||set(data,mod,0x105,"Close",Close))return -1;
    return 0;
}
__declspec(dllexport) const char *vlc_entry_license__3_0_0f(void){return "MIT";}
__declspec(dllexport) const char *vlc_entry_copyright__3_0_0f(void){return "CinemaMixer contributors";}
