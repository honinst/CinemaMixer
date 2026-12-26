#pragma once
// Narrow, binary-only declarations for the public libmpv 2.x client and
// stream_cb interfaces used here. mpv's C-plugin loader assigns the exported
// pfn_* variables before entering mpv_open_cplugin, including on Windows.
// Upstream API references (MIT):
// https://github.com/mpv-player/mpv/blob/master/include/mpv/client.h
// https://github.com/mpv-player/mpv/blob/master/include/mpv/stream_cb.h
#include <cstdint>

struct mpv_handle;
struct ClientMessage { int count; const char **args; };
struct Event { int type; int error; uint64_t userdata; void* data; };
struct StreamCallbacks {
    void *cookie;
    int64_t (*read)(void*,char*,uint64_t);
    int64_t (*seek)(void*,int64_t);
    int64_t (*size)(void*);
    void (*close)(void*);
    void (*cancel)(void*);
};
using OpenStream=int (*)(void*,char*,StreamCallbacks*);
enum : int {
    kShutdown=1, kBegin=6, kEnd=7, kLoaded=8, kMessage=16,
    kSeek=20, kRestart=21, kFlag=3, kInt64=4, kDouble=5
};
extern "C" {
    __declspec(dllexport) unsigned long (*pfn_mpv_client_api_version)()=nullptr;
    __declspec(dllexport) int (*pfn_mpv_stream_cb_add_ro)(mpv_handle*,const char*,void*,OpenStream)=nullptr;
    __declspec(dllexport) int (*pfn_mpv_get_property)(mpv_handle*,const char*,int,void*)=nullptr;
    __declspec(dllexport) char* (*pfn_mpv_get_property_string)(mpv_handle*,const char*)=nullptr;
    __declspec(dllexport) void (*pfn_mpv_free)(void*)=nullptr;
    __declspec(dllexport) int (*pfn_mpv_command)(mpv_handle*,const char**)=nullptr;
    __declspec(dllexport) Event* (*pfn_mpv_wait_event)(mpv_handle*,double)=nullptr;
}
