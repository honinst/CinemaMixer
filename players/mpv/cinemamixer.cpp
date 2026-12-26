#include "stream.h"
#include <array>
#include <cwchar>
#include <initializer_list>
#include <objbase.h>
#include <cstdlib>

#define CM_MPV_PLUGIN
#include "../location.h"
namespace cinema {
static bool automaticOSD(){
    wchar_t value[4]={};
    return GetEnvironmentVariableW(L"CINEMAMIXER_OSD",value,4)!=1 || value[0]!=L'0';
}
static bool russian(){
    wchar_t code[16]={};
    if(GetEnvironmentVariableW(L"CINEMAMIXER_LANG",code,16)==2){
        if(!_wcsicmp(code,L"ru"))return true;
        if(!_wcsicmp(code,L"en"))return false;
    }
    return false;
}
static std::wstring wide(const std::string& src){
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,src.c_str(),-1,nullptr,0);
    if(n<=1)return {};
    std::wstring r(n,0);
    if(!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,src.c_str(),-1,r.data(),n))return {};
    r.resize(n-1);
    return r;
}
static std::string workerStatus(const Session& s){
    // The worker publishes at most 121 UTF-16 code units at byte 512.
    wchar_t value[122]={};
    memcpy(value,reinterpret_cast<const char*>(s.shared)+512,sizeof(value)-sizeof(wchar_t));
    char text[512]={};
    if(!WideCharToMultiByte(CP_UTF8,WC_ERR_INVALID_CHARS,value,-1,text,sizeof(text),nullptr,nullptr))return {};
    return text;
}
static std::wstring localPath(std::string raw,const std::string& cwd){
    if(raw.substr(0,8)=="file:///"){
        std::string decoded;
        for(size_t i=8;i<raw.size();++i){
            if(raw[i]=='%'&&i+2<raw.size()){
                char x[3]={raw[i+1],raw[i+2],0};char *end=nullptr;
                long b=strtol(x,&end,16);
                if(end!=x+2 || b<=0 || b>255)return {};
                decoded+=char(b);i+=2;
            }else decoded+=raw[i];
        }
        raw=std::move(decoded);
    }
    if(raw.empty() || raw.find("://")!=std::string::npos)return {};
    auto path=wide(raw);
    if(path.empty())return {};
    for(auto &x:path)if(x==L'/')x=L'\\';
    if(path.front()==L'\\')return {};
    if(path.size()<3||path[1]!=L':')path=wide(cwd)+L"\\"+path;
    wchar_t full[1536]={};
    auto n=GetFullPathNameW(path.c_str(),1536,full,nullptr);
    if(!n || n>=1536 || full[1]!=L':' || full[2]!=L'\\' || wcschr(full+2,L':'))return {};
    wchar_t drive[]={full[0],L':',L'\\',0};
    if(GetDriveTypeW(drive)==DRIVE_REMOTE)return {};
    auto attr=GetFileAttributesW(full);
    if(attr==INVALID_FILE_ATTRIBUTES || (attr&FILE_ATTRIBUTE_DIRECTORY))return {};
    return full;
}
static std::wstring runtime(){
    wchar_t path[2048];
    if(!cm_runtime(path,2048))return {};
    return path;
}
struct Mix {bool active=true;int gain[3]={100,40,25};};
static void writeMix(Session& s,const Mix& m){
    auto h=s.shared->h;
    for(int i=0;i<3;i++)InterlockedExchange(h+33+i,m.gain[i]);
    InterlockedExchange(h+32,m.active?1:0);
}
static void publish(Session& s,int track,bool paused,double at,double rate,bool seek=false){
    auto h=s.shared->h;
    s.cursor=int(wavPosition(at));
    InterlockedIncrement(h+24);
    h[25]=track; h[26]=paused?1:2; h[27]=LONG(std::llround(at*1000));
    h[28]=LONG(std::clamp(rate,0.,100.)*1000+.5); h[29]=N;h[30]=2;h[31]=16;
    if(seek)InterlockedIncrement(h+seekSerial);
    InterlockedIncrement(h+24);
}
static std::shared_ptr<Session> start(const std::wstring &path,int track,double duration,
                                      bool paused,double at,double rate,const Mix& m){
    auto root=runtime();
    if(root.empty()||path.empty()||path.size()>=1536 || !sane(duration) || duration<.5)return {};
    auto py=root+L"\\pythonw.exe";
    auto worker=root+L"\\worker.py";
    if(GetFileAttributesW(py.c_str())==INVALID_FILE_ATTRIBUTES ||
       GetFileAttributesW(worker.c_str())==INVALID_FILE_ATTRIBUTES)return {};
    GUID id{};
    if(FAILED(CoCreateGuid(&id)))return {};
    auto s=std::make_shared<Session>();
    s->frames=int64_t(duration*N+.5);
    s->expectedTrack=track+1;
    wchar_t token[33];
    for(int i=0;i<16;i++)swprintf_s(token+i*2,33-2*i,L"%02x",reinterpret_cast<unsigned char*>(&id)[i]);
    s->token=token;
    auto name=L"Local\\KinoMRX_"+s->token;
    s->mapping=CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Shared),name.c_str());
    if(!s->mapping || GetLastError()==ERROR_ALREADY_EXISTS)return {};
    s->shared=static_cast<Shared*>(MapViewOfFile(s->mapping,FILE_MAP_ALL_ACCESS,0,0,sizeof(Shared)));
    if(!s->shared)return {};
    auto h=s->shared->h;
    h[SIGNATURE]=MAGIC;h[OPENED]=1;h[TRACK_CH]=2;h[POS]=-1;
    wcscpy_s(reinterpret_cast<wchar_t*>(reinterpret_cast<char*>(s->shared)+1024),1536,path.c_str());
    writeMix(*s,m);
    publish(*s,track,paused,at,rate);
    auto quit=L"Local\\KinoStop_"+s->token;
    s->stop=CreateEventW(nullptr,TRUE,FALSE,quit.c_str());
    if(!s->stop || GetLastError()==ERROR_ALREADY_EXISTS)return {};
    std::wstring args=L"\""+py+L"\" -I -B \""+worker+L"\" "+std::to_wstring(GetCurrentProcessId())+L" "+s->token;
    STARTUPINFOW si{};si.cb=sizeof(si);PROCESS_INFORMATION pi{};
    if(!CreateProcessW(py.c_str(),args.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW|BELOW_NORMAL_PRIORITY_CLASS,
                       nullptr,root.c_str(),&si,&pi))return {};
    CloseHandle(pi.hThread);
    s->child=pi.hProcess;
    return s;
}
class Controller {
    mpv_handle* mp;
    uintptr_t key;
    bool ru=russian(),loaded=false,failed=false,showTransitions=automaticOSD();
    std::shared_ptr<Session> s;
    int source=-1,track=-1,mixed=-1;
    Mix mix;
    ULONGLONG blocked=0,lastPoll=0,lastSwitch=0,lastJump=0,pendingTrack=0;
    ULONGLONG notifyAt=0,quietUntil=0,lastToast=0;
    int lastDelay=0;
    std::string nextNotice,previousNotice;
    LONG attachedEpoch=0,attachedTrack=0;
    bool seekEvent=false,paused=false,normalRate=true;
    double lastPos=-1;
    std::wstring path;
    int call(std::initializer_list<const char*> args) const{
        const char *cmd[9]={};
        if(args.size()>=9)return -1;
        std::copy(args.begin(),args.end(),cmd);
        return pfn_mpv_command(mp,cmd);
    }
    std::string string(const std::string &name) const{
        char *p=pfn_mpv_get_property_string(mp,name.c_str());
        if(!p)return {};
        std::string ret(p);pfn_mpv_free(p);return ret;
    }
    int integer(const std::string& name,int fallback=-1) const {
        int64_t x;
        if(pfn_mpv_get_property(mp,name.c_str(),kInt64,&x)>=0)return int(x);
        auto text=string(name);
        char* end=nullptr;
        long value=strtol(text.c_str(),&end,10);
        return !text.empty() && !*end?int(value):fallback;
    }
    double number(const char* name,double fallback=-1) const{
        double x;
        return pfn_mpv_get_property(mp,name,kDouble,&x)>=0&&std::isfinite(x)?x:fallback;
    }
    bool flag(const std::string& name) const{
        int value=0;
        return pfn_mpv_get_property(mp,name.c_str(),kFlag,&value)>=0 && value;
    }
    int audioIndex(int aid) const {
        int count=integer("track-list/count",0),idx=0;
        if(count>2048)return -1;
        for(int n=0;n<count;++n){
            auto root="track-list/"+std::to_string(n)+"/";
            if(string(root+"type")!="audio" || flag(root+"external"))continue;
            if(integer(root+"id")==aid)return idx;
            ++idx;
        }
        return -1;
    }
    void reset(){
        if(s){
            s->finish();
            std::lock_guard<std::mutex> lock(tableLock);
            sessions.erase(key);s.reset();
        }
        source=mixed=track=-1;failed=false;lastPos=-1;blocked=lastSwitch=lastJump=pendingTrack=0;
        seekEvent=false;attachedEpoch=attachedTrack=0;
        nextNotice.clear();previousNotice.clear();lastDelay=0;
    }
    void readMix(){
        if(!s)return;
        auto h=s->shared->h;
        mix.active=h[32]!=0;
        for(int i=0;i<3;++i)mix.gain[i]=std::clamp(int(h[33+i]),0,200);
    }
    static std::string signedMs(int ms){
        return (ms>0?"+":"")+std::to_string(ms);
    }
    void notice(std::string text,int wait=80){
        if(showTransitions){nextNotice=std::move(text);notifyAt=GetTickCount64()+wait;}
    }
    void showText(const std::string& text,const char* duration)const{
        // Use mpv's OSD control codes only for our size and alignment,
        // then restore escaping before displaying any localized text.
        const auto begin=string("osd-ass-cc/0"),end=string("osd-ass-cc/1");
        std::string message=text;
        if(!begin.empty() && !end.empty())
            message=begin+"{\\an7\\fs25\\bord1.5}"+end+text;
        call({"show-text",message.c_str(),duration});
    }
    void delayToast(int value){
        std::string msg=ru?"CinemaMixer   ·   Сдвиг ИИ  ":"CinemaMixer   ·   AI delay  ";
        msg+=signedMs(value)+(ru?" мс":" ms");
        showText(msg,"1150");
        quietUntil=GetTickCount64()+1150;
        lastDelay=value;
    }
    void status(Capture mode){
        if(!s)return;
        auto h=s->shared->h;
        InterlockedExchange(h+ACTIVE,mode==playing?2:0);
        if(mode==bypass || mode==waiting)h[renderedMs]=0;
        auto before=InterlockedExchange(h+captureState,mode);
        auto now=GetTickCount64();
        int offset=boundedMs(h[appliedMs]);
        if(before!=mode){
            if(mode==playing)
                notice(ru?"ИИ активен":"AI active");
            else if(mode==bypass)notice(ru?"Оригинал":"Original");
            else if(before==playing && now-lastJump>500)
                notice(ru?"Мало данных · оригинал":"Buffer low · original");
        }
        if(offset!=lastDelay && wantedDelay()==offset){
            if(showTransitions && !paused && mode==playing)delayToast(offset);
            else lastDelay=offset;
        }
        if(nextNotice.empty() || paused || now<notifyAt || now<quietUntil)return;
        if(previousNotice!=nextNotice || now-lastToast>=2400){
            std::string line="CinemaMixer   ·   "+nextNotice;
            if(mode==playing && offset)line+="   "+signedMs(offset)+(ru?" мс":" ms");
            showText(line,"1150");
            previousNotice=nextNotice;lastToast=now;quietUntil=now+850;
        }
        nextNotice.clear();
    }
    void detach(bool restore){
        if(!s||mixed<0)return;
        int current=integer("aid");
        if(restore && current==mixed && source>0){
            if(call({"set","aid",std::to_string(source).c_str()})<0)return;
        }
        const auto old=std::to_string(mixed);
        call({"audio-remove",old.c_str()});
        ++s->view;mixed=-1;
        s->shared->h[ACTIVE]=0;s->shared->h[renderedMs]=0;
        lastSwitch=GetTickCount64();
        blocked=lastSwitch+180;
    }
    void attach(){
        auto h=s->shared->h;
        attachedEpoch=h[seekEpoch];attachedTrack=h[trackGeneration];
        s->starved=0;
        ++s->view;
        auto url=s->url();
        // A unique URL per attachment prevents stale prefetch after a seek.
        if(call({"audio-add",url.c_str(),"select","CinemaMixer"})<0){
            // An add can be cancelled by a user seek while the demuxer probes.
            // Retry after playback settles, unless the source is unchanged.
            if(timelineChanged() || flag("seeking")){blocked=GetTickCount64()+300;return;}
            failed=true;status(bypass);if(showTransitions)hud();return;
        }
        lastSwitch=GetTickCount64();
        int id=integer("aid");
        if(id>0 && id!=source && string("current-tracks/audio/external-filename")==url){
            mixed=id;
            return;
        }
        // Older libmpv does not expose current-tracks. Match the exact stream
        // URL and avoid mistaking another user-added track for our own.
        for(int i=integer("track-list/count",0)-1;i>=0 && i<2048;--i){
            auto base="track-list/"+std::to_string(i)+"/";
            if(string(base+"external-filename")==url){
                mixed=integer(base+"id");return;
            }
        }
        failed=true;if(showTransitions)hud();
    }
    bool timelineChanged() const {
        auto h=s->shared->h;
        return attachedTrack!=h[trackGeneration] || attachedEpoch!=h[seekEpoch] ||
               h[loadedTrack]!=track+1;
    }
    int wantedDelay() const{
        if(!s || s->shared->h[loadedTrack]!=track+1)return 0;
        auto h=s->shared->h;
        const LONG request=h[requestedMs];
        if(request>0 && (request>>16)==h[trackGeneration])return boundedMs(int16_t(request&0xffff));
        return boundedMs(h[appliedMs]);
    }
    void hud(){
        const auto h=s?s->shared->h:nullptr;
        std::string label=failed?(ru?"Ошибка · оригинал":"Unavailable · original"):
          !mix.active?(ru?"Оригинал":"Original"):
          !normalRate?(ru?"Оригинал · нужна скорость 1×":"Original · use 1× speed"):
          !s?(ru?"Нужна локальная дорожка":"Select a local audio track"):
          paused?(ru?"Пауза":"Paused"):
          mixed>0 && h[captureState]==playing?(ru?"ИИ активен":"AI active"):
          mixed>0?(ru?"Буферизация":"Buffering"):(ru?"Оригинал · готовлю микс":"Original · preparing mix");
        if(s && mix.active && !failed && mixed<0 && h[loadedTrack]==track+1){
            auto status=workerStatus(*s);
            if(!status.empty() && status.find(" · Track ")==std::string::npos &&
               status.find(" · Дорожка ")==std::string::npos)label=status;
        }
        std::string out="CinemaMixer";
        if(track>=0)out+=(ru?"   ·   Дорожка ":"   ·   Track ")+std::to_string(track+1);
        out+="   ·   "+label+"\n";
        std::array<const char*,3> labels=ru?std::array<const char*,3>{"Речь","Музыка","Эффекты"}:
                                           std::array<const char*,3>{"Dialogue","Music","Effects"};
        for(int i=0;i<3;i++){
            out+=labels[i];out+=" "+std::to_string(mix.gain[i])+"%";
            if(i<2)out+="    ";
        }
        const int applied=h && h[loadedTrack]==track+1?boundedMs(h[appliedMs]):0;
        const int desired=wantedDelay();
        out+=ru?"\nСдвиг ИИ  ":"\nAI delay  ";
        out+=signedMs(applied);
        if(applied!=desired)out+=" → "+signedMs(desired);
        out+=ru?" мс     Alt+S  Панель":" ms     Alt+S  Slider";
        switch(h?h[savedState]:0){
            case 1:out+=ru?"   ·   Сохранение…":"   ·   Saving…";break;
            case 2:out+=ru?"   ·   Сохранено":"   ·   Saved";break;
            case 3:out+=ru?"   ·   Не сохранено":"   ·   Unsaved";break;
            case 4:out+=ru?"   ·   Сброшено":"   ·   Cleared";break;
        }
        out+=ru?"\nAlt+−/=  10 мс    Ctrl+Alt+−/=  50 мс    Alt+Backspace  Ноль":
                "\nAlt+−/=  10 ms    Ctrl+Alt+−/=  50 ms    Alt+Backspace  Zero";
        out+=ru?"\nAlt+1/2  Речь     Alt+3/4  Музыка     Alt+5/6  Эффекты\nAlt+7  Ночью     Alt+8  Только речь     Alt+9  Сброс     Alt+0  ИИ вкл./выкл.":
                "\nAlt+1/2  Dialogue     Alt+3/4  Music     Alt+5/6  Effects\nAlt+7  Night     Alt+8  Speech     Alt+9  Reset     Alt+0  AI on/off";
        showText(out,"3200");
        quietUntil=GetTickCount64()+3000;
    }
    void message(const ClientMessage& msg){
        if(msg.count<2 || !msg.args || strcmp(msg.args[0],"cinemamixer"))return;
        std::string action=msg.args[1];
        readMix();
        if(action=="status"){
            call({"script-message","cinemamixer-ready"});hud();return;
        }
        if(action=="slider" || action=="earlier" || action=="later" ||
           action=="earlier50" || action=="later50" || action=="zero"){
            if(s){
                auto h=s->shared->h;
                if(action=="slider"){InterlockedExchange(h+openSlider,1);return;}
                else if(h[loadedTrack]==track+1){
                    LONG gen=h[trackGeneration];
                    int delta=action=="earlier"?-10:action=="later"?10:action=="earlier50"?-50:50;
                    int value=action=="zero"?0:boundedMs(wantedDelay()+delta);
                    if(requestDelay(h,gen,value)){delayToast(value);return;}
                }
            }
            hud();return;
        }
        if(action=="toggle")mix.active=!mix.active;
        else if(action=="night")mix=Mix{};
        else if(action=="speech")mix=Mix{true,{100,0,0}};
        else if(action=="reset")mix=Mix{true,{100,100,100}};
        else if(action.size()==1 && action[0]>='1'&&action[0]<='6'){
            int button=action[0]-'1';auto &g=mix.gain[button/2];g=std::clamp(g+(button%2?5:-5),0,200);mix.active=true;
        }else return;
        if(s)writeMix(*s,mix);
        if(!mix.active && s){detach(true);status(bypass);}
        if(mix.active && failed){reset();path.clear();}
        lastPoll=0;
        hud();
    }
    void poll(){
        auto now=GetTickCount64();
        if(!loaded || now-lastPoll<38)return;
        lastPoll=now;
        if(path.empty()){
            path=localPath(string("path"),string("working-directory"));
            if(path.empty()){loaded=false;return;}
        }
        int aid=integer("aid");
        readMix();
        if(aid<=0){
            if(s){detach(false);reset();}
            return;
        }
        if(aid!=source && aid!=mixed){
            if(mixed>0)detach(false);
            int selected=audioIndex(aid);
            if(s && s->alive() && !failed && selected>=0){
                // Selecting another embedded language must not restart the
                // model. Quarantine its old view until the worker confirms
                // it has opened this exact track and published fresh slots.
                s->expectedTrack=selected+1;
                pendingTrack=now+135;
                blocked=now+250;
                lastPos=-1;seekEvent=false;
                status(mix.active?buffering:bypass);
                if(mix.active)notice(ru?"Новая дорожка · готовлю микс":"New track · preparing mix",250);
            }else reset();
            source=aid;track=selected;
        }else if(aid==source && mixed>0){
            // A deliberate return to the original track must be respected.
            detach(false);
            mix.active=false;
            writeMix(*s,mix);
        }
        if(track<0 || now<pendingTrack)return;
        double pos=number("time-pos"),duration=number("duration"),rate=number("speed",1);
        if(!sane(pos)||!sane(duration)||duration<.5)return;
        paused=flag("pause");
        normalRate=std::abs(rate-1.)<.005;
        if(!s && !failed && mix.active && normalRate && now>=blocked){
            s=start(path,track,duration,paused,pos,rate,mix);
            if(!s){failed=true;if(showTransitions)hud();return;}
            notice(ru?"Готовлю микс · оригинал":"Preparing mix · original",300);
            std::lock_guard<std::mutex> lock(tableLock);
            sessions[key]=s;
        }
        if(!s)return;
        const auto h=s->shared->h;
        // A track refresh may itself notify a seek at the current playhead.
        // Do not continually invalidate an otherwise healthy attachment.
        double distance=lastPos<0?0.:std::abs(pos-lastPos);
        bool refresh=distance<.18 && (now-lastSwitch<300 || now-lastJump<160);
        bool jumped=lastPos>=0 && (distance>.85 || (seekEvent && !refresh));
        seekEvent=false;
        if(jumped){
            detach(true);lastJump=now;blocked=now+220;
            if(mix.active && normalRate)notice(ru?"Перемотка · готовлю микс":"Seek · preparing mix",260);
        }
        publish(*s,track,paused,pos,rate,jumped);
        lastPos=pos;
        if(!s->alive()){
            detach(true);
            status(bypass);
            if(!failed){failed=true;if(showTransitions)hud();}
            return;
        }
        if(!mix.active || !normalRate || failed){
            detach(true);
            status(bypass);
            return;
        }
        if(mixed>0){
            // The demuxer can be ahead of the device. Leave the virtual
            // track while there is still audio available to the old decoder.
            if(timelineChanged() || s->starved==s->view.load() || !s->ready(pos,1.15))detach(true);
        }else if(!paused && now>=blocked && duration-pos>1.25 &&
                 !flag("seeking") && s->ready(pos,2.5,.16)){
            attach();
        }
        if(failed)status(bypass);
        else if(mixed>0 && s->heard==s->view.load())status(playing);
        else status(h[trackGeneration]?buffering:waiting);
    }
public:
    explicit Controller(mpv_handle *host):mp(host),key(nextKey++){}
    ~Controller(){reset();}
    int run(){
        if(pfn_mpv_stream_cb_add_ro(mp,"cinemamixer",reinterpret_cast<void*>(key),openStream)<0)return -1;
        for(;;){
            Event* evt=pfn_mpv_wait_event(mp,.04);
            if(!evt||evt->type==kShutdown)return 0;
            if(evt->type==kBegin || evt->type==kEnd){
                reset();loaded=false;path.clear();
            }else if(evt->type==kLoaded || (evt->type==kRestart && !loaded)){
                loaded=true;lastPoll=0;
            }else if(evt->type==kMessage&&evt->data){
                message(*static_cast<ClientMessage*>(evt->data));
            }else if(evt->type==kSeek){
                seekEvent=true;
                lastPoll=0;
            }
            poll();
        }
    }
};
}
extern "C" __declspec(dllexport) int mpv_open_cplugin(mpv_handle* host){
    try{
        if(!host||!pfn_mpv_client_api_version||!pfn_mpv_stream_cb_add_ro||!pfn_mpv_get_property||
           !pfn_mpv_get_property_string||!pfn_mpv_command||!pfn_mpv_wait_event||!pfn_mpv_free)return -1;
        if((pfn_mpv_client_api_version()>>16)!=2)return -1;
        return cinema::Controller(host).run();
    }catch(...){return -1;}
}
