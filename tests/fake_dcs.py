"""
A made-up DCS for the recorder's tests: the export state, the hook (GameGUI) state and the mission scripting state
as three Lua runtimes (lupa, LuaJIT = Lua 5.1 as in DCS), with the functions the recorder calls answering about
three invented units on a model clock the test moves. Nothing here comes from DCS: the names, numbers and classes
are written for the test (the class mechanism follows the shape the recorder expects, `parentClass_`).
"""

from __future__ import annotations

import os
from pathlib import Path

SCRIPTING = r"""
local LuaClass = { __index = function(class, k) local p = rawget(class, 'parentClass_') if p then return p[k] end error('Function ' .. k .. ' not found') end }
local void = { className_ = 'void' }
function class(tbl, parent) parent = parent or void tbl.__index = tbl tbl.parentClass_ = parent setmetatable(tbl, LuaClass) end
Object, Unit, Group, StaticObject, Airbase, Weapon, Controller, Warehouse = {}, {}, {}, {}, {}, {}, {}, {}
class(Object) class(Unit, Object) class(Group) class(StaticObject, Object) class(Airbase, Object) class(Weapon, Object)
class(Controller) class(Warehouse)
function obj(cls, id) return setmetatable({ id_ = id }, cls) end
-- the invented world: ids are the same on both sides, as the recorder expects
U = {
  [101] = { name = 'Red-1', type = 'Fighter-A', cat = 0, coal = 1, life = 20, life0 = 20, x = -280000, y = 3000, z = 640000, fuel = 0.8, air = true, group = 201 },
  [102] = { name = 'Blue-Tank', type = 'Tank-B', cat = 2, coal = 2, life = 10, life0 = 10, x = -281000, y = 20, z = 641000, fuel = 1, air = false, group = 202 },
  [103] = { name = 'Me', type = 'Fighter-C', cat = 0, coal = 2, life = 20, life0 = 20, x = -282000, y = 2500, z = 642000, fuel = 0.6, air = true, group = 203, player = 'Tester' },
}
G = { [201] = { name = 'Red flight', units = { 101 } }, [202] = { name = 'Blue armour', units = { 102 } }, [203] = { name = 'Blue flight', units = { 103 } } }
W = {}
FLAGS = { ['5'] = 0 }
local u = function(self) return U[self.id_] end
function Object.isExist(self) local x = U[self.id_] or W[self.id_] return x ~= nil and not x.dead end
function Object.getName(self) return (U[self.id_] or W[self.id_]).name end
function Object.getTypeName(self) return (U[self.id_] or W[self.id_]).type end
function Object.getCategory(self) return (U[self.id_] or W[self.id_]).cat end
function Object.getPoint(self) local x = U[self.id_] or W[self.id_] return { x = x.x, y = x.y, z = x.z } end
function Object.getPosition(self) local x = U[self.id_] or W[self.id_] return { p = { x = x.x, y = x.y, z = x.z }, x = { x = 1, y = 0, z = 0 }, y = { x = 0, y = 1, z = 0 }, z = { x = 0, y = 0, z = 1 } } end
function Object.getVelocity(self) return { x = 100, y = 0, z = 0 } end
function Object.getDesc(self) local x = U[self.id_] or W[self.id_] return { life = x.life0, typeName = x.type, attributes = { Planes = true } } end
function Object.hasAttribute(self, a) return false end
function Unit.getLife(self) return u(self).life end
function Unit.getLife0(self) return self:getDesc().life end
function Unit.getFuel(self) return u(self).fuel end
function Unit.inAir(self) return u(self).air end
function Unit.isActive(self) return true end
function Unit.getPlayerName(self) return u(self).player end
function Unit.getCoalition(self) return u(self).coal end
function Unit.getCountry(self) return u(self).coal == 1 and 0 or 2 end
function Unit.getID(self) return self.id_ + 1000 end
function Unit.getNumber(self) return 1 end
function Unit.getCallsign(self) return 'Enfield11' end
function Unit.getGroup(self) return obj(Group, u(self).group) end
function Unit.getAmmo(self) return { { count = u(self).ammo or 2, desc = { typeName = 'Missile-X', displayName = 'Missile X', warhead = { mass = 7 } } } } end
function Unit.getSensors(self) return { [1] = { { type = 1, typeName = 'Radar-Q' } } } end
function Unit.getRadar(self) if self.id_ == 101 then return true, obj(Unit, 103) end return false end
function Unit.getController(self) return obj(Controller, self.id_) end
function Unit.getDrawArgumentValue(self, a) if a == 0 then return u(self).air and 0 or 1 end return 0 end
function Controller.hasTask(self) return true end
function Controller.isTargetDetected(self, t) return false end
function Controller.getDetectedTargets(self)
  if self.id_ == 101 and SEEN then return { { object = obj(Unit, 103), visible = true, type = true, distance = true } } end
  return {}
end
function Group.getUnits(self) local l = {} for _, id in ipairs(G[self.id_].units) do l[#l + 1] = obj(Unit, id) end return l end
function Group.getName(self) return G[self.id_].name end
function Group.getID(self) return self.id_ end
function Group.getSize(self) return #G[self.id_].units end
function Group.getController(self) return obj(Controller, self.id_) end
function Group.isExist(self) return true end
function Weapon.getTarget(self) return obj(Unit, W[self.id_].target) end
function Weapon.getLauncher(self) return obj(Unit, W[self.id_].launcher) end
coalition = {
  getGroups = function(side) local l = {} for id, g in pairs(G) do if U[g.units[1]].coal == side then l[#l + 1] = obj(Group, id) end end table.sort(l, function(a, b) return a.id_ < b.id_ end) return l end,
  getStaticObjects = function(side) return {} end,
}
world = { event = { S_EVENT_SHOT = 1, S_EVENT_HIT = 2, S_EVENT_DEAD = 8, S_EVENT_BIRTH = 15 }, eventHandlers = {} }
function world.addEventHandler(h) world.eventHandlers[h] = h end
function world.onEvent(e) for _, h in pairs(world.eventHandlers) do h:onEvent(e) end end
function world.getAirbases() return {} end
function world.getMarkPanels() return {} end
timer = { getTime = function() return MT() end, getTime0 = function() return 0 end, getAbsTime = function() return 28800 + MT() end }
trigger = { misc = { getUserFlag = function(n) return FLAGS[tostring(n)] or 0 end } }
env = { mission = { theatre = 'Caucasus', trigrules = { { actions = { { flag = '5', predicate = 'a_set_flag' } } } }, date = { Day = 1, Month = 6, Year = 2011 }, start_time = 28800, sortie = 'Test sortie' } }
os, io, lfs, require, package = nil, nil, nil, nil, nil   -- as DCS's MissionScripting.lua leaves the state
"""

