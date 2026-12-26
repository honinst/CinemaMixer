#pragma once
/* Common PCM matcher and time-shifted mixer, shared by VLC and DirectShow.
 * The incoming block is always the unshifted reference. Changing the user
 * offset must not move the acquisition cursor, even during a crossfade. */
#include <stdint.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#define N 48000
#define SLOTS 48
#define MAGIC 0x4B4D5258
/* Header DWORDs. Atomic publication: slot has value k+1 only after payload k is complete. */
enum {SIGNATURE,ENABLE,SPEECH,MUSIC,FX,HINT,OPENED,BLOCKS,LOCKED,POS,SCORE,LIVE,RELOCKS,TRACK_CH,ERR,
      PEAK_IN,PEAK_OUT,GAIN,OVERRUN,ACTIVE,TOUCH, TICK, SLOT=64};
typedef struct {float lr[8];} Frame;
typedef struct {volatile LONG h[1024]; Frame data[SLOTS][N];} Shared;
typedef struct {Shared *s; int next; float level; float gain[4]; unsigned last_search; int epoch;
    int offset, old_offset, fade, mixing;} State;
static float minf(float a,float b){return a<b?a:b;}
static float maxf(float a,float b){return a>b?a:b;}
static int valid(Shared* s,int pos,int len) {
    if(pos<0 || len<=0 || pos>0x7fffffff-len)return 0;
    int a=pos/N,b=(pos+len-1)/N;
    if(b-a>=SLOTS)return 0;
    for(int j=a;j<=b;++j)if(s->h[SLOT+j%SLOTS]!=j+1)return 0;
    return 1;
}
static Frame* frame(Shared* s,int p) {return s->data[(p/N)%SLOTS]+p%N;}

/* Select mid or side for this block. This also works with anti-phase stereo.
 * Remove the DC component so two unrelated constant signals cannot lock. */
typedef struct { int side, n; const float *x; double sum, energy; } Query;
static float mono(const float* x,int side) { return x[0]+side*x[1]; }
static Query analyse(const float* x,int n) {
    Query q={1,n,x,0,0};
    double sum[2]={0},sq[2]={0};
    for(int i=0;i<n;++i){
        double a=mono(x+2*i,1), b=mono(x+2*i,-1);
        sum[0]+=a;sum[1]+=b;sq[0]+=a*a;sq[1]+=b*b;
    }
    double mid=sq[0]-sum[0]*sum[0]/n,side=sq[1]-sum[1]*sum[1]/n;
    if(side>mid*4.)q.side=-1;
    q.sum=sum[q.side<0];
    q.energy=q.side<0?side:mid;
    return q;
}
static float similarity(Shared *s,const Query* q,int p,float* gain) {
    if(!valid(s,p,q->n) || q->energy<1.e-13)return -1.f;
    double xy=0, yy=0, y=0;
    for(int i=0;i<q->n;++i){
        float a=mono(q->x+2*i,q->side), b=mono(frame(s,p+i)->lr,q->side);
        xy+=a*b; yy+=b*b; y+=b;
    }
    yy-=y*y/q->n;
    xy-=q->sum*y/q->n;
    if(yy<1.e-13 || xy<=0)return 0.f;
    *gain=(float)sqrt(q->energy/yy);
    return (float)(xy/sqrt(q->energy*yy));
}
static int local_peak(Shared* s,const Query* query,int center,int radius,float* best,float* gain){
    int result=-1;
    for(int j=0;j<=2*radius;++j){
        int d=j%2?-(j+1)/2:j/2;
        float level=1.f;
        float v=similarity(s,query,center+d,&level);
        if(v>*best){
            *best=v; *gain=level;result=center+d;
            if(v>=.99999f)break;
        }
    }
    return result;
}

/* Find a sample even if the block straddles two decoded seconds. The fast
 * pass probes a 1 ms grid. For broadband or non-grid signals use a second
 * sample-resolution pass with sparse peak landmarks, then verify the FULL
 * block. No heap allocation, mutex, file access or model on this thread. */
