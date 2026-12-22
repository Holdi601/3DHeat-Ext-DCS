-- 3DHeat flight recorder for DCS World: the mission scripting side (Saved Games\DCS*\Scripts\heat3d-recorder\deep.lua).
-- Sent by hook.lua into the mission scripting state, after common.lua (as `H`). It only reads:
--   * world.addEventHandler: every world event, whole (a listener; it changes nothing)
--   * every unit, group, static object, airbase, weapon in flight: each get*/is*/has* function its class has
--     (found at run time, so a DCS update's new functions are recorded too) that answers without arguments,
--     their controllers' likewise (hasTask, getDetectedTargets ...), the draw arguments named in recorder.lua,
--     the user flags the mission uses, the map marks
-- The hook calls heat3d_rec.tick(share) every frame: it walks `share` of all objects (so each one about deep_hz
-- times a second), every tracked weapon, and returns the lines (JSON, values that changed only) to the hook,
-- which writes them. Nothing here writes a file (the mission scripting state has no io).
heat3d_rec = heat3d_rec or {}
local D = heat3d_rec
if D.ready then return 'heat3d-deep again' end

local pairs, ipairs, type, pcall, tostring, rawget, getmetatable = pairs, ipairs, type, pcall, tostring, rawget, getmetatable
local floor, ceil, sort, concat = math.floor, math.ceil, table.sort, table.concat

D.H = H
D.buf = {}
D.last = {}      -- id -> flat state last written
D.refs = {}      -- id_ -> true once its ref line is written
D.types = {}     -- type name -> true once its desc is written
D.methods = {}   -- class -> list of method names
D.bad = {}       -- class.method -> true: needs arguments or fails
D.all = {}       -- every object walked, in a stable order
D.cursor = 1
D.weapons = {}   -- id_ -> weapon handle
D.rebuilt = -1e9
D.flags = {}
D.unit_draw_args = D.unit_draw_args or H.DEFAULTS.unit_draw_args

local function now() return timer.getTime() end
local function push(kind, id, d)
    local line = H.jline(kind, now(), id, d) -- first: writing it may add ref lines
    D.buf[#D.buf + 1] = line
end

local CLASSNAME = {}
for _, c in ipairs({ 'Unit', 'Group', 'StaticObject', 'Airbase', 'Weapon', 'SceneryObject', 'Controller', 'Spot', 'Warehouse' }) do
    if type(_G[c]) == 'table' then CLASSNAME[_G[c]] = c end
end
local function classof(o)
    local m = getmetatable(o)
    local guard = 0
    while m and guard < 10 do
        if CLASSNAME[m] then return CLASSNAME[m], getmetatable(o) end
        m = rawget(m, 'parentClass_')
        guard = guard + 1
    end
    return 'Object', getmetatable(o)
end

--- An object handle as its id (the runtime id, the same as the export side's object id), with a `ref` line the
--- first time: its class, name, type, coalition, country, player.
H.objname = function(o)
    local id = rawget(o, 'id_')
    if id == nil then return '?' end
    if not D.refs[id] then
        D.refs[id] = true
        local cls = classof(o)
        local r = { class = cls }
        local get = function(f) local ok, v = pcall(f, o) if ok then return v end end
        if cls ~= 'Controller' and cls ~= 'Warehouse' and cls ~= 'Spot' then
            r.name = get(o.getName)
            r.type = get(o.getTypeName)
            r.category = get(o.getCategory)
            if cls == 'Unit' or cls == 'Weapon' or cls == 'StaticObject' or cls == 'Airbase' then
                r.coalition = get(o.getCoalition)
                r.country = get(o.getCountry)
            end
            if cls == 'Unit' then
                r.player = get(o.getPlayerName)
                r.callsign = get(o.getCallsign)
                r.number = get(o.getNumber)
                local g = get(o.getGroup)
                if g then local ok, gn = pcall(g.getName, g) r.group = ok and gn or nil end
                local ok, mid = pcall(o.getID, o)
                r.mission_id = ok and mid or nil
            end
        end
        local line = H.jline('ref', now(), id, r)
        D.buf[#D.buf + 1] = line
    end
    return tostring(id)
end

--- Every get*/is*/has* function a class (and its parents) has, found by walking its tables.
local SKIP = { getController = true, getDesc = true, getByName = true, getDrawArgumentValue = true, getUnit = true,
    getWarehouse = true, getNearestCargos = true, getNearestCargosForAircraft = true, isTargetDetected = true,
    getDescByName = true, hasAttribute = true, getAttributes = true }
local function methods(o)
    local cls, mt = classof(o)
    local key = mt or cls
    local list = D.methods[key]
    if list then return list, cls end
    list = {}
    local seen = {}
    local c = mt
    local guard = 0
    while type(c) == 'table' and guard < 10 do
        for k, f in pairs(c) do
            if type(k) == 'string' and type(f) == 'function' and not seen[k] and not SKIP[k]
                and (k:match('^get') or k:match('^is') or k:match('^has')) then
                seen[k] = true
                list[#list + 1] = k
            end
        end
        c = rawget(c, 'parentClass_')
        guard = guard + 1
    end
    sort(list)
    D.methods[key] = list
    return list, cls
end

local function ask(o, prefix, out)
    local list, cls = methods(o)
    for _, name in ipairs(list) do
        local key = cls .. '.' .. name
        if not D.bad[key] then
            local ok, a, b = pcall(o[name], o)
            if ok then
                if a ~= nil then
                    -- an ammo or sensor entry's whole description is written once per type (desc line), here its name
                    if type(a) == 'table' and (name == 'getAmmo' or name == 'getSensors') then
                        local slim = {}
                        H.flat(a, '', slim, 0)
                        for k, v in pairs(slim) do
                            if k:match('%.desc%.') and not k:match('%.desc%.typeName$') and not k:match('%.desc%.displayName$') then
                                slim[k] = nil
                            end
                        end
                        for k, v in pairs(slim) do out[prefix .. name .. '.' .. k] = v end
                    else
                        H.flat(a, prefix .. name, out, 0)
                    end
                end
                if b ~= nil then H.flat(b, prefix .. name .. '#2', out, 0) end
            else
                D.bad[key] = true
                push('fail', nil, { fn = key, err = tostring(a) })
            end
        end
    end
end

local function describe_type(o, cls)
    local ok, tn = pcall(o.getTypeName, o)
    if not ok or tn == nil or D.types[cls .. ':' .. tn] then return end
    D.types[cls .. ':' .. tn] = true
    local ok2, desc = pcall(o.getDesc, o)
    if ok2 and desc then push('desc', nil, { class = cls, type = tn, desc = desc }) end
    if cls == 'Unit' then
        local ok3, ammo = pcall(o.getAmmo, o)
        if ok3 and ammo then push('ammodesc', nil, { type = tn, ammo = ammo }) end
        local ok4, sensors = pcall(o.getSensors, o)
        if ok4 and sensors then push('sensordesc', nil, { type = tn, sensors = sensors }) end
    end
end

--- One object's whole state, written as what changed since its last line.
local function walk(o, kind)
    local okx, exists = pcall(o.isExist, o)
    local id = rawget(o, 'id_')
    if not okx or exists == false then
        if D.last[id] then push('gone', H.objname(o), nil) D.last[id] = nil end
        return false
    end
    local cls = classof(o)
    describe_type(o, cls)
    local flat = {}
    ask(o, '', flat)
    if cls == 'Unit' or cls == 'Group' then
        local okc, ctrl = pcall(o.getController, o)
        if okc and ctrl then ask(ctrl, 'ctrl.', flat) end
    end
    if cls == 'Unit' and D.unit_draw_args then
        for _, a in ipairs(D.unit_draw_args) do
            local ok, v = pcall(o.getDrawArgumentValue, o, a)
            if ok and type(v) == 'number' then flat['draw.' .. a] = v end
        end
    end
    if cls == 'Airbase' then
        local okw, wh = pcall(o.getWarehouse, o)
        if okw and wh then
            local oki, inv = pcall(wh.getInventory, wh)
            if oki and inv then H.flat(inv, 'warehouse', flat, 0) end
        end
    end
    local name = H.objname(o)
    local first = D.last[id] == nil
    D.last[id] = D.last[id] or {}
    local ch = H.delta(D.last[id], flat)
    if ch then push(first and 'new' or kind, name, ch) end
    return true
end

local function rebuild()
    local list, seen = {}, {}
    local function add(o)
        local id = o and rawget(o, 'id_')
        if id and not seen[id] then seen[id] = true list[#list + 1] = o end
    end
    for _, side in ipairs({ 0, 1, 2 }) do
        local ok, groups = pcall(coalition.getGroups, side)
        if ok and groups then
            for _, g in ipairs(groups) do
                add(g)
                local oku, units = pcall(g.getUnits, g)
                if oku and units then for _, u in ipairs(units) do add(u) end end
            end
        end
        local oks, statics = pcall(coalition.getStaticObjects, side)
        if oks and statics then for _, s in ipairs(statics) do add(s) end end
    end
    local oka, bases = pcall(world.getAirbases)
    if oka and bases then for _, b in ipairs(bases) do add(b) end end
    D.all = list
    if D.cursor > #list then D.cursor = 1 end
end

local function flags(marks)
    local now_ = {}
    for name in pairs(D.flags) do
        local ok, v = pcall(trigger.misc.getUserFlag, name)
        if ok then now_[tostring(name)] = v end
    end
    D.flaglast = D.flaglast or {}
    local ch = H.delta(D.flaglast, now_)
    if ch then push('flags', nil, ch) end
    local okm, panels = pcall(world.getMarkPanels)
    if marks and okm and panels then
        local flat = H.flat(panels, '', {}, 0)
        D.marklast = D.marklast or {}
        local mch = H.delta(D.marklast, flat)
        if mch then push('marks', nil, mch) end
    end
end

--- The user flags the mission's triggers use: every value under a key `flag` in env.mission's trigger tables.
local function find_flags(v, depth)
    if type(v) ~= 'table' or depth > 12 then return end
    for k, x in pairs(v) do
        if (k == 'flag' or k == 'flag_name' or k == 'flagName') and (type(x) == 'string' or type(x) == 'number') then
            D.flags[x] = true
        else
            find_flags(x, depth + 1)
        end
    end
end

-- ------------------------------------------------------------------ events

local EVNAME = {}
for k, v in pairs(world.event or {}) do EVNAME[v] = k end

D.handler = {}
function D.handler:onEvent(e)
    pcall(function()
        local d = { name = EVNAME[e.id] or tostring(e.id) }
        for k, v in pairs(e) do d[k] = v end
        -- where the objects were and how alive they were at this moment
        for _, f in ipairs({ 'initiator', 'target', 'weapon', 'object' }) do
            local o = e[f]
            if type(o) == 'table' and rawget(o, 'id_') then
                local ok, p = pcall(o.getPoint, o)
                if ok then d[f .. '_point'] = p end
                local okl, life = pcall(o.getLife, o)
                if okl then d[f .. '_life'] = life end
                local okd, desc = pcall(o.getDesc, o)
                if okd and type(desc) == 'table' then d[f .. '_life0'] = desc.life end
            end
        end
        if type(e.weapon) == 'table' and rawget(e.weapon, 'id_') then D.weapons[rawget(e.weapon, 'id_')] = e.weapon end
        push('event', nil, d)
    end)
end

-- ------------------------------------------------------------------ the tick

function D.tick(share)
    local t = now()
    if t - D.rebuilt >= 5 then
        rebuild()
        D.rebuilt = t
        flags(true)
    else
        flags(false)
    end
    local n = #D.all
    local todo = (share and share > 0) and math.min(n, ceil(n * share)) or 0
    for _ = 1, todo do
        local o = D.all[D.cursor]
        D.cursor = D.cursor + 1
        if D.cursor > n then D.cursor = 1 end
        if o then walk(o, 'state') end
    end
    for id, w in pairs(D.weapons) do
        if not walk(w, 'weapon') then D.weapons[id] = nil end
    end
    local s = concat(D.buf)
    D.buf = {}
    return s
end

-- ------------------------------------------------------------------ start: the environment, then listen

do
    local inv = {}
    for name, v in pairs(_G) do
        if type(name) == 'string' and name ~= '_G' and name ~= 'heat3d_rec' then
            if type(v) == 'table' then
                local keys = {}
                for k, x in pairs(v) do
                    if type(x) == 'table' and type(k) == 'string' and k:match('^%u') then
                        local sub = {}
                        for k2, x2 in pairs(x) do sub[#sub + 1] = tostring(k2) .. ':' .. type(x2) .. (type(x2) == 'number' and ('=' .. tostring(x2)) or '') end
                        sort(sub)
                        keys[#keys + 1] = tostring(k) .. ':{' .. concat(sub, ',') .. '}'
                    else
                        keys[#keys + 1] = tostring(k) .. ':' .. type(x) .. (type(x) == 'number' and ('=' .. tostring(x)) or '')
                    end
                end
                sort(keys)
                inv[name] = keys
            else
                inv[name] = type(v)
            end
        end
    end
    push('inventory', nil, inv)
    if env and env.mission then
        find_flags(env.mission.trigrules, 0)
        find_flags(env.mission.trig, 0)
        push('env', nil, { theatre = env.mission.theatre, date = env.mission.date, start_time = env.mission.start_time,
            sortie = env.mission.sortie, flags = (function() local l = {} for k in pairs(D.flags) do l[#l + 1] = tostring(k) end sort(l) return l end)() })
    end
    push('time', nil, { time0 = timer.getTime0 and timer.getTime0(), abs = timer.getAbsTime and timer.getAbsTime() })
    world.addEventHandler(D.handler)
    D.ready = true
end

return 'heat3d-deep ' .. tostring(H.VERSION)