EXPORT = r"""
-- the units' places: latitude and longitude near the Caucasus origin, moved by the test
P = {
  [101] = { lat = 42.10, lon = 42.10, alt = 3000, hdg = 1.0 },
  [102] = { lat = 42.11, lon = 42.12, alt = 20, hdg = 0.5 },
  [103] = { lat = 42.12, lon = 42.14, alt = 2500, hdg = 2.0 },
}
local level = { [101] = { level1 = 1, level2 = 1, level3 = 1, level4 = 2 }, [102] = { level1 = 2, level2 = 17, level3 = 1, level4 = 3 }, [103] = { level1 = 1, level2 = 1, level3 = 1, level4 = 5 } }
local names = { [101] = 'Fighter-A', [102] = 'Tank-B', [103] = 'Fighter-C' }
local unit = { [101] = 'Red-1', [102] = 'Blue-Tank', [103] = 'Me' }
local coal = { [101] = 1, [102] = 2, [103] = 2 }
BALL = {}
function LoGetWorldObjects(kind)
  local src = kind == 'ballistic' and BALL or P
  local l = {}
  for id, p in pairs(src) do
    if kind == 'ballistic' then
      l[id] = { Name = p.shell and 'Shell-X' or 'Missile-X', Type = { level1 = 4, level2 = p.shell and 6 or 4, level3 = 7, level4 = 1 }, LatLongAlt = { Lat = p.lat, Long = p.lon, Alt = p.alt }, Heading = p.hdg, Pitch = 0, Bank = 0, Position = { x = 0, y = p.alt, z = 0 }, Coalition = 'Enemies', CoalitionID = 1, Country = 0, Flags = { Born = true } }
    elseif not p.dead then
      l[id] = { Name = names[id], Type = level[id], LatLongAlt = { Lat = p.lat, Long = p.lon, Alt = p.alt }, Heading = p.hdg, Pitch = 0.05, Bank = 0.1,
        Position = { x = -280000 + id, y = p.alt, z = 640000 + id }, Coalition = coal[id] == 1 and 'Enemies' or 'Allies', CoalitionID = coal[id],
        Country = coal[id] == 1 and 0 or 2, UnitName = unit[id], GroupName = 'group ' .. id, Flags = { Human = id == 103, Born = true, RadarActive = id == 101 } }
    end
  end
  return l
end
function LoGetModelTime() return MT() end
function LoGetVersionInfo() return { ProductName = 'Test', FileVersion = { 1, 2, 3, 4 } } end
function LoGetMissionStartTime() return 28800 end
function LoGetPilotName() return 'Tester' end
function LoGetPlayerPlaneId() return 103 end
function LoIsObjectExportAllowed() return true end
function LoIsSensorExportAllowed() return true end
function LoIsOwnshipExportAllowed() return true end
function LoGetSelfData() local p = P[103] return { Name = 'Fighter-C', UnitName = 'Me', GroupName = 'group 103', CoalitionID = 2, Country = 2, Type = level[103], LatLongAlt = { Lat = p.lat, Long = p.lon, Alt = p.alt }, Heading = p.hdg, Pitch = 0.05, Bank = 0.1, Position = { x = -282000, y = p.alt, z = 642000 } } end
function LoGetIndicatedAirSpeed() return 150 + MT() end
function LoGetTrueAirSpeed() return 170 + MT() end
function LoGetMachNumber() return 0.5 end
function LoGetAngleOfAttack() return 0.05 end
function LoGetAccelerationUnits() return { x = 0.1, y = 1.5, z = 0 } end
function LoGetEngineInfo() return { RPM = { left = 85, right = 86 }, fuel_internal = 3000 - MT(), fuel_external = 0 } end
function LoGetMechInfo() return { gear = { status = 0, value = 0 }, flaps = { status = 0, value = 0.2 }, speedbrakes = { status = 0, value = 0 } } end
function LoGetPayloadInfo() return { CurrentStation = 1, Stations = { { CLSID = 'x', count = 2, weapon = { level1 = 4, level2 = 4, level3 = 7, level4 = 1 } } } } end
function LoGetTWSInfo() return { Mode = 1, Emitters = { { ID = 101, Power = 0.5, Azimuth = 0.3, Priority = 100, SignalType = 'scan' } } } end
function LoGetNameByType() return 'x' end
function LoGetAircraftDrawArgumentValue(i) if i == 0 then return 0 end return 0 end
function GetDevice(n) if n == 0 then return { get_argument_value = function(self, i) if i == 7 then return MT() / 100 end return 0 end } end return nil end
function list_indication(i) if i == 1 then return '-----------------------------------------\nmode\nNAV\n' end return '' end
"""

