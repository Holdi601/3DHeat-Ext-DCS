-- 3DHeat flight recorder for DCS World: the export side (Saved Games\DCS*\Scripts\heat3d-recorder\export.lua).
-- Loaded by one line at the end of Saved Games\DCS*\Scripts\Export.lua; the export functions defined before it
-- (Tacview, SRS, other tools) keep running: each of ours calls the one it replaces.
-- It only reads (LoGet*, LoIs*, GetDevice(n):get_*/is_*, list_indication): it never sets anything.
-- Writes <dir>\<date>-<time>-export.h3r: JSON lines ({"k":..,"t":..,"id":..,"d":..}, values that changed only)
-- and, for positions, tab lines:
--   w <t> <id> <lat> <lon> <alt> <heading> <pitch> <bank> <x> <y> <z>   a unit (LoGetWorldObjects), radians, metres
--   b <t> <id> ... the same for a weapon, shell, flare or chaff in flight (LoGetWorldObjects('ballistic'))
local lfs = lfs or require('lfs')
local W = lfs.writedir()
local H = dofile(W .. 'Scripts/heat3d-recorder/common.lua')
local C = H.config(W)
if not C.enabled then return end

local fmt, concat, pairs, type, pcall, tostring = string.format, table.concat, pairs, type, pcall, tostring
local clock = os.clock
local num = H.num

local R = { f = nil, last = {}, pos = {}, seen = {}, bpos = {}, bseen = {}, fails = {}, flushed = 0 }

-- The own aircraft's values asked every frame (or at own_hz); every other LoGet* without arguments at own_full_hz.
local FAST = {
    LoGetSelfData = true, LoGetIndicatedAirSpeed = true, LoGetTrueAirSpeed = true, LoGetMachNumber = true,
    LoGetAngleOfAttack = true, LoGetAngleOfSideSlip = true, LoGetAccelerationUnits = true, LoGetVerticalVelocity = true,
    LoGetADIPitchBankYaw = true, LoGetAltitudeAboveSeaLevel = true, LoGetAltitudeAboveGroundLevel = true,
    LoGetRadarAltimeter = true, LoGetMagneticYaw = true, LoGetVectorVelocity = true, LoGetAngularVelocity = true,
    LoGetVectorWindVelocity = true, LoGetSlipBallPosition = true, LoGetGlideDeviation = true, LoGetSideDeviation = true,
    LoGetBasicAtmospherePressure = true, LoGetHeightWithObjects = true, LoGetCameraPosition = true, LoGetInAir = true,
    LoGetModelTimeAcceleration = true, LoGetShakeAmplitude = true,
}
-- Asked otherwise (they take arguments, or are the world lists, or only say what the header says).
local NOT = {
    LoGetObjectById = true, LoGetNameByType = true, LoGetWindAtPoint = true, LoGetAircraftDrawArgumentValue = true,
    LoGetWorldObjects = true, LoGetModelTime = true, LoGetVersionInfo = true, LoGetMissionStartTime = true,
    LoGetPilotName = true, LoGetPlayerPlaneId = true,
}
-- Device functions asked of GetDevice(1 .. n) (radios, ...), where a device has them.
local DEVFN = { 'get_frequency', 'get_modulation', 'is_on', 'get_power', 'get_volume', 'get_channel', 'get_mode' }

local function out(s)
    if R.f then R.f:write(s) end
end
local function emit(kind, t, id, d) out(H.jline(kind, t, id, d)) end

local function call(f, ...)
    if type(f) ~= 'function' then return nil end
    local ok, a, b = pcall(f, ...)
    if ok then return a, b end
    return nil
end

