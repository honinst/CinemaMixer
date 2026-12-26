-- Private profile keyboard bindings. Use Alt+M to display the controls.
local bindings = {
    {"Alt+1", "1", true}, {"Alt+2", "2", true},
    {"Alt+3", "3", true}, {"Alt+4", "4", true},
    {"Alt+5", "5", true}, {"Alt+6", "6", true},
    {"Alt+7", "night"}, {"Alt+8", "speech"}, {"Alt+9", "reset"},
    {"Alt+0", "toggle"}, {"Alt+m", "status"}, {"Alt+s", "slider"},
    {"Alt+-", "earlier", true}, {"Alt+=", "later", true}, {"Alt++", "later", true},
    {"Ctrl+Alt+-", "earlier50", true}, {"Ctrl+Alt+=", "later50", true},
    {"Ctrl+Alt++", "later50", true}, {"Alt+BS", "zero"}
}
local check
mp.register_script_message("cinemamixer-ready", function()
    if check then check:kill(); check = nil end
end)
for k, binding in ipairs(bindings) do
    local cmd = binding[2]
    -- mpv.net already maps Alt+0 to window scaling in its built-in input.conf.
    -- The CinemaMixer private profile owns this set of shortcuts.
    mp.add_forced_key_binding(binding[1], "cinemamixer-" .. k, function()
        if cmd == "status" then
            if check then check:kill() end
            check = mp.add_timeout(1.5, function()
                local ru = (os.getenv("CINEMAMIXER_LANG") or ""):lower() == "ru"
                mp.osd_message(ru and "CinemaMixer · Проверьте DLL и поддержку C-плагинов в mpv"
                    or "CinemaMixer · Check DLL and mpv C plugin support", 4)
                check = nil
            end)
        end
        mp.commandv("script-message", "cinemamixer", cmd)
    end, {repeatable = binding[3] == true})
end