HOOK = r"""
DCS = {
  getModelTime = function() return MT() end, getRealTime = function() return MT() end,
  getMissionName = function() return 'Test mission' end, getMissionFilename = function() return 'C:/x/test.miz' end,
  isMultiplayer = function() return false end, isServer = function() return true end,
  getPause = function() return false end, getMissionResult = function(side) return 0 end,
  getCurrentMission = function() return { mission = { theatre = 'Caucasus', date = { Day = 1, Month = 6, Year = 2011 }, coalition = { blue = { country = {} } } } } end,
  getMissionOptions = function() return { difficulty = { labels = true } } end,
  getMissionDescription = function() return 'A test.' end,
  setUserCallbacks = function(cb) HOOKS[#HOOKS + 1] = cb end,
}
-- DCS calls every hook's callback in load order; a value returned by an onPlayerTry* ends the chain
HOOKS = {}
CB = setmetatable({}, { __index = function(_, name)
  return function(...)
    for _, cb in ipairs(HOOKS) do
      local f = cb[name]
      if f then local r = f(...) if r ~= nil and name:match('^onPlayerTry') then return r end end
    end
  end
end })
net = {
  get_my_player_id = function() return 1 end, get_player_list = function() return { 1 } end,
  get_player_info = function(id) return { id = id, name = 'Tester', side = 2, slot = '103', ping = 0, ipaddr = '10.0.0.1' } end,
  get_stat = function(id, s) return 0 end,
  dostring_in = function(state, code) return DOSTRING(state, code) end,
  get_chat_history = function(i) return {}, i end,
}
Export = { LoGetVersionInfo = function() return { ProductName = 'Test' } end }
"""


