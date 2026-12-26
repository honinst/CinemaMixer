-- CinemaMixer. Request a mix, a track-specific offset or the worker's slider.
-- No command contains a filename, executable or shell instruction.
local dlg, title, note, bus
local labels, levels = {}, {}
local sync_button, sync_value, sync_widgets
local generation, offset, lock = 0, 0, 0
local saved=0
local pending_until = 0
local active = true
local vals = {100,40,25}
-- VLC 3 scans descriptors without the Lua os library. Read preferences on activation.
local lang = "en"
local strings = {
    en = {
        on="AI mixer", off="Original", enable="Enable AI",
        speech="Dialogue", music="Music", fx="Effects",
        night="Night", solo="Dialogue only", reset="Reset", refresh="Refresh",
        sync="Sync", hide="Hide sync", slider="Slider", unit="ms",
        earlier="Earlier", later="Later", missing="No audio track",
        changed="Track changed. Check the new offset and try again.",
        locks={"Searching","Locked","Buffering","Original"},
        saves={"Saving…","Saved","Unsaved","Reset"},
        waiting="Waiting for the audio processor…", ready="Levels from 0 to 200%",
        applied="Changes apply during playback", error="Could not reach the audio processor",
        description="Adjust dialogue, music and sound effects independently"
    },
    ru = {
        on="ИИ-микшер", off="Оригинал", enable="Включить ИИ",
        speech="Речь", music="Музыка", fx="Эффекты",
        night="Ночью", solo="Только речь", reset="Сбросить", refresh="Обновить",
        sync="Синхронизация", hide="Свернуть", slider="Ползунок", unit="мс",
        earlier="Раньше", later="Позже", missing="Нет аудиодорожки",
        changed="Дорожка сменилась. Проверьте поправку и повторите.",
        locks={"Поиск","Синхронно","Буферизация","Оригинал"},
        saves={"Сохраняю…","Сохранено","Не сохранено","Сброшено"},
        waiting="Ожидаю запуск ИИ…", ready="Громкость от 0 до 200%",
        applied="Изменения применяются при воспроизведении", error="Нет связи с обработчиком звука",
        description="Регулировка речи, музыки и звуковых эффектов"
    }
}
local function get_bus()
    local hex=os.getenv("KINO_MRX_BUS_UTF8")
    if not hex or #hex==0 or #hex%2~=0 or hex:find("[^0-9a-f]") then return end
    return (hex:gsub("..",function(b) return string.char(tonumber(b,16)) end))
end
local function state(sync_only)
    bus=bus or get_bus()
    if not bus then return false end
    local fp=vlc.io.open(bus..".state","r")
    if not fp then return false end
    local line=fp:read("*l")
    local status=fp:read("*l")
    local timing=fp:read("*l")
    local info=fp:read("*l")
    fp:close()
    if not line then return false end
    local a,v,m,e=line:match("^([01]) (%d+) (%d+) (%d+)")
    if not a or tonumber(v)>200 or tonumber(m)>200 or tonumber(e)>200 then return false end
    if not sync_only then
        active=a=="1"
        vals={tonumber(v),tonumber(m),tonumber(e)}
    end
    local ms,gen,mode=(timing or ""):match("^([+-]?%d+) (%d+) ([0-3])%s*$")
    local code,language=(info or ""):match("^([0-4]) (%a+)%s*$")
    if not sync_only and strings[language] then lang=language end
    ms,gen,mode=tonumber(ms),tonumber(gen),tonumber(mode)
    if not ms or math.abs(ms)>1000 or gen<1 or gen>32767 then
        offset,generation,lock,pending_until=0,0,0,0
    else
        -- Consecutive clicks can arrive before the worker acknowledges the
        -- previous offset. Keep accumulating only within the same generation.
        if not sync_only or gen~=generation or offset==ms or os.time()>=pending_until then
            offset,pending_until=ms,0
        end
        generation,lock=gen,mode
        saved=pending_until>0 and 1 or tonumber(code) or 0
    end
    note:set_text(status and status:gsub("%s+$","") or strings[lang].ready)
    return true
end
local function update()
    local t=strings[lang]
    title:set_text(active and t.on or t.off)
    for name,widget in pairs(labels) do widget:set_text(t[name]) end
    for i=1,3 do levels[i]:set_text(tostring(vals[i]).." %") end
    sync_button:set_text(sync_widgets and t.hide or t.sync)
    local value=(offset>0 and "+" or offset<0 and "−" or "")..math.abs(offset).." "..t.unit
    value=value.." · "..t.locks[lock+1]
    if t.saves[saved] then value=value.." · "..t.saves[saved] end
    sync_value:set_text(generation==0 and t.missing or value)
    dlg:update()
end
local function command(text)
    bus=bus or get_bus()
    -- VLC 3 on Windows translates O_CREAT to CREATE_ALWAYS even with "ab".
    -- Open an existing queue without truncating it and seek to the end.
    local f=bus and vlc.io.open(bus..".cmds","r+b")
    if f then
        local ok,size=pcall(f.seek,f,"end",0)
        if not ok or size<0 or size+#text+1>16384 then f:close();f=nil end
    elseif bus then
        f=vlc.io.open(bus..".cmds","wb")
    end
    local ok=false
    if f then
        ok=f:write(text.."\n")
        f:close()
    end
    note:set_text(ok and strings[lang].applied or strings[lang].error)
    return ok
