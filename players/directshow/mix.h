#pragma once
#include <stdint.h>
#include <math.h>
typedef struct {
    void* next; float* pcm; unsigned size;
    void *base; unsigned capacity,flags,n;
    int64_t pts,dts,duration;
} Block;
#include "../sync.h"