--- Every LoGet* function the export state has, found by name: a new one in a DCS update is recorded too.
local function getters()
    local fast, full = {}, {}
    for name, f in pairs(_G) do
        if type(name) == 'string' and type(f) == 'function' and name:match('^LoGet') and not NOT[name] then
            if FAST[name] then fast[#fast + 1] = name else full[#full + 1] = name end
        end
    end
    table.sort(fast)
    table.sort(full)
    return fast, full
end

local function inventory()
    local inv = {}
    for name, v in pairs(_G) do
        if type(name) == 'string' then
            local t = type(v)
            if t == 'table' and name ~= '_G' and name ~= 'package' then
                local keys = {}
                for k, x in pairs(v) do keys[#keys + 1] = tostring(k) .. ':' .. type(x) end
                table.sort(keys)
                inv[name] = keys
            else
                inv[name] = t
            end
        end
    end
    return inv
end

--- Asks each function and writes what changed (one JSON line per channel).
local function ask(kind, t, names)
    local now = {}
    for _, name in ipairs(names) do
        if (R.fails[name] or 0) < 3 then
            local ok, v = pcall(_G[name])
            if ok then
                if v ~= nil then H.flat(v, name:sub(6), now, 0) end
            else
                R.fails[name] = (R.fails[name] or 0) + 1
                if R.fails[name] == 3 then emit('fail', t, nil, { fn = name, err = tostring(v) }) end
            end
        end
    end
    R.last[kind] = R.last[kind] or {}
    local ch = H.delta(R.last[kind], now)
    if ch then emit(kind, t, nil, ch) end
end

local function cockpit(t)
    local now = {}
    local dev0 = call(GetDevice, 0)
    if dev0 then
        for i = 0, (C.cockpit_args or 0) - 1 do
            local ok, v = pcall(dev0.get_argument_value, dev0, i)
            if ok and v ~= nil then now['arg.' .. i] = v end
        end
    end
    if type(list_indication) == 'function' then
        for i = 0, (C.indications or 0) - 1 do
            local ok, v = pcall(list_indication, i)
            if ok and type(v) == 'string' and v ~= '' then now['ind.' .. i] = v end
        end
    end
    if type(LoGetAircraftDrawArgumentValue) == 'function' then
        for i = 0, (C.draw_args or 0) - 1 do
            local ok, v = pcall(LoGetAircraftDrawArgumentValue, i)
            if ok and type(v) == 'number' then now['draw.' .. i] = v end
        end
    end
    if type(GetDevice) == 'function' then
        for n = 1, (C.devices or 0) do
            local ok, dev = pcall(GetDevice, n)
            if ok and dev then
                for _, fn in ipairs(DEVFN) do
                    local f = dev[fn]
                    if type(f) == 'function' then
                        local ok2, v = pcall(f, dev)
                        if ok2 and v ~= nil and type(v) ~= 'table' and type(v) ~= 'userdata' then now['dev.' .. n .. '.' .. fn] = v end
                    end
                end
            end
        end
    end
    R.last.cockpit = R.last.cockpit or {}
    local ch = H.delta(R.last.cockpit, now)
    if ch then emit('cockpit', t, nil, ch) end
end

-- The parts of a world object written on its tab line, not in its JSON line.
local HOT = { LatLongAlt = true, Heading = true, Pitch = true, Bank = true, Position = true, PositionAsMatrix = true }

local function world(t, kind, objs, posmap, seen, tag)
    if type(objs) ~= 'table' then return end
    local now = {}
    for id, o in pairs(objs) do
        now[id] = true
        local lla, p = o.LatLongAlt or {}, o.Position or {}
        local line = fmt('%s\t%s\t%s\t%.9f\t%.9f\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n', tag, num(t), tostring(id),
            lla.Lat or 0, lla.Long or 0, num(lla.Alt or 0), num(o.Heading or 0), num(o.Pitch or 0), num(o.Bank or 0),
            num(p.x or 0), num(p.y or 0), num(p.z or 0))
        local key = line:sub(#tag + #num(t) + 3)
        if posmap[id] ~= key then
            posmap[id] = key
            out(line)
        end
        local flat = {}
        for k, v in pairs(o) do
            if not HOT[k] then H.flat(v, k, flat, 1) end
        end
        if o.PositionAsMatrix and not seen[id] then H.flat(o.PositionAsMatrix, 'PositionAsMatrix', flat, 1) end
        seen[id] = seen[id] or {}
        local ch = H.delta(seen[id], flat)
        if ch then emit(kind, t, id, ch) end
    end
    for id in pairs(posmap) do
        if not now[id] then
            emit(kind .. 'gone', t, id, nil)
            posmap[id] = nil
            seen[id] = nil
        end
    end
end

local CH = H.channels(C, { 'own', 'own_full', 'cockpit', 'world', 'ballistic' }, clock)
local FAST_LIST, FULL_LIST

local function start()
    local dir = C.dir
    if lfs.mkdir then
        pcall(lfs.mkdir, W .. '3DHeat')
        pcall(lfs.mkdir, dir)
    end
    R.f = io.open(dir .. os.date('%Y%m%d-%H%M%S') .. '-export.h3r', 'ab')
    if not R.f then return end
    R.f:setvbuf('full', 1048576)
    FAST_LIST, FULL_LIST = getters()
    emit('hello', call(LoGetModelTime), nil, {
        side = 'export', version = H.VERSION, os_time = os.time(), os_date = os.date('!%Y-%m-%dT%H:%M:%SZ'), clock = clock(),
        dcs = call(LoGetVersionInfo), mission_start = call(LoGetMissionStartTime), pilot = call(LoGetPilotName),
        plane = call(LoGetPlayerPlaneId), net = call(LoGetNetIsRunning) or false,
        allowed = { object = call(LoIsObjectExportAllowed), sensor = call(LoIsSensorExportAllowed),
            ownship = call(LoIsOwnshipExportAllowed) },
        config = C, fast = FAST_LIST, full = FULL_LIST,
    })
    emit('inventory', call(LoGetModelTime), nil, inventory())
    R.real0 = clock()
end

local function frame()
    if not R.f then return end
    local a = clock()
    local t = call(LoGetModelTime) or 0
    if CH.due('own', t) then CH.run('own', ask, 'own', t, FAST_LIST) end
    if CH.due('own_full', t) then CH.run('own_full', ask, 'own_full', t, FULL_LIST) end
    if CH.due('cockpit', t) then CH.run('cockpit', cockpit, t) end
    if CH.due('world', t) then
        CH.run('world', function() world(t, 'o', call(LoGetWorldObjects), R.pos, R.seen, 'w') end)
    end
    if CH.due('ballistic', t) then
        CH.run('ballistic', function() world(t, 'bo', call(LoGetWorldObjects, 'ballistic'), R.bpos, R.bseen, 'b') end)
    end
    local now = clock()
    CH.frame(t, (now - a) * 1000, now, C, emit)
    if now - R.flushed >= (C.flush_s or 2) then
        R.f:flush()
        R.flushed = now
    end
end

local function stop()
    if not R.f then return end
    emit('bye', call(LoGetModelTime), nil, { os_time = os.time(), clock = clock() })
    R.f:close()
    R.f = nil
end

-- Chained: ours first, then whatever was there before (each guarded, so one failing never stops the other).
local prevStart, prevStop, prevAfter = LuaExportStart, LuaExportStop, LuaExportAfterNextFrame
function LuaExportStart()
    pcall(start)
    if prevStart then prevStart() end
end
function LuaExportStop()
    pcall(stop)
    if prevStop then prevStop() end
end
function LuaExportAfterNextFrame()
    local ok, err = pcall(frame)
    if not ok and R.f then emit('error', nil, nil, { where = 'frame', err = tostring(err) }) end
    if prevAfter then prevAfter() end
end