static int find_match(Shared* s,const Query* q,float* quality,float* level){
    const int order[]={0,1,-1,2,-2,3};
    if(q->n<64 || q->energy<1.e-13)return -1;
    int hint=s->h[HINT];
    if(hint<0 || hint>43000*N)return -1;
    enum {COUNT=16};
    int ix[COUNT];
    float peaks[COUNT], energy=0;
    for(int j=0;j<COUNT;j++){
        int from=j*q->n/COUNT,end=(j+1)*q->n/COUNT;
        ix[j]=from;peaks[j]=0;
        for(int i=from;i<end;++i){
            float v=mono(q->x+i*2,q->side);
            if(fabsf(v)>fabsf(peaks[j])){peaks[j]=v; ix[j]=i;}
        }
        energy+=peaks[j]*peaks[j];
    }
    int pivot=0;
    for(int j=1;j<COUNT;++j)if(fabsf(peaks[j])>fabsf(peaks[pivot]))pivot=j;
    for(int pass=0;pass<2;pass++){
        int step=pass?1:48;
        for(int t=0;t<6;t++){
            int k=hint/N+order[t];
            if(k<0 || k>43002 || s->h[SLOT+k%SLOTS]!=k+1)continue;
            int end=valid(s,k*N+N,1)?N-1:N-q->n;
            float best=energy*(pass?.68f:.42f);
            int candidate=-1;
            Frame *slot=s->data[k%SLOTS];
            for(int m=0;m<=end;m+=step){
                int edge=m+q->n>N;
                float mark=mono(edge?frame(s,k*N+m+ix[pivot])->lr:slot[m+ix[pivot]].lr,q->side);
                if(mark*peaks[pivot]<=0.f || fabsf(mark)<fabsf(peaks[pivot])*.12f)continue;
                float yy=1.e-28f, xy=0.f;
                for(int j=0;j<COUNT;j++){
                    const float *v=edge?frame(s,k*N+m+ix[j])->lr:slot[m+ix[j]].lr;
                    float y=mono(v,q->side);
                    xy+=y*peaks[j]; yy+=y*y;
                }
                if(xy<=0 || xy*xy<best*yy)continue;
                float score=xy*xy/yy;
                int pos=k*N+m;
                if(candidate<0 || score>best+energy*1.e-6f ||
                    (score>=best && abs(pos-hint)<abs(candidate-hint))){
                    best=score;candidate=pos;
                }
            }
            if(candidate<0)continue;
            float value=0;
            int result=local_peak(s,q,candidate,pass?1:48,&value,level);
            if(result>=0 && value>=.925f && valid(s,result,q->n)){
                *quality=value;
                return result;
            }
        }
    }
    return -1;
}
static float soft(float x){
    float a=fabsf(x);
    if(a<=.88f)return x;
    a=.88f+(a-.88f)/(1.f+(a-.88f)/.119f);
    return x<0?-a:a;
}