end
local function send()
    command(string.format("%d %d %d %d %s",active and 1 or 0, vals[1],vals[2],vals[3],lang))
    update()
end
local function refresh()
    if not state() then
        offset,generation,lock,pending_until=0,0,0,0
        note:set_text(strings[lang].waiting)
    end
    update()
end
local function nudge(step)
    return function()
        local prior=generation
        if not state(true) or generation==0 then
            offset,generation,lock,pending_until=0,0,0,0
            note:set_text(strings[lang].missing)
        elseif prior~=generation then
            -- Never copy an adjustment to the next audio track by accident.
            note:set_text(strings[lang].changed)
        else
            local value=step==0 and 0 or math.max(-1000,math.min(1000,offset+step))
            if command(string.format("sync %d %d",generation,value)) then
                -- VLC 3 exposes vlc.misc only to Lua interfaces, not extensions.
                offset,pending_until,saved=value,os.time()+2,1
            end
        end
        update()
    end
end
local function toggle_sync()
    if sync_widgets then
        for _,widget in ipairs(sync_widgets) do dlg:del_widget(widget) end
        labels.slider,labels.earlier,labels.later=nil,nil,nil
        sync_widgets=nil
    else
        local t=strings[lang]
        labels.slider=dlg:add_button(t.slider,function() command("panel");update() end,6,7,2,1)
        labels.earlier=dlg:add_label(t.earlier,1,8,1,1)
        labels.later=dlg:add_label(t.later,7,8,1,1)
        sync_widgets={labels.slider,labels.earlier,labels.later}
        for i,step in ipairs({-50,-10,0,10,50}) do
            local name=step==0 and "0" or (step<0 and "−" or "+")..math.abs(step)
            table.insert(sync_widgets,dlg:add_button(name,nudge(step),i+1,8,1,1))
        end
    end
    refresh()
end
local function change(index,step)
    return function()
        vals[index]=math.max(0,math.min(200,vals[index]+step))
        active=true
        send()
    end
end
local function setlevels(a,b,c)
    return function()
        vals={a,b,c}
        active=true
        send()
    end
end
function descriptor()
    return {title="CinemaMixer", shortdesc="CinemaMixer", version="0.5",
            author="CinemaMixer contributors", description=strings[lang].description,
            capabilities={"input-listener"}}
end
function input_changed()
    if not dlg then return end
    -- VLC fires this before the new input has necessarily selected its audio
    -- stream. Discard the old display until the next explicit refresh.
    offset,generation,lock,pending_until=0,0,0,0
    note:set_text(strings[lang].waiting)
    update()
end
function activate()
    lang = os.getenv("CINEMAMIXER_LANG")=="ru" and "ru" or "en"
    bus=get_bus()
    dlg=vlc.dialog("CinemaMixer")
    local t=strings[lang]
    title=dlg:add_label(t.on,1,1,2,1)
    dlg:add_button("EN / RU",function()
        lang=lang=="ru" and "en" or "ru"
        send()
    end,3,1,1,1)
    labels.off=dlg:add_button(t.off,function() active=false;send() end,4,1,2,1)
    labels.enable=dlg:add_button(t.enable,function() active=true;send() end,6,1,2,1)
    for i,name in ipairs({"speech","music","fx"}) do
        local r=i+1
        labels[name]=dlg:add_label(t[name],1,r,1,1)
        dlg:add_button("−25",change(i,-25),2,r,1,1)
        dlg:add_button("−5",change(i,-5),3,r,1,1)
        levels[i]=dlg:add_label("---",4,r,1,1)
        dlg:add_button("+5",change(i,5),5,r,1,1)
        dlg:add_button("+25",change(i,25),6,r,1,1)
        dlg:add_button("0 %",change(i,-200),7,r,1,1)
    end
    labels.night=dlg:add_button(t.night,setlevels(100,40,25),1,5,2,1)
    labels.solo=dlg:add_button(t.solo,setlevels(100,0,0),3,5,3,1)
    labels.reset=dlg:add_button(t.reset,setlevels(100,100,100),6,5,2,1)
    note=dlg:add_label(t.waiting,1,6,5,1)
    labels.refresh=dlg:add_button(t.refresh,refresh,6,6,2,1)
    sync_button=dlg:add_button(t.sync,toggle_sync,1,7,2,1)
    sync_value=dlg:add_label(t.missing,3,7,3,1)
    refresh()
    dlg:show()
end
function deactivate()
    if dlg then dlg:delete() end
    labels,levels={},{}
    sync_button,sync_value,sync_widgets=nil,nil,nil
    offset,generation,lock,pending_until=0,0,0,0
    dlg,title,note,bus=nil,nil,nil,nil
end
function close()
    vlc.deactivate()
end
