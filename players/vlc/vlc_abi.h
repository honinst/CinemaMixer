#pragma once
/* Only public fields used by the CinemaMixer plug-ins.
   ABI reference: https://github.com/videolan/vlc/tree/3.0.24/include
   Check against VLC's headers with sdk_check.c before changing supported builds.
   The DLLs use the native Windows calling convention for their architecture. */
#include <windows.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

typedef struct {
    void *next;
    float *pcm;
    size_t size;
    void *base;
    size_t capacity;
    uint32_t flags, n;
} Block;

#ifdef _WIN64
enum { CM_SYSTEM = 48, CM_IN = 112, CM_OUT = 376, CM_PROCESS = 608, CM_SAMPLES = 44 };
#else
enum { CM_SYSTEM = 28, CM_IN = 72, CM_OUT = 304, CM_PROCESS = 508, CM_SAMPLES = 24 };
#endif

typedef struct Filter {
    unsigned char opaque1[CM_SYSTEM];
    void *state;
    unsigned char opaque2[CM_IN - CM_SYSTEM - sizeof(void*)];
    uint32_t in[9];
    unsigned char opaque3[CM_OUT - CM_IN - 36];
    uint32_t out[9];
    unsigned char opaque4[CM_PROCESS - CM_OUT - 36];
    Block *(*process)(struct Filter *, Block *);
} Filter;

_Static_assert(offsetof(Filter,state)==CM_SYSTEM, "filter_t.p_sys");
_Static_assert(offsetof(Filter,in)==CM_IN, "filter_t.fmt_in.audio");
_Static_assert(offsetof(Filter,out)==CM_OUT, "filter_t.fmt_out.audio");
_Static_assert(offsetof(Filter,process)==CM_PROCESS, "filter_t.pf_audio_filter");
_Static_assert(offsetof(Block,n)==CM_SAMPLES, "block_t.i_nb_samples");

static inline int cm_vlc_version_ok(void) {
    HMODULE lib=GetModuleHandleW(L"libvlc.dll");
    if(!lib)return 0;
    typedef const char *(__cdecl *Version)(void);
    Version version=(Version)GetProcAddress(lib,"libvlc_get_version");
    const char *v=version ? version() : NULL;
    return v && strncmp(v,"3.0.24",6)==0 && (v[6]==' '||v[6]=='\0');
}

typedef int (*Setter)(void*, void*, int, ...);