class FakeDCS:
    """Saved Games\\DCS (a temp folder with the recorder installed) and the three states on one model clock."""

    def __init__(self, saved: Path, via_export_lua: bool = False, other_hook: str | None = None):
        from lupa.luajit21 import LuaRuntime

        self.saved = Path(saved)
        self.t = 0.0
        wd = str(self.saved).replace("\\", "/") + "/"

        def mkdir(p):
            os.makedirs(p, exist_ok=True)
            return True

        def runtime():
            lua = LuaRuntime(encoding="utf-8", unpack_returned_tuples=True)
            g = lua.globals()
            g.MT = lambda: self.t
            g.WD = wd
            g.MKDIR = mkdir
            lua.execute("lfs = { writedir = function() return WD end, mkdir = function(p) return MKDIR(p) end }"
                        " package.preload['lfs'] = function() return lfs end")
            return lua

        self.scripting = runtime()
        self.scripting.execute(SCRIPTING)
        self.export = runtime()
        self.export.execute(EXPORT)
        self.hook = runtime()
        self.hook.execute(HOOK)
        self.hook.globals().DOSTRING = self._dostring
        # DCS runs Saved Games\\DCS\\Scripts\\Export.lua (with every tool's line in it), or the test loads ours alone
        if via_export_lua:
            self.export.execute("dofile(WD .. 'Scripts/Export.lua')")
        else:
            self.export.execute("dofile(WD .. 'Scripts/heat3d-recorder/export.lua')")
        if other_hook:
            self.hook.execute(other_hook)
        self.hook.execute("dofile(WD .. 'Scripts/Hooks/heat3d-recorder.lua')")

    def _dostring(self, state, code):
        if state != "scripting":
            raise RuntimeError("not allowed")
        res = self.scripting.execute(code)
        return "" if res is None else res

    def start(self):
        self.hook.execute("CB.onMissionLoadEnd() CB.onSimulationStart()")
        self.export.execute("if LuaExportStart then LuaExportStart() end")

    def frame(self, dt=1 / 50):
        self.t += dt
        self.export.execute("if LuaExportBeforeNextFrame then LuaExportBeforeNextFrame() end"
                            " if LuaExportAfterNextFrame then LuaExportAfterNextFrame() end"
                            " if LuaExportActivityNextEvent then LuaExportActivityNextEvent(MT()) end")
        self.hook.execute("CB.onSimulationFrame()")

    def stop(self):
        self.export.execute("if LuaExportStop then LuaExportStop() end")
        self.hook.execute("CB.onSimulationStop()")
