-- 3DHeat flight recorder for DCS World: shared helpers (JSON lines, flattening, changes only, rates, cost).
-- Written by `heat3d-dcs recorder install`; part of the recorder in Saved Games\DCS*\Scripts\heat3d-recorder\.
-- The recorder only reads: it never changes the simulation, the mission or another script's state.
-- Loaded by hook.lua and export.lua with dofile (`return H` at the end), and sent ahead of deep.lua into the
-- mission scripting state, where it is wrapped as `local H = (function() ... end)()`.
local H = {}
local type, pairs, tostring, tonumber = type, pairs, tostring, tonumber
local fmt, concat, floor, huge, sort = string.format, table.concat, math.floor, math.huge, table.sort

H.VERSION = 1
H.NULL = setmetatable({}, { __tostring = function() return 'null' end })

local ESC = { ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t' }
local function esc(s)
    return '"' .. (s:gsub('[%c"\\]', function(c) return ESC[c] or fmt('\\u%04x', c:byte()) end)) .. '"'
end
H.esc = esc

local function num(v)
    if v ~= v or v == huge or v == -huge then return 'null' end
    if v == floor(v) and v > -1e15 and v < 1e15 then return fmt('%d', v) end
    return fmt('%.10g', v)
end
H.num = num

--- A DCS object handle ({id_ = n} with a class metatable) to its id as text; set by deep.lua (nil elsewhere).
H.objname = nil

local function isobj(v)
    return H.objname ~= nil and rawget(v, 'id_') ~= nil
end

--- Any Lua value as JSON. Functions and userdata are null; tables nested deeper than 8 are cut.
function H.enc(v, depth)
    local t = type(v)
    if t == 'number' then return num(v) end
    if t == 'string' then return esc(v) end
    if t == 'boolean' then return v and 'true' or 'false' end
    if t ~= 'table' or v == H.NULL then return 'null' end
    if isobj(v) then return esc(H.objname(v)) end
    depth = (depth or 0) + 1
    if depth > 8 then return '"<cut>"' end
    local n, count = #v, 0
    for _ in pairs(v) do count = count + 1 end
    local parts = {}
    if n > 0 and n == count then
        for i = 1, n do parts[i] = H.enc(v[i], depth) end
        return '[' .. concat(parts, ',') .. ']'
    end
    local keys = {}
    for k in pairs(v) do keys[#keys + 1] = tostring(k) end
    sort(keys)
    local byname = {}
    for k, x in pairs(v) do byname[tostring(k)] = x end
    for i, k in ipairs(keys) do parts[i] = esc(k) .. ':' .. H.enc(byname[k], depth) end
    return '{' .. concat(parts, ',') .. '}'
end

--- A value's scalars under dotted keys (`LatLongAlt.Lat`); objects become their id, NaN the text 'nan'.
function H.flat(v, prefix, out, depth)
    local t = type(v)
    if t == 'number' then
        out[prefix] = (v ~= v) and 'nan' or v
    elseif t == 'string' or t == 'boolean' then
        out[prefix] = v
    elseif t == 'table' then
        if isobj(v) then out[prefix] = H.objname(v) return end
        depth = depth or 0
        if depth > 7 then out[prefix] = '<cut>' return end
        local any = false
        for k, x in pairs(v) do
            any = true
            H.flat(x, prefix == '' and tostring(k) or (prefix .. '.' .. tostring(k)), out, depth + 1)
        end
        if not any and prefix ~= '' then out[prefix] = '{}' end
    end
    return out
end

--- What changed from `last` to `now` (both flat); `last` becomes `now`. nil when nothing changed.
function H.delta(last, now)
    local ch, n = {}, 0
    for k, v in pairs(now) do
        if last[k] ~= v then ch[k] = v last[k] = v n = n + 1 end
    end
    for k in pairs(last) do
        if now[k] == nil then ch[k] = H.NULL last[k] = nil n = n + 1 end
    end
    if n == 0 then return nil end
    return ch
end

--- One JSON line: {"k":kind,"t":model time,"id":..,"d":..}.
function H.jline(kind, t, id, d)
    return '{"k":' .. esc(kind) .. ',"t":' .. (t and num(t) or 'null')
        .. (id ~= nil and (',"id":' .. esc(tostring(id))) or '')
        .. (d ~= nil and (',"d":' .. H.enc(d)) or '') .. '}\n'
end

--- The settings: defaults, then Saved Games\DCS*\3DHeat\recorder.lua (a Lua file returning a table).
H.DEFAULTS = {
    enabled = true,
    -- Rates in samples a second; 0 = every simulation frame. `auto` lowers (and raises again, never past these)
    -- a channel's rate while the recorder's own time per frame is over `budget_ms`.
    own_hz = 0,          -- the own aircraft's flight values (Export LoGet* of the fast list)
    own_full_hz = 10,    -- every other LoGet* table of the own aircraft (engines, systems, sensors, payload ...)
    cockpit_hz = 5,      -- cockpit arguments, display texts, the aircraft's draw arguments, devices
    world_hz = 10,       -- every unit's position and attitude (LoGetWorldObjects)
    ballistic_hz = 20,   -- weapons, shells, flares and chaff in flight (LoGetWorldObjects('ballistic'))
    deep_hz = 1,         -- every unit's full state from the mission scripting state (each unit this often)
    weapon_hz = 0,       -- weapons tracked in the mission scripting state (target, speed, launcher)
    slow_hz = 1,         -- players, pause, mission result, log, chat
    auto = true,
    budget_ms = 1.0,
    cockpit_args = 4000, -- cockpit arguments 0 .. n-1
    draw_args = 1000,    -- the own aircraft's draw arguments 0 .. n-1
    indications = 40,    -- list_indication(0 .. n-1)
    devices = 120,       -- GetDevice(1 .. n): radio frequencies, modulation, power
    unit_draw_args = { 0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 28,
        29, 38, 39, 49, 51, 83, 88, 89, 190, 191, 192, 193, 194, 195, 196, 200, 201, 202, 203, 208, 209, 213, 400 },
    deep = true,         -- the mission scripting state, where DCS lets a hook reach it (single-player, own server)
    dir = nil,           -- where recordings go; nil = Saved Games\DCS*\3DHeat\recordings\
    flush_s = 2,
    cost_s = 10,         -- a cost line (and a governor step) this often, seconds
}

function H.config(writedir)
    local c = {}
    for k, v in pairs(H.DEFAULTS) do c[k] = v end
    if writedir and dofile then
        local ok, user = pcall(dofile, writedir .. '3DHeat/recorder.lua')
        if ok and type(user) == 'table' then
            for k, v in pairs(user) do c[k] = v end
        end
    end
    c.dir = c.dir or ((writedir or '') .. '3DHeat/recordings/')
    return c
end

--- A rate as the time between samples (0 = every frame).
function H.period(hz)
    hz = tonumber(hz) or 0
    if hz <= 0 then return 0 end
    return 1 / hz
end

--- Channels with rates, their cost, and the governor that keeps the recorder within its budget.
--- `clock` is os.clock where there is one (wall time of this process' CPU), else nil (no cost, no governor).
function H.channels(conf, names, clock)
    local R = { list = {}, by = {}, clock = clock, frames = 0, win = {}, since = nil, quiet = 0 }
    for _, n in ipairs(names) do
        local hz = tonumber(conf[n .. '_hz']) or 0
        local c = { name = n, max = hz, hz = hz, last = nil, ms = 0, calls = 0 }
        R.list[#R.list + 1] = c
        R.by[n] = c
    end
    --- Whether channel `n` is due at model time t (and marks it done).
    function R.due(n, t)
        local c = R.by[n]
        local p = H.period(c.hz)
        if c.last == nil or p == 0 or t - c.last >= p - 1e-6 or t < c.last then
            c.last = t
            return true
        end
        return false
    end
    function R.run(n, f, ...)
        if not clock then return f(...) end
        local c = R.by[n]
        local a = clock()
        local r1, r2 = f(...)
        c.ms = c.ms + (clock() - a) * 1000
        c.calls = c.calls + 1
        return r1, r2
    end
    --- Called once a frame with the frame's own recorder time (ms): every 10 s a cost line and the governor's step.
    function R.frame(t, ms, real, conf2, emit)
        R.frames = R.frames + 1
        R.win[#R.win + 1] = ms
        R.since = R.since or real
        if real - R.since < (conf.cost_s or 10) then return end
        local w = R.win
        sort(w)
        local sum = 0
        for i = 1, #w do sum = sum + w[i] end
        local avg = sum / #w
        local d = { frames = #w, seconds = real - R.since, fps = #w / math.max(real - R.since, 1e-3), avg_ms = avg,
            p50_ms = w[math.max(1, floor(#w * 0.5))], p99_ms = w[math.max(1, floor(#w * 0.99))], max_ms = w[#w],
            budget_ms = conf.budget_ms, channels = {} }
        for _, c in ipairs(R.list) do
            d.channels[c.name] = { hz = c.hz, max_hz = c.max, ms = c.ms, calls = c.calls }
        end
        emit('cost', t, nil, d)
        if conf.auto and clock then
            if avg > conf.budget_ms then
                local worst
                for _, c in ipairs(R.list) do
                    if c.ms > 0 and (worst == nil or c.ms > worst.ms) and (c.hz == 0 or c.hz > 1) then worst = c end
                end
                if worst then
                    local old = worst.hz
                    worst.hz = (old == 0) and math.max(1, math.min(30, floor(d.fps / 2))) or math.max(1, old / 2)
                    emit('rate', t, nil, { channel = worst.name, from = old, to = worst.hz, why = 'over budget', avg_ms = avg })
                end
                R.quiet = 0
            elseif avg < conf.budget_ms / 3 then
                R.quiet = R.quiet + 1
                if R.quiet >= 3 then
                    for _, c in ipairs(R.list) do
                        if c.hz ~= c.max and c.hz > 0 then
                            local old = c.hz
                            c.hz = (c.max == 0) and ((old * 2 >= d.fps) and 0 or old * 2) or math.min(c.max, old * 2)
                            emit('rate', t, nil, { channel = c.name, from = old, to = c.hz, why = 'under budget', avg_ms = avg })
                            break
                        end
                    end
                    R.quiet = 0
                end
            else
                R.quiet = 0
            end
        end
        for _, c in ipairs(R.list) do c.ms = 0 c.calls = 0 end
        R.win = {}
        R.since = real
    end
    return R
end

return H
