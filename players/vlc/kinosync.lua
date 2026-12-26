-- KinoMRX timeline. Loaded by VLC 3.0.24 as "luaintf", not as the CLI.
-- Writes only local Windows file URIs. A missing track means "do not mix".
local function track_number(input, id)
    if not id or id < 0 then return -1 end
    local ids = vlc.var.get_list(input, "audio-es")
    local n = 0
    for _, choice in ipairs(ids or {}) do
        if choice >= 0 then
            if choice == id then return n end
            n = n + 1
        end
    end
    return -1
end

local function snapshot()
    local playlist_id = vlc.playlist.current()
    local item = vlc.input.item()
    if not item then return end
    local uri = item:uri()
    if not uri or not uri:match("^file:///%a:/") or uri:find("[\r\n]") then return end
    local input = vlc.object.input()
    if not input then return end
    local state = vlc.playlist.status()
    if state ~= "playing" and state ~= "paused" then return end
    local audio_id = vlc.var.get(input, "audio-es")
    local index = track_number(input, audio_id)
    local rate = vlc.var.get(input, "rate")
    -- VLC can briefly expose an invalid clock while opening a file or seeking.
    -- A fabricated zero would make the worker seek all the way to the start.
    local clock = vlc.var.get(input, "time")
    if clock == nil or clock < 0 or not rate or index<0 then return nil,"transition" end
    -- Reading the track list, clock and URI is not atomic. Never send a new
    -- file with the old file's clock, or a stale audio index after a switch.
    local current = vlc.input.item()
    if not current or current:uri() ~= uri or vlc.playlist.current() ~= playlist_id
       or vlc.var.get(input, "audio-es") ~= audio_id then return nil,"transition" end
    -- Lua's decimal separator can follow the UI locale. Never alter the URI.
    local values = string.format("%s %.6f %.6f %d ",state,clock / 1000000,rate,index)
    return values:gsub(",", ".") .. uri, state, playlist_id
end

local function get_bus()
    local hex = os.getenv("KINO_MRX_BUS_UTF8")
    if not hex or #hex == 0 or #hex % 2 ~= 0 or hex:find("[^0-9a-f]") then return end
    return (hex:gsub("..", function(b) return string.char(tonumber(b, 16)) end))
end

-- Use a dedicated channel in the top left so a mixer transition never clears
-- volume, play/pause or seek feedback on VLC's normal OSD channel.
local show_notices = os.getenv("CINEMAMIXER_OSD")~="0"
local notice = {next_read=0, last=-10000000, sent={}}
local function notify(base, item, now)
    if now<notice.next_read then return end
    notice.next_read=now+250000
    if not vlc.osd or not vlc.osd.channel_register or not vlc.osd.message then return end
    if item~=notice.item then
        notice.item,notice.channel,notice.shown,notice.key=item,nil,nil,nil
        notice.sent={}
    end
    local f=vlc.io.open(base..".state","r")
    if not f then return end
    f:read("*l")
    local status=f:read("*l")
    local timing=f:read("*l")
    f:close()
    local gen,mode=(timing or ""):match("^[+-]?%d+ (%d+) ([0-3])%s*$")
    if not status or not gen or gen=="0" then return end
    -- The worker already localizes the exact reason, including a buffer
    -- underrun or a seek. Leave the track number and save status in the UI.
    local message=status:gsub("%s+$",""):gsub(" · Track %d+.*$",""):gsub(" · Дорожка %d+.*$","")
    if message=="" or message=="Paused" or message=="Пауза" then return end
    local key=gen.."/"..message
    if key~=notice.key then
        notice.key,notice.since=key,now
        return
    end
    -- Suppress short lock fluctuations, particularly during fast scrubbing.
    local delay=(mode=="0" or mode=="2") and 700000 or 250000
    if key==notice.shown or now-notice.since<delay or now-notice.last<2000000
       or (notice.sent[mode] and now-notice.sent[mode]<6000000) then return end
    local vout=vlc.object.vout()
    if not vout or vlc.var.inherit(vout,"osd")==false then return end
    if not notice.channel then notice.channel=vlc.osd.channel_register() end
    if not notice.channel or notice.channel<0 then return end
    vlc.osd.message("CinemaMixer · "..message,notice.channel,"top-left",1300000)
    notice.shown,notice.last,notice.sent[mode]=key,now,now
end

local sequence = 0
local bus
local last_valid=0
while true do
    local interval = 100000
    bus = bus or get_bus()
    if bus and #bus > 0 then
        local ok, line, state, item = pcall(snapshot)
        local now=vlc.misc.mdate()
        if ok and line then
            last_valid=now
        elseif state~="transition" or now-last_valid>250000 then
            line="stopped 0 1 -1 -"
        end
        -- Sample the actual VLC clock, including backwards jumps. Do not
        -- extrapolate through a seek, pause, decoder stall or track change.
        if state == "playing" then interval = 65000 end
        if line then
            sequence = sequence + 1
            local file = vlc.io.open(bus .. ".now", "wb")
            if file then
                file:write(tostring(sequence), " ", line, "\n")
                file:close()
            end
        end
        if show_notices and state=="playing" then pcall(notify,bus,item,now) end
    end
    -- VLC interrupts mwait when unloading the interface. Leave on that signal.
    if not pcall(vlc.misc.mwait, vlc.misc.mdate() + interval) then break end
end