enum { CM_OFFSET=41, CM_EPOCH=44, CM_RENDERED=45, CM_LOCK=46, CM_DRIFT=47, CM_LENGTH=48, CM_FADE=720 };
static int range_ready(Shared* s,int start,int n){
    int end=start+n, duration=s->h[CM_LENGTH];
    if(start<0)start=0;
    if(duration>0 && end>duration)end=duration;
    return end<=start || valid(s,start,end-start);
}
static float shifted_sample(Shared* s,int p,int offset,int channel,float orig,const float* gains,float scale){
    int loc=p-offset*48;
    if(loc<0 || (s->h[CM_LENGTH]>0 && loc>=s->h[CM_LENGTH]))return 0.f;
    const float *v=frame(s,loc)->lr+channel;
    /* With nonzero delay the common part must shift too. Otherwise the
     * unshifted original leaks back into dialogue as an audible echo. */
    return gains[0]*(offset?v[0]*scale:orig)+gains[1]*v[2]+gains[2]*v[4]+gains[3]*v[6];
}
static void release_match(State *st,int lock) {
    volatile LONG* h=st->s->h;
    h[ACTIVE]=0;h[CM_LOCK]=lock;h[CM_RENDERED]=0;
    st->mixing=0;st->fade=0;st->gain[0]=1.f;
    st->gain[1]=st->gain[2]=st->gain[3]=0.f;
}
static Block* Process(State* st,Block* b) {
    Shared*s=st->s;
    if(!b || !b->pcm || !b->n || b->n>16384 || b->size<b->n*8){s->h[ERR]++;return b;}
    int n=(int)b->n;
    volatile LONG *h=s->h;
    float *x=b->pcm;
    DWORD now=GetTickCount();
    if(++h[BLOCKS]==1)h[22]=(LONG)now;
    h[TICK]=(LONG)now;
    if(st->epoch!=h[CM_EPOCH] || st->next<0){
        if(st->epoch!=h[CM_EPOCH])st->last_search=0;
        st->epoch=h[CM_EPOCH];st->next=-1;release_match(st,0);
    }
    if(!h[ENABLE] || !h[TOUCH] || (DWORD)(now-(DWORD)h[TOUCH])>5000){
        st->next=-1;st->last_search=0;h[POS]=-1;h[SCORE]=0;
        release_match(st,h[ENABLE]?2:3);
        return b;
    }
    int p=st->next;
    if(p>=0 && abs(p-h[HINT])>4*N)p=-1;
    Query query=analyse(x,n);
    float amp=1.f,q=0.f;
    int quiet=query.energy<1.e-13;
    h[CM_DRIFT]=0;
    if(p>=0 && !quiet){
        q=similarity(s,&query,p,&amp);
        /* A small, real timing slip should not require a multi-second scan. */
        if(q<.9995f && n>=64 && valid(s,p,n)){
            float best=q, g=amp;
            int adj=local_peak(s,&query,p,q>.8f?3:16,&best,&g);
            if(adj>=0 && best>.94f && best>q+.0001f){
                h[CM_DRIFT]=adj-p;p=adj;q=best;amp=g;
            }
        }
        if(q<.70f)p=-1;
    }
    if(p<0 && !quiet && (!st->last_search || now-st->last_search>=70 || st->next>=0)){
        st->last_search=now;
        p=find_match(s,&query,&q,&amp);
        if(p>=0){
            h[RELOCKS]++;
            st->level=minf(1.6f,maxf(.45f,amp));
            if(st->next<0 || abs(p-st->next)>N/10)release_match(st,0);
        }
    }
    if(p<0 || !valid(s,p,n) || st->epoch!=h[CM_EPOCH]){
        st->next=-1; h[POS]=-1; h[SCORE]=0;
        release_match(st,valid(s,h[HINT],1)?0:2);
        return b;
    }
    if(!quiet && q>.72f)st->level+=.04f*(minf(1.6f,maxf(.45f,amp))-st->level);
    st->next=p+n;
    h[LOCKED]++; h[POS]=p+n; h[SCORE]=quiet?0:(LONG)(q*1000);
    h[GAIN]=(LONG)(st->level*1000);
    int offset=h[CM_OFFSET];
    if(offset < -1000 || offset > 1000)offset=0;
    /* Never read partial or aliased blocks. Keep matching the original
     * reference while the extra lead-in or look-ahead is being filled. */
    if(!range_ready(s,p-48*offset,n)){
        release_match(st,2);return b;
    }
    if(!st->mixing){
        st->offset=offset;st->old_offset=0;st->fade=offset?CM_FADE:0;st->mixing=1;
    }else if(!st->fade && offset!=st->offset){
        st->old_offset=st->offset;st->offset=offset;st->fade=CM_FADE;
    }
    if(!range_ready(s,p-48*st->offset,n)){release_match(st,2);return b;}
    if(st->fade && !range_ready(s,p-48*st->old_offset,n))st->fade=0;
    float v=h[SPEECH]*.001f,m=h[MUSIC]*.001f,e=h[FX]*.001f;
    float base=minf(1.f,minf(v,minf(m,e)));
    float target[4]={base,(v-base)*st->level,(m-base)*st->level,(e-base)*st->level};
    int ramp=n<1200?n:1200;
    float step[4];
    for(int k=0;k<4;k++)step[k]=(target[k]-st->gain[k])/(float)ramp;
    float in=0.f,out=0.f;
    for(int i=0;i<n;i++){
        if(!(i%64)){
            int left=n-i<64?n-i:64;
            if(st->epoch!=h[CM_EPOCH] || !h[ENABLE] || !valid(s,p+i,left) ||
               !range_ready(s,p+i-48*st->offset,left) ||
               (st->fade && !range_ready(s,p+i-48*st->old_offset,left))){
                st->next=-1;release_match(st,2);return b;
            }
        }
        if(i<ramp)for(int k=0;k<4;k++)st->gain[k]+=step[k];
        for(int c=0;c<2;c++){
            float orig=x[i*2+c];
            float y=shifted_sample(s,p+i,st->offset,c,orig,st->gain,st->level);
            if(st->fade){
                float a=(float)st->fade/CM_FADE;
                float old=shifted_sample(s,p+i,st->old_offset,c,orig,st->gain,st->level);
                y+=(old-y)*a;
            }
            y=soft(y);
            in=maxf(in,fabsf(orig));out=maxf(out,fabsf(y));
            x[i*2+c]=y;
        }
        if(st->fade)st->fade--;
    }
    memcpy(st->gain,target,sizeof(target));
    h[PEAK_IN]=(LONG)(in*1000000.f);h[PEAK_OUT]=(LONG)(out*1000000.f);
    if(++h[LIVE]==1)h[23]=(LONG)now;
    h[ACTIVE]=2; h[CM_LOCK]=1; h[CM_RENDERED]=st->offset;
    return b;
}
