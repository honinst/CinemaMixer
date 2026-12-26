// Optional Windows integration test. Simulate just the subset of the mpv
// client API used by the DLL, with a real worker, FFmpeg, and model.
// Requires a non-silent local input containing audio at both test positions.
#include "client_abi.h"
#include <windows.h>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <cstring>

namespace {
using std::string;
struct Host {
    OpenStream open{};
    void* context{};
    StreamCallbacks cb{};
    int track=1, aid=1, added=0, removed=0;
    string url, path;
    double from{}, to{};
    ULONGLONG start{}, segment{};
    int step=0;
    bool passed=false;

    double position()const{
        return (step>=3?to:from) + (GetTickCount64()-segment)*.001;
    }
    int property(const string& key,int type,void* out)const{
        if(type==kDouble){
            double& v=*static_cast<double*>(out);
            if(key=="time-pos")v=position();
            else if(key=="duration")v=to+120;
            else if(key=="speed")v=1.;
            else return -1;
        }else if(type==kInt64){
            auto& v=*static_cast<int64_t*>(out);
            if(key=="aid")v=aid;
            else if(key=="track-list/count")v=track;
            else{
                for(int i=0;i<track;i++)
                    if(key=="track-list/"+std::to_string(i)+"/id"){v=i+1;return 0;}
                return -1;
            }
        }else if(type==kFlag){
            *static_cast<int*>(out)=0;
        }else return -1;
        return 0;
    }
    char* text(const string& key)const{
        if(key=="path")return _strdup(path.c_str());
        if(key=="current-tracks/audio/external-filename")return _strdup(url.c_str());
        if(key.find("/type")!=string::npos)return _strdup("audio");
        return nullptr;
    }
    bool signal()const{
        if(!cb.cookie)return false;
        // Trigger a seek and read samples without using an audio device.
        int64_t offset=44+int64_t(position()*48000)*4;
        if(cb.seek(cb.cookie,offset)!=offset)return false;
        char data[8192]={};
        if(cb.read(cb.cookie,data,sizeof(data))!=sizeof(data))return false;
        for(char val:data)if(val)return true;
        return false;
    }
    int command(const char** args){
        string op=args[0];
        if(op=="audio-add"){
            if(cb.cookie || url==args[1])return -1;
            url=args[1];
            if(open(context,url.data(),&cb)<0)return -1;
            char header[44];
            if(cb.read(cb.cookie,header,44)!=44 || memcmp(header,"RIFF",4))return -1;
            aid=track+1;
            ++added;
            printf("Attached at %.2f s, %llu ms after segment start.\n",position(),GetTickCount64()-segment);
        }else if(op=="set" && string(args[1])=="aid"){
            aid=atoi(args[2]);
        }else if(op=="audio-remove"){
            if(!cb.cookie || atoi(args[1])!=track+1)return -1;
            cb.cancel(cb.cookie);cb.close(cb.cookie);cb={};++removed;
            printf("Detached at %.2f s. Original track %d.\n",position(),aid);
        }else if(op=="show-text"){
            puts(args[1]);
        }else return -1;
        return 0;
    }
    Event* poll(){
        static const char* args[]={"cinemamixer","toggle"};
        static ClientMessage message{2,args};
        static Event event{};
        event={};
        if(!start){
            event.type=kLoaded;
            start=segment=GetTickCount64();
        }else if(GetTickCount64()-start>60000){
            event.type=kShutdown;
        }else if(step==0 && added==1 && signal()){
            event.type=kMessage;event.data=&message;
            step=1;
        }else if(step==1 && removed==1 && aid==track){
            event.type=kMessage;event.data=&message;
            step=2;
        }else if(step==2 && added==2 && signal()){
            segment=GetTickCount64();
            event.type=kSeek;
            step=3;
        }else if(step==3 && removed==2 && added==3 && signal()){
            event.type=kMessage;event.data=&message;
            step=4;
        }else if(step==4 && removed==3 && aid==track){
            event.type=kShutdown;
            passed=true;
        }else Sleep(80);
        return &event;
    }
} host;
}

int wmain(int argc,wchar_t** argv){
    if(argc!=5){
        puts("host_test.exe <file> <1-based audio track> <start seconds> <seek seconds>");
        return 2;
    }
    char path[6144]={};
    if(!WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,argv[1],-1,path,sizeof(path),nullptr,nullptr))return 2;
    host.path=path;host.aid=host.track=_wtoi(argv[2]);host.from=_wtof(argv[3]);host.to=_wtof(argv[4]);
    if(host.from<0 || host.to<host.from+60 || host.track<1 || host.to>21800)return 2;

    auto dll=LoadLibraryW(L".\\cinemamixer.dll");
    if(!dll)return 3;
    #define BIND(name,fn) do { \
        auto p=reinterpret_cast<decltype(pfn_mpv_##name)*>(GetProcAddress(dll,"pfn_mpv_" #name)); \
        if(!p)return 4; \
        *p=fn; \
    } while(false)
    BIND(client_api_version,[]()->unsigned long {return (2UL<<16)|7;});
    BIND(stream_cb_add_ro,[](mpv_handle*,const char* proto,void* ctx,OpenStream cb){
        host.context=ctx;host.open=cb;return strcmp(proto,"cinemamixer")==0?0:-1;
    });
    BIND(get_property,[](mpv_handle*,const char* name,int type,void* out){return host.property(name,type,out);});
    BIND(get_property_string,[](mpv_handle*,const char* name){return host.text(name);});
    BIND(command,[](mpv_handle*,const char** args){return host.command(args);});
    BIND(wait_event,[](mpv_handle*,double){return host.poll();});
    BIND(free,[](void *p){free(p);});
    #undef BIND
    #pragma warning(suppress:4191)
    auto run=reinterpret_cast<int(*)(mpv_handle*)>(GetProcAddress(dll,"mpv_open_cplugin"));
    if(!run || run(reinterpret_cast<mpv_handle*>(&host))!=0)return 5;
    if(host.cb.cookie)host.cb.close(host.cb.cookie);
    FreeLibrary(dll);
    if(!host.passed){
        fprintf(stderr,"FAIL step %d. Check KinoMRX/session.log and source audio positions.\n",host.step);
        return 6;
    }
    puts("PASS mock mpv host with live worker: startup, nonzero PCM, bypass/restore and distant seek.");
    return 0;
}
