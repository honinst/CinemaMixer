/* Optional compile-only check with official VLC 3.0.24 MinGW headers.
   For each matching Win32/Win64 toolchain:
       gcc -std=gnu11 -I<path-to-sdk>/include/vlc/plugins -c sdk_check.c
   The normal MSVC build doesn't need the SDK. */
#include <vlc_common.h>
#include <vlc_block.h>
#include <vlc_filter.h>
#include <vlc_plugin.h>
#include "vlc_abi.h"

_Static_assert(offsetof(filter_t, p_sys) == CM_SYSTEM, "state");
_Static_assert(offsetof(filter_t, fmt_in.audio) == CM_IN, "input format");
_Static_assert(offsetof(filter_t, fmt_out.audio) == CM_OUT, "output format");
_Static_assert(offsetof(filter_t, pf_audio_filter) == CM_PROCESS, "audio callback");
_Static_assert(sizeof(audio_format_t) == 36, "audio format size");
_Static_assert(offsetof(audio_format_t, i_channels) == 32, "channel count");
_Static_assert(offsetof(block_t, p_buffer) == offsetof(Block, pcm), "sample pointer");
_Static_assert(offsetof(block_t, i_buffer) == offsetof(Block, size), "sample size");
_Static_assert(offsetof(block_t, i_nb_samples) == CM_SAMPLES, "sample count");
_Static_assert(VLC_MODULE_CREATE == 0 && VLC_MODULE_CAPABILITY == 0x102 &&
               VLC_MODULE_SCORE == 0x103 && VLC_MODULE_CB_OPEN == 0x104 &&
               VLC_MODULE_CB_CLOSE == 0x105 && VLC_MODULE_NAME == 0x107 &&
               VLC_MODULE_SHORTNAME == 0x108 && VLC_MODULE_DESCRIPTION == 0x109,
               "plugin descriptor API");
