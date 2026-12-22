-- 3DHeat flight recorder for DCS World: the hook side (loaded by Saved Games\DCS*\Scripts\Hooks\heat3d-recorder.lua).
-- Records every simulation and GUI callback, the game's events, the players, the mission (its whole table, once),
-- the log and the chat; and, where DCS lets a hook reach the mission scripting state (single-player and the
-- user's own server, see deep.lua), every unit's full state. It only reads: the callbacks that could change
-- something (onPlayerTry*) are recorded and return nothing, so the next hook and DCS decide as before.
-- Writes <dir>\<date>-<time>-hook.h3r, JSON lines ({"k":..,"t":..,"id":..,"d":..}).
local lfs = lfs or require('lfs')
local W = lfs.writedir()
local H = dofile(W .. 'Scripts/heat3d-recorder/common.lua')
local C = H.config(W)
if not C.enabled then return end

local SIM = DCS or Sim
local pairs, type, pcall, tostring = pairs, type, pcall, tostring
local clock = os.clock

local R = { f = nil, players = {}, log_i = 0, chat_i = 0, deep = nil, deep_code = nil, flushed = 0, misc = {} }

local function out(s)
    if R.f and s and s ~= '' then R.f:write(s) end
end
local function emit(kind, t, id, d) out(H.jline(kind, t, id, d)) end

local function call(f, ...)
    if type(f) ~= 'function' then return nil end
    local ok, a, b = pcall(f, ...)
    if ok then return a, b end
    return nil
end

local function mt() return call(SIM.getModelTime) or 0 end

local function read(path)
    local f = io.open(path, 'rb')
    if not f then return nil end
    local s = f:read('*a')
    f:close()
    return s
end

-- ------------------------------------------------------------------ the mission scripting state

--- The ways a hook can run code in the mission scripting state, tried in order. DCS's own documentation names
--- a_do_script as the way that returns values; net.dostring_in works where Saved Games\DCS*\Config\autoexec.cfg
--- allows it (net.allow_unsafe_api, net.allow_dostring_in): the recorder's install adds that only when asked.
local WAYS = {
    { 'a_do_script', function(code) return a_do_script(code) end },
    { 'DCS.a_do_script', function(code) return SIM.a_do_script(code) end },
    { 'dostring_in scripting', function(code) return net.dostring_in('scripting', code) end },
    { 'dostring_in server', function(code) return net.dostring_in('server', code) end },
    { 'dostring_in mission', function(code) return net.dostring_in('mission', 'return a_do_script(' .. H.esc(code) .. ')') end },
}

local function deep_run(code)
    local w = R.deep
    if not w then return nil end
    local ok, res = pcall(w[2], code)
    if ok then return res end
    return nil, res
end

local function deep_start()
    R.deep = nil
    if not C.deep then emit('deep', mt(), nil, { ok = false, why = 'off in recorder.lua' }) return end
    if call(SIM.isServer) == false then emit('deep', mt(), nil, { ok = false, why = 'client: the mission runs on the server' }) return end
    local common = read(W .. 'Scripts/heat3d-recorder/common.lua')
    local deep = read(W .. 'Scripts/heat3d-recorder/deep.lua')
    if not common or not deep then emit('deep', mt(), nil, { ok = false, why = 'deep.lua missing' }) return end
    local args = {}
    for i, a in ipairs(type(C.unit_draw_args) == 'table' and C.unit_draw_args or {}) do args[i] = H.num(tonumber(a) or 0) end
    local code = 'heat3d_rec = heat3d_rec or {} heat3d_rec.unit_draw_args = {' .. table.concat(args, ',') .. '}\n'
        .. 'local H = (function() ' .. common .. '\nend)()\n' .. deep
    local tried = {}
    for _, w in ipairs(WAYS) do
        local ok, res = pcall(w[2], code)
        tried[#tried + 1] = { way = w[1], ok = ok, res = tostring(res) }
        if ok and type(res) == 'string' and res:match('^heat3d%-deep ') then
            R.deep = w
            emit('deep', mt(), nil, { ok = true, way = w[1], answer = res, tried = tried })
            return
        end
    end
    emit('deep', mt(), nil, { ok = false, why = 'no way into the mission scripting state', tried = tried })
end

-- ------------------------------------------------------------------ the session

local CH = H.channels(C, { 'deep', 'weapon', 'slow' }, clock)

local function open(why)
    if R.f then return end
    if lfs.mkdir then
        pcall(lfs.mkdir, W .. '3DHeat')
        pcall(lfs.mkdir, C.dir)
    end
    R.f = io.open(C.dir .. os.date('%Y%m%d-%H%M%S') .. '-hook.h3r', 'ab')
    if not R.f then return end
    R.f:setvbuf('full', 1048576)
    local mission = call(SIM.getCurrentMission)
    local theatre = type(mission) == 'table' and type(mission.mission) == 'table' and mission.mission.theatre or nil
    emit('hello', mt(), nil, {
        side = 'hook', version = H.VERSION, why = why, os_time = os.time(), os_date = os.date('!%Y-%m-%dT%H:%M:%SZ'),
        clock = clock(), real = call(SIM.getRealTime), mission = call(SIM.getMissionName),
        file = call(SIM.getMissionFilename), theatre = theatre, multiplayer = call(SIM.isMultiplayer),
        server = call(SIM.isServer), me = net and call(net.get_my_player_id), config = C,
        dcs = Export and call(Export.LoGetVersionInfo),
        allowed = Export and { object = call(Export.LoIsObjectExportAllowed), sensor = call(Export.LoIsSensorExportAllowed),
            ownship = call(Export.LoIsOwnshipExportAllowed) } or nil,
    })
    emit('mission', mt(), nil, mission)
    emit('options', mt(), nil, call(SIM.getMissionOptions))
    emit('description', mt(), nil, { text = call(SIM.getMissionDescription) })
    local inv = {}
    for _, name in ipairs({ 'DCS', 'Sim', 'net', 'Export', 'log', 'lfs' }) do
        local tb = _G[name]
        if type(tb) == 'table' then
            local keys = {}
            for k, v in pairs(tb) do keys[#keys + 1] = tostring(k) .. ':' .. type(v) end
            table.sort(keys)
            inv[name] = keys
        end
    end
    emit('inventory', mt(), nil, inv)
    R.log_i, R.chat_i = 0, 0
    deep_start()
end

local function close(why)
    if not R.f then return end
    emit('bye', mt(), nil, { why = why, os_time = os.time(), clock = clock(),
        result = { red = call(SIM.getMissionResult, 'red'), blue = call(SIM.getMissionResult, 'blue') } })
    R.f:close()
    R.f = nil
    R.deep = nil
end

local function slow(t)
    local now = {}
    now.pause = call(SIM.getPause)
    now.result_red = call(SIM.getMissionResult, 'red')
    now.result_blue = call(SIM.getMissionResult, 'blue')
    now.real = nil
    local ch = H.delta(R.misc, now)
    if ch then emit('sim', t, nil, ch) end
    if net and type(net.get_player_list) == 'function' then
        local ids = call(net.get_player_list) or {}
        local seen = {}
        for _, id in ipairs(ids) do
            seen[id] = true
            local info = call(net.get_player_info, id) or {}
            local stats = {}
            for s = 0, 7 do stats[s] = call(net.get_stat, id, s) end
            info.stats = stats
            info.ipaddr = nil -- never recorded: another person's address
            local flat = H.flat(info, '', {}, 0)
            R.players[id] = R.players[id] or {}
            local d = H.delta(R.players[id], flat)
            if d then emit('player', t, id, d) end
        end
        for id in pairs(R.players) do
            if not seen[id] then emit('playergone', t, id, nil) R.players[id] = nil end
        end
    end
    if type(SIM.getLogHistory) == 'function' then
        local lines, idx = call(SIM.getLogHistory, R.log_i)
        if type(lines) == 'table' and #lines > 0 then emit('log', t, nil, lines) end
        if idx then R.log_i = idx end
    end
    if net and type(net.get_chat_history) == 'function' then
        local lines, idx = call(net.get_chat_history, R.chat_i)
        if type(lines) == 'table' and #lines > 0 then emit('chat', t, nil, lines) end
        if idx then R.chat_i = idx end
    end
end

local function frame()
    if not R.f then return end
    local a = clock()
    local t = mt()
    if R.deep then
        local deep_due = CH.due('deep', t)
        local weap_due = CH.due('weapon', t)
        if deep_due or weap_due then
            local c = CH.by.deep
            -- The share of all units to walk now: deep_hz a second, so each unit once per 1/deep_hz seconds.
            local dt = (c.prev and t > c.prev) and (t - c.prev) or 0
            c.prev = t
            local share = deep_due and (c.hz == 0 and 1 or math.min(1, c.hz * math.max(dt, 1e-3))) or 0
            local res, err = CH.run('deep', deep_run, 'return heat3d_rec and heat3d_rec.tick(' .. H.num(share) .. ') or "no deep"')
            if type(res) == 'string' then out(res) elseif err then emit('error', t, nil, { where = 'deep', err = tostring(err) }) end
        end
    end
    if CH.due('slow', t) then CH.run('slow', slow, t) end
    local now = clock()
    CH.frame(t, (now - a) * 1000, now, C, emit)
    if now - R.flushed >= (C.flush_s or 2) then
        R.f:flush()
        R.flushed = now
    end
end

-- ------------------------------------------------------------------ callbacks: every one DCS names, recorded whole

local cb = {}
local NAMES = {
    'onMissionLoadBegin', 'onMissionLoadProgress', 'onMissionLoadEnd', 'onSimulationStart', 'onSimulationStop',
    'onSimulationPause', 'onSimulationResume', 'onGameEvent', 'onNetConnect', 'onNetMissionChanged', 'onNetMissionEnd',
    'onNetDisconnect', 'onPlayerConnect', 'onPlayerDisconnect', 'onPlayerStart', 'onPlayerStop', 'onPlayerChangeSlot',
    'onPlayerTryConnect', 'onPlayerTrySendChat', 'onPlayerTryChangeSlot', 'onChatMessage', 'onShowRadioMenu',
    'onShowPool', 'onShowGameMenu', 'onShowBriefing', 'onShowChatAll', 'onShowChatTeam', 'onShowChatRead',
    'onShowMessage', 'onTriggerMessage', 'onRadioMessage', 'onRadioCommand',
}
for _, name in ipairs(NAMES) do
    cb[name] = function(...)
        local args, rest, n = { ... }, { select(2, ...) }, select('#', ...)
        if name == 'onPlayerTryConnect' then args[1] = nil end -- the address: never recorded
        pcall(function()
            if name == 'onMissionLoadEnd' or name == 'onSimulationStart' then open(name) end
            if name == 'onGameEvent' then
                emit('game', mt(), nil, { name = args[1], args = rest, n = n - 1 })
            elseif name ~= 'onMissionLoadProgress' or R.f then
                emit('cb', mt(), nil, { name = name, args = args, n = n })
            end
            if name == 'onSimulationStop' then close(name) end
        end)
        -- nothing returned: the call chain goes on as if this hook were not there
    end
end
function cb.onSimulationFrame()
    local ok, err = pcall(frame)
    if not ok and R.f then emit('error', mt(), nil, { where = 'frame', err = tostring(err) }) end
end

SIM.setUserCallbacks(cb)
