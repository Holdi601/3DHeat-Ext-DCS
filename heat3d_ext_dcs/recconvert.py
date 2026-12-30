"""
A DCS recording (the recorder's `.h3r` files of one mission) as one 3DHeat match, `.3dheat`.

The recorder (reclua/, installed by recorder.py) writes two files a mission into Saved Games\\DCS*\\3DHeat\\recordings:
`<date>-<time>-export.h3r` (the export state: the own aircraft every frame, every LoGet* table, cockpit arguments,
every unit's and weapon's position from LoGetWorldObjects) and `<date>-<time>-hook.h3r` (the hook: callbacks,
game events, players, the mission, the log, the chat, and the mission scripting state's events and every unit's
full state). Lines are JSON (`{"k":kind,"t":model time,"id":..,"d":{changed values}}`) or, for positions, tabs
(`w|b  t  id  lat  lon  alt  heading  pitch  bank  x  y  z`).

What comes out (simtable.py: the viewer's Tacview table, docs/data-formats.md):

- the table: a row per position of every unit, weapon, shell, flare and chaff, and of the own aircraft every frame;
  a row per event at the unit it happened to (launch, hit, damage, kill, death, crash, eject, takeoff, landing,
  spawn, despawn, state changes, targets detected and lost ...), with Shooter, Target, Weapon. On a unit's rows its
  state as last recorded: Health (life / life at start), Life, Life0, Fuel, InAir, Active, RadarOn, RadarTarget,
  Detected (how many targets its controller knows), HasTask, and every other value the mission scripting state
  answered (`dcs.<function>`); on the own aircraft's rows the flight values under Tacview's names (IAS, TAS, Mach,
  AOA, AGL, VerticalGForce, LandingGear, Flaps, FuelWeight ...) and every fast value (`own.<function>.<key>`)
- `props` (side table): every value that changed, whole, as rows (Time, Object, Channel, Key, Num, Text): every
  LoGet* table of the own aircraft, every cockpit argument and display text, every unit's every answer including
  ammunition, sensors and warehouse, the user flags, the map marks, the players
- `events` (side table): what happened at no place: callbacks, the game's own events, chat, log lines, trigger
  and radio messages, players, the recorder's own cost and rate changes
- `raw`: every line of every file, as written
- `match.json`: the mission (its whole table as DCS gave it), its options, the unit and weapon descriptions, the
  environment inventory, the rates and the recorder's measured cost
"""

from __future__ import annotations

import heapq
import itertools
import json
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from . import __version__
from . import match_name
from . import simtable as st
from .heat3d_simnear import TableNear

RAD = 180.0 / math.pi
GAME = "dcs"
CONVERTER = "heat3d-dcs recorder"

#: The theatres' tangent-plane origins and boxes (south, north, west, east), as the viewer's src/world/theatres.ts.
THEATRES = {
    "Caucasus": (42, 42, (38.9, 48.4, 26.8, 49.3)), "Nevada": (36, -115, (35.3, 38.3, -118.6, -112.4)),
    "Normandy": (49, 0, (48.2, 51.2, -5.8, 2.2)), "TheChannel": (51, 2, (49.7, 51.6, -0.1, 3.4)),
    "Syria": (34, 36, (31.9, 37.7, 29.3, 42.4)), "PersianGulf": (26, 56, (24.1, 27.9, 52.3, 59.6)),
    "MarianaIslands": (13, 145, (12.5, 16.0, 143.5, 146.5)), "MarianaIslandsWWII": (13, 145, (12.5, 16.0, 143.5, 146.5)),
    "Falklands": (-52, -58, (-56, -46, -76, -55)), "SinaiMap": (30, 33, (25.9, 34.5, 28.1, 37.3)),
    "Afghanistan": (35, 69, (23.0, 38.7, 60.3, 75.0)), "Kola": (69, 33, (63.9, 74.2, -7.7, 52.1)),
    "GermanyCW": (51, 10, (49.5, 54.5, 6.5, 14.5)), "Iraq": (33, 44, (29.0, 37.5, 38.5, 48.5)),
}

#: The world events' names (world.event.S_EVENT_*) as the table's words; the rest keep their name in lower case.
EVENT_WORDS = {
    "S_EVENT_SHOT": "launch", "S_EVENT_HIT": "hit", "S_EVENT_KILL": "kill", "S_EVENT_DEAD": "death",
    "S_EVENT_CRASH": "crash", "S_EVENT_EJECTION": "eject", "S_EVENT_TAKEOFF": "takeoff", "S_EVENT_LAND": "landing",
    "S_EVENT_RUNWAY_TOUCH": "touchdown", "S_EVENT_RUNWAY_TAKEOFF": "runway_takeoff", "S_EVENT_BIRTH": "spawn",
    "S_EVENT_PILOT_DEAD": "pilot_death", "S_EVENT_SHOOTING_START": "burst_start", "S_EVENT_SHOOTING_END": "burst_end",
    "S_EVENT_UNIT_LOST": "unit_lost", "S_EVENT_REFUELING": "refuel_start", "S_EVENT_REFUELING_STOP": "refuel_stop",
}

#: The own aircraft's fast values under Tacview's names (key in the export line, factor).
ACMI_OWN = {
    "IAS": ("IndicatedAirSpeed", 1.0), "TAS": ("TrueAirSpeed", 1.0), "Mach": ("MachNumber", 1.0),
    "AOA": ("AngleOfAttack", RAD), "AOS": ("AngleOfSideSlip", RAD), "AGL": ("AltitudeAboveGroundLevel", 1.0),
    "VerticalGForce": ("AccelerationUnits.y", 1.0), "LongitudinalGForce": ("AccelerationUnits.x", 1.0),
    "LateralGForce": ("AccelerationUnits.z", 1.0), "HDM": ("MagneticYaw", RAD), "RadarAltitude": ("RadarAltimeter", 1.0),
    "VerticalSpeed": ("VerticalVelocity", 1.0), "QNH": ("BasicAtmospherePressure", 1.0),
}
#: From the slower tables (own_full), carried on the own aircraft's rows.
ACMI_OWN_FULL = {
    "EngineRPM": "EngineInfo.RPM.left", "EngineRPM2": "EngineInfo.RPM.right", "FuelWeight": "EngineInfo.fuel_internal",
    "FuelWeight2": "EngineInfo.fuel_external", "LandingGear": "MechInfo.gear.value", "Flaps": "MechInfo.flaps.value",
    "AirBrakes": "MechInfo.speedbrakes.value", "Tailhook": "MechInfo.hook.value", "FuelFlowWeight": "EngineInfo.FuelConsumption",
}

#: A unit's state keys kept out of the table's columns (they change every step, or are lists): in `values` whole.
OFF_TABLE = re.compile(r"^(getAmmo\.|getSensors\.|warehouse\.|getPosition\.|getPoint\.|getVelocity\.|getRadar#2\.|"
                       r"ctrl\.getDetectedTargets\.|getUnits\.|draw\.)")
#: Values whose change is a `state` event (on/off, words, whole numbers) - not the ones that change all the time.
CONTINUOUS = re.compile(r"^(getLife$|getFuel$|getPosition|getPoint|getVelocity|getAmmo|getSensors|warehouse|"
                        r"ctrl\.getDetectedTargets|getRadar#2|getDescentCategory)")


def _tags(t: dict) -> str:
    """The export side's type levels as Tacview's type words."""
    l1, l2, l3 = (t.get(f"Type.level{i}") for i in (1, 2, 3))
    if l1 == 1:
        return {1: "Air+FixedWing", 2: "Air+Rotorcraft"}.get(l2, "Air")
    if l1 == 2:
        return {16: "Ground+AntiAircraft", 17: "Ground+Heavy+Armor+Vehicle"}.get(l2, "Ground+Vehicle")
    if l1 == 3:
        return "Sea+Watercraft"
    if l1 == 4:
        if l2 == 31:
            return {13: "Misc+Decoy+Chaff", 14: "Misc+Decoy+Flare"}.get(l3, "Misc+Decoy")
        return {4: "Weapon+Missile", 5: "Weapon+Bomb", 6: "Projectile+Shell", 7: "Weapon+Rocket", 8: "Weapon+Torpedo",
                10: "Projectile+Shell"}.get(l2, "Weapon")
    if l1 == 5:
        return "Ground+Static+Building"
    if l1 == 6:
        return "Ground+Static"
    return ""


def _deep_tags(ref: dict, desc: dict | None) -> str:
    cls, cat = ref.get("class"), ref.get("category")
    if cls == "Unit":
        return {0: "Air+FixedWing", 1: "Air+Rotorcraft", 2: "Ground+Vehicle", 3: "Sea+Watercraft", 4: "Ground+Vehicle"}.get(cat, "")
    if cls == "Weapon":
        wcat = (desc or {}).get("category")
        return {0: "Projectile+Shell", 1: "Weapon+Missile", 2: "Weapon+Rocket", 3: "Weapon+Bomb", 4: "Weapon+Torpedo"}.get(wcat, "Weapon")
    if cls == "StaticObject":
        return "Ground+Static"
    if cls == "Airbase":
        return "Ground+Static+Aerodrome"
    return ""


COLOURS = {0: "Grey", 1: "Red", 2: "Blue"}
SIDES = {0: "Neutral", 1: "Red", 2: "Blue"}


# ------------------------------------------------------------------ reading the files


@dataclass
class Line:
    t: float
    kind: str
    id: str | None
    d: object
    file: str
    raw: str


def _parse(text: str, file: str) -> Line | None:
    if not text:
        return None
    if text[0] == "{":
        try:
            j = json.loads(text)
        except ValueError:
            return Line(math.nan, "bad", None, text, file, text)
        t = j.get("t")
        return Line(float(t) if isinstance(t, (int, float)) else math.nan, j.get("k", ""), j.get("id"), j.get("d"), file, text)
    parts = text.split("\t")
    if len(parts) >= 12 and parts[0] in ("w", "b"):
        try:
            v = [float(x) for x in parts[3:12]]
        except ValueError:
            return Line(math.nan, "bad", None, text, file, text)
        return Line(float(parts[1]), parts[0], parts[2], v, file, text)
    return Line(math.nan, "bad", None, text, file, text)


def _lines(path: Path) -> Iterator[Line]:
    side = "hook" if path.name.endswith("-hook.h3r") else "export"
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for text in f:
            ln = _parse(text.rstrip("\r\n"), side)
            if ln is not None:
                yield ln


def merged(files: list[Path]) -> Iterator[Line]:
    """The files' lines in model time order (a line without a time keeps its file's order)."""
    def keyed(i, p):
        last = -math.inf
        for n, ln in enumerate(_lines(p)):
            if not math.isnan(ln.t):
                last = ln.t
            yield (last, i, n, ln)
    for _, _, _, ln in heapq.merge(*(keyed(i, p) for i, p in enumerate(files))):
        yield ln


def hello(path: Path) -> dict:
    """A file's first line (its `hello`), or {}."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            ln = _parse(f.readline().rstrip("\r\n"), "")
        return ln.d if ln and ln.kind == "hello" and isinstance(ln.d, dict) else {}
    except OSError:
        return {}


def _tail_has_bye(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - 4096))
            return re.search(rb'"k":\s*"bye"', f.read()) is not None
    except OSError:
        return False


@dataclass
class Session:
    files: list[Path]
    started: float
    finished: bool
    mission: str = ""
    theatre: str = ""

    @property
    def name(self) -> str:
        return self.files[0].name.split("-hook")[0].split("-export")[0]


def sessions(folder: Path, quiet_s: float = 60.0) -> list[Session]:
    """The missions in a recordings folder: each hook file with the export files that started within its time,
    and each export file no hook file claims. `finished`: its files said goodbye or were left alone `quiet_s`."""
    hooks, exports = [], []
    for p in sorted(Path(folder).glob("*.h3r")):
        h = hello(p)
        start = float(h.get("os_time") or p.stat().st_mtime)
        (hooks if p.name.endswith("-hook.h3r") else exports).append((start, p, h))
    out: list[Session] = []
    used = set()
    for i, (start, p, h) in enumerate(hooks):
        end = hooks[i + 1][0] if i + 1 < len(hooks) else math.inf
        files = [p]
        for s2, p2, _ in exports:
            if p2 not in used and start - 120 <= s2 < end:
                files.append(p2)
                used.add(p2)
        out.append(Session(files, start, False, str(h.get("mission") or ""), str(h.get("theatre") or "")))
    for s2, p2, _ in exports:
        if p2 not in used:
            out.append(Session([p2], s2, False))
    now = time.time()
    for s in out:
        s.finished = all(_tail_has_bye(p) or now - p.stat().st_mtime > quiet_s for p in s.files)
    return sorted(out, key=lambda s: s.started)


# ------------------------------------------------------------------ the rows


@dataclass
class Obj:
    id: str
    meta: dict = field(default_factory=dict)      # flat generic values from the export side's `o` / `bo` lines
    state: dict = field(default_factory=dict)     # flat values from the mission scripting state
    ref: dict = field(default_factory=dict)       # the mission scripting state's `ref` line
    lat: float = math.nan
    lon: float = math.nan
    alt: float = math.nan
    hdg: float = math.nan
    pitch: float = math.nan
    roll: float = math.nan
    spawned: bool = False
    gone: bool = False
    ballistic: bool = False
    last_t: float = math.nan


def named_first(lines: Iterator[Line]) -> Iterator[Line]:
    """
    The lines with what an object is (`o`, `bo`) before its place (`w`, `b`) of the same moment. The recorder writes the
    place first; a unit that never moves has only that one, and its rows would never say what it is.
    """
    for _, same in itertools.groupby(lines, key=lambda ln: ln.t):
        batch = list(same)
        about = {str(ln.id): ln for ln in reversed(batch) if ln.kind in ("o", "bo")}
        if not about:
            yield from batch
            continue
        told: set[int] = set()
        for ln in batch:
            first = about.pop(str(ln.id), None) if ln.kind in ("w", "b") else None
            if first is not None and id(first) not in told:
                told.add(id(first))
                yield first
            if id(ln) not in told:
                yield ln


class Converter:
    """Reads one mission's lines once (`rows()`, `values()`, `events()` and the document collect as they go)."""

    def __init__(self, files: list[Path], values=None):
        self.files = list(files)
        self.values = values  # a ValuesWriter (pass 2), or None (pass 1: the columns only)
        self.hellos = {p.name: hello(p) for p in self.files}
        h = next((v for k, v in self.hellos.items() if k.endswith("-hook.h3r")), {}) or {}
        e = next((v for k, v in self.hellos.items() if k.endswith("-export.h3r")), {}) or {}
        self.hook, self.export = h, e
        self.theatre = str(h.get("theatre") or "")
        self.os_time = float(h.get("os_time") or e.get("os_time") or 0) or None
        self.t0: float | None = None        # model time at os_time
        self.objs: dict[str, Obj] = {}
        self.own_id: str | None = None
        self.own: dict = {}
        self.own_full: dict = {}
        self.events_rows: list[dict] = []
        self.doc: dict = {"descs": {}, "inventory": {}, "cost": [], "rates": [], "deep": None, "fails": []}
        self.hits: dict[str, tuple[float, dict]] = {}   # target id -> (t, hit info) for damage causes
        self.geo = None
        self.project = None
        self.proj_dcs = None   # DCS x/z -> lat/lon
        self._fit: list = []
        self.counts: dict[str, int] = {}
        self.near = TableNear()
        self.recording = ""

    # -------------------------------------------------------------- places and time

    def unix(self, t: float) -> float:
        if self.t0 is None:
            return t
        return (self.os_time or 0) + (t - self.t0)

    def _origin(self, lat: float, lon: float) -> None:
        if self.geo is not None:
            return
        th = THEATRES.get(self.theatre)
        if th is None:
            for name, (la, lo, (s, n, w, e)) in THEATRES.items():
                if s <= lat <= n and w <= lon <= e:
                    self.theatre, th = name, THEATRES[name]
                    break
        lat0, lon0 = (th[0], th[1]) if th else (round(lat), round(lon))
        self.geo = {"lat0": lat0, "lon0": lon0}
        self.project = st.tangent_plane(lat0, lon0)

    def _dcs_latlon(self, x: float, z: float) -> tuple[float, float] | None:
        if self.proj_dcs is None:
            from . import projection

            p = projection.for_theatre(self.theatre) if self.theatre else None
            if p is None and len(self._fit) >= 20:
                p, _err = projection.fit(self._fit[:2000])
            if p is None:
                return None
            self.proj_dcs = p
        return self.proj_dcs.to_latlon(x, z)

    def _place(self, row: dict, o: Obj | None) -> dict:
        if o is not None and not math.isnan(o.lat):
            row.update(Latitude=o.lat, Longitude=o.lon, Altitude=o.alt, Heading=o.hdg, Pitch=o.pitch, Roll=o.roll)
        elif o is not None:
            p = o.state
            x, z, y = p.get("getPoint.x"), p.get("getPoint.z"), p.get("getPoint.y")
            if isinstance(x, (int, float)) and isinstance(z, (int, float)):
                ll = self._dcs_latlon(x, z)
                if ll:
                    row.update(Latitude=ll[0], Longitude=ll[1], Altitude=y)
        lat, lon = row.get("Latitude"), row.get("Longitude")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and not math.isnan(lat):
            self._origin(lat, lon)
            row["X"], row["Y"] = self.project(lat, lon)
        return row

    def obj(self, oid) -> Obj:
        oid = str(oid)
        o = self.objs.get(oid)
        if o is None:
            o = self.objs[oid] = Obj(oid)
        return o

    # -------------------------------------------------------------- what a row says of its unit

    def _who(self, o: Obj, row: dict) -> dict:
        m, s, r = o.meta, o.state, o.ref
        coal = m.get("CoalitionID", r.get("coalition"))
        name = m.get("Name") or r.get("type") or s.get("getTypeName") or ""
        row.update(
            Object=o.id, Name=name, Type=_tags(m) or _deep_tags(r, self.doc["descs"].get(f"{r.get('class')}:{r.get('type')}")),
            Pilot=s.get("getPlayerName") or r.get("player") or "",
            Group=m.get("GroupName") or r.get("group") or "", Country=m.get("Country", r.get("country", "")),
            Coalition=SIDES.get(coal, m.get("Coalition", "")) if coal is not None else m.get("Coalition", ""),
            Color=COLOURS.get(coal, ""), Recording=self.recording,
            Actor="player" if (m.get("Flags.Human") or s.get("getPlayerName") or r.get("player")) else ("ai" if (m or r) else ""),
            UnitName=m.get("UnitName") or r.get("name") or "",
        )
        for k, v in m.items():
            if not k.startswith(("Type.", "LatLongAlt", "Position")) and k not in ("Name", "GroupName", "UnitName", "Country", "Coalition", "CoalitionID"):
                row["export." + k] = v
        life, life0 = s.get("getLife"), s.get("getLife0")
        if isinstance(life, (int, float)):
            row["Life"] = life
            if isinstance(life0, (int, float)) and life0 > 0:
                row["Life0"] = life0
                row["Health"] = max(0.0, min(1.0, life / life0))
        for col, key in (("Fuel", "getFuel"), ("InAir", "inAir"), ("Active", "isActive"), ("RadarOn", "getRadar"),
                         ("RadarTarget", "getRadar#2"), ("HasTask", "ctrl.hasTask")):
            if key in s:
                row[col] = s[key]
        det = {k.split(".")[2] for k in s if k.startswith("ctrl.getDetectedTargets.") and k.endswith(".object")}
        if s:
            row["Detected"] = len(det)
            ammo = sum(v for k, v in s.items() if k.startswith("getAmmo.") and k.endswith(".count") and isinstance(v, (int, float)))
            if any(k.startswith("getAmmo.") for k in s):
                row["Ammo"] = ammo
        for k, v in s.items():
            if not OFF_TABLE.match(k):
                row["dcs." + k] = v
        return row

    def _value(self, t: float, oid, channel: str, d: dict) -> None:
        if self.values is None or not isinstance(d, dict):
            return
        ut = self.unix(t)
        for k, v in d.items():
            r = {"Time": ut, "Object": "" if oid is None else str(oid), "Channel": channel, "Key": k}
            if isinstance(v, bool):
                r["Num"], r["Text"] = float(v), ""
            elif isinstance(v, (int, float)):
                r["Num"], r["Text"] = float(v), ""
            elif v is None:
                r["Num"], r["Text"] = math.nan, "<gone>"
            else:
                r["Num"], r["Text"] = math.nan, str(v)
            self.values.add(r)

    def _event_row(self, t: float, o: Obj | None, word: str, **extra) -> dict:
        row = {"Time": self.unix(t), "Event": word, "Recording": self.recording, "Inferred": ""}
        if o is not None:
            self._who(o, row)
            self._place(row, o)
        row.update({k: v for k, v in extra.items() if v is not None})
        return row

    # -------------------------------------------------------------- one pass over the lines

    def rows(self) -> Iterator[dict]:
        """Every row of the table: the recording's own, and at each unit narrowly missed by a weapon's path a `nearmiss`
        row (heat3d_simnear.py), worked out from the places both were recorded at."""
        for row in self._recorded():
            yield row
            yield from self.near.see(row)
        yield from self.near.finish()

    def _recorded(self) -> Iterator[dict]:
        """Every recorded row, in time order. Side tables and the document fill as it goes."""
        self.recording = f"DCS {self.hook.get('mission') or ''} {self.hook.get('os_date') or self.export.get('os_date') or ''}".strip()
        for ln in named_first(merged(self.files)):
            self.counts[ln.kind] = self.counts.get(ln.kind, 0) + 1
            if self.t0 is None and not math.isnan(ln.t) and ln.kind == "hello":
                self.t0 = ln.t
            yield from self._line(ln)
        # every object still there at the end: its last row says so
        for o in self.objs.values():
            if o.spawned and not o.gone and not math.isnan(o.last_t):
                yield self._event_row(o.last_t, o, "end")

    def _line(self, ln: Line) -> Iterator[dict]:
        k, t, d = ln.kind, ln.t, ln.d
        if k in ("w", "b"):
            o = self.obj(ln.id)
            o.ballistic = k == "b"
            lat, lon, alt, h, p, b, x, y, z = d
            o.lat, o.lon, o.alt = lat, lon, alt
            o.hdg, o.pitch, o.roll = (h * RAD) % 360.0, p * RAD, b * RAD
            o.last_t = t
            if len(self._fit) < 5000 and (lat or lon):
                self._fit.append((x, z, lat, lon))
            if self.own_id == o.id and self.own:
                return  # the own aircraft has its own rows, every frame
            if not o.spawned:
                o.spawned = True
                yield self._event_row(t, o, "spawn")
            row = {"Time": self.unix(t), "Event": "", "Inferred": "", "dcsX": x, "dcsY": y, "dcsZ": z}
            self._who(o, row)
            yield self._place(row, o)
        elif k in ("o", "bo"):
            o = self.obj(ln.id)
            _apply(o.meta, d)
            self._value(t, ln.id, "export." + k, d)
        elif k in ("ogone", "bogone"):
            o = self.objs.get(str(ln.id))
            if o is not None and not o.gone:
                o.gone = True
                if self.own_id != o.id:
                    yield self._event_row(t, o, "despawn", Detail="left the export's object list")
        elif k == "own":
            _apply(self.own, d)
            self._value(t, "own", "own", d)
            yield from self._own_row(t)
        elif k == "own_full":
            _apply(self.own_full, d)
            self._value(t, "own", "own_full", d)
        elif k == "cockpit":
            self._value(t, "own", "cockpit", d)
        elif k == "ref":
            o = self.obj(ln.id)
            o.ref.update(d or {})
        elif k in ("new", "state", "weapon"):
            o = self.obj(ln.id)
            before = dict(o.state)
            _apply(o.state, d)
            self._value(t, ln.id, "deep", d)
            yield from self._state_events(t, o, before, d, k == "new")
        elif k == "gone":
            o = self.objs.get(str(ln.id))
            if o is not None and not o.gone:
                o.gone = True
                yield self._event_row(t, o, "despawn", Detail="no longer exists")
        elif k == "event":
            yield from self._world_event(t, d or {})
        elif k == "desc":
            dd = d or {}
            self.doc["descs"][f"{dd.get('class')}:{dd.get('type')}"] = dd.get("desc")
        elif k in ("ammodesc", "sensordesc"):
            dd = d or {}
            self.doc.setdefault(k, {})[str(dd.get("type"))] = dd.get("ammo") if k == "ammodesc" else dd.get("sensors")
        elif k == "inventory":
            self.doc["inventory"][ln.file + ("-deep" if self.doc["deep"] else "")] = d
        elif k == "deep":
            self.doc["deep"] = d
        elif k == "cost":
            self.doc["cost"].append({"side": ln.file, "t": t, **(d or {})})
            self.events_rows.append(self._side(t, ln, "cost"))
        elif k == "rate":
            self.doc["rates"].append({"side": ln.file, "t": t, **(d or {})})
            self.events_rows.append(self._side(t, ln, "rate"))
        elif k == "fail":
            self.doc["fails"].append({"side": ln.file, **(d or {})})
        elif k == "mission":
            self.doc["mission"] = d
            if isinstance(d, dict) and isinstance(d.get("mission"), dict) and not self.theatre:
                self.theatre = str(d["mission"].get("theatre") or "")
        elif k in ("options", "description", "env", "time"):
            self.doc[k] = d
        elif k in ("flags", "marks", "sim"):
            self._value(t, None, k, d)
            self.events_rows.append(self._side(t, ln, k))
        elif k == "player":
            self._value(t, "player:" + str(ln.id), "player", d)
            self.events_rows.append(self._side(t, ln, "player"))
        elif k == "hello":
            if ln.file == "export" and isinstance(d, dict) and d.get("plane") is not None:
                self.own_id = str(d.get("plane"))
            self.events_rows.append(self._side(t, ln, "hello"))
        elif k == "game":
            self.events_rows.append(self._side(t, ln, "game"))
            if not (self.doc["deep"] or {}).get("ok"):
                yield from self._game_event(t, d or {})
        else:  # cb, log, chat, playergone, error, bye, bad ...
            self.events_rows.append(self._side(t, ln, k))

    def _side(self, t: float, ln: Line, kind: str) -> dict:
        d = ln.d
        name = d.get("name") if isinstance(d, dict) else None
        return {"Time": self.unix(t) if not math.isnan(t) else math.nan, "ModelTime": t, "Kind": kind, "Side": ln.file,
                "Id": "" if ln.id is None else str(ln.id), "Name": name or "",
                "Data": json.dumps(d, ensure_ascii=False) if not isinstance(d, str) else d}

    def _own_row(self, t: float) -> Iterator[dict]:
        s = self.own
        lat, lon = s.get("SelfData.LatLongAlt.Lat"), s.get("SelfData.LatLongAlt.Long")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            return
        unit = s.get("SelfData.UnitName")
        if unit and (self.own_id is None or self.objs.get(self.own_id, Obj("")).meta.get("UnitName") != unit):
            for o in self.objs.values():
                if o.meta.get("UnitName") == unit and not o.gone:
                    self.own_id = o.id
                    break
        o = self.obj(self.own_id or "own")
        o.lat, o.lon, o.alt = lat, lon, s.get("SelfData.LatLongAlt.Alt", math.nan)
        o.hdg = (float(s.get("SelfData.Heading", 0)) * RAD) % 360.0
        o.pitch, o.roll = float(s.get("SelfData.Pitch", 0)) * RAD, float(s.get("SelfData.Bank", 0)) * RAD
        o.last_t = t
        x, z = s.get("SelfData.Position.x"), s.get("SelfData.Position.z")
        if isinstance(x, (int, float)) and isinstance(z, (int, float)) and len(self._fit) < 5000:
            self._fit.append((x, z, lat, lon))
        if not o.meta:
            for key, v in s.items():
                if key.startswith("SelfData.") and not key.startswith(("SelfData.LatLongAlt", "SelfData.Position", "SelfData.Heading", "SelfData.Pitch", "SelfData.Bank")):
                    o.meta.setdefault(key[len("SelfData."):], v)
        if not o.spawned:
            o.spawned = True
            yield self._event_row(t, o, "spawn")
        row = {"Time": self.unix(t), "Event": "", "Inferred": "", "Own": 1}
        self._who(o, row)
        row["Actor"] = "player"
        row["Pilot"] = row["Pilot"] or str(self.export.get("pilot") or "")
        for col, (key, f) in ACMI_OWN.items():
            v = s.get(key)
            if isinstance(v, (int, float)):
                row[col] = v * f
        for col, key in ACMI_OWN_FULL.items():
            v = self.own_full.get(key)
            if isinstance(v, (int, float)):
                row[col] = v
        for key, v in s.items():
            if not key.startswith(("SelfData.LatLongAlt", "SelfData.Heading", "SelfData.Pitch", "SelfData.Bank")):
                row["own." + key] = v
        yield self._place(row, o)

    def _state_events(self, t: float, o: Obj, before: dict, d: dict, first: bool) -> Iterator[dict]:
        if first:
            if not o.spawned:
                o.spawned = True
                yield self._event_row(t, o, "spawn")
            return
        for key, v in (d or {}).items():
            old = before.get(key)
            if key == "getLife" and isinstance(v, (int, float)) and isinstance(old, (int, float)) and v != old:
                cause = self.hits.get(o.id)
                extra = {}
                if cause and t - cause[0] <= 3.0:
                    extra = cause[1]
                yield self._event_row(t, o, "damage" if v < old else "repair", Detail=f"life {old:g} -> {v:g}", **extra)
            elif key.startswith("ctrl.getDetectedTargets.") and key.endswith(".object"):
                if v is None:
                    yield self._event_row(t, o, "target_lost", Target=str(old))
                elif old is None:
                    yield self._event_row(t, o, "target_detected", Target=str(v))
            elif key.startswith("draw."):
                if isinstance(v, (int, float)) and isinstance(old, (int, float)) and (old < 0.5) != (v < 0.5):
                    yield self._event_row(t, o, "state", Detail=f"{key} {old:g} -> {v:g}")
            elif not CONTINUOUS.match(key) and (isinstance(v, (bool, str)) or v is None
                                                 or (isinstance(v, (int, float)) and float(v).is_integer())):
                if old != v and not (old is None and v is None):
                    yield self._event_row(t, o, "state", Detail=f"{key}: {_show(old)} -> {_show(v)}")

    def _world_event(self, t: float, d: dict) -> Iterator[dict]:
        name = str(d.get("name") or "")
        word = EVENT_WORDS.get(name) or name.lower().replace("s_event_", "")
        ini, tgt, wpn = d.get("initiator"), d.get("target"), d.get("weapon")
        at = self.objs.get(str(ini)) if ini is not None else None
        tgt_o = self.objs.get(str(tgt)) if tgt is not None else None
        wname = d.get("weapon_name") or (self.objs.get(str(wpn)).ref.get("type") if wpn is not None and str(wpn) in self.objs else None)
        extra = {"Shooter": None if ini is None else str(ini), "Target": None if tgt is None else str(tgt),
                 "Weapon": None if wpn is None else str(wpn), "WeaponName": wname,
                 "ShooterVehicle": at.ref.get("type") or at.meta.get("Name") if at else None,
                 "OtherVehicle": (tgt_o.ref.get("type") or tgt_o.meta.get("Name")) if tgt_o else None,
                 "Detail": json.dumps({k: v for k, v in d.items() if k not in ("initiator", "target", "weapon")}, ensure_ascii=False)}
        if word == "hit" and tgt is not None:
            self.hits[str(tgt)] = (t, {"Shooter": extra["Shooter"], "Weapon": extra["Weapon"], "WeaponName": wname,
                                       "ShooterVehicle": extra["ShooterVehicle"]})
        if word in ("death", "unit_lost", "crash", "pilot_death", "eject"):
            cause = self.hits.get(str(ini)) if ini is not None else None
            if cause and t - cause[0] <= 120 and extra["Shooter"] in (None, str(ini)):
                extra.update(Shooter=cause[1]["Shooter"], ShooterVehicle=cause[1]["ShooterVehicle"], WeaponName=cause[1]["WeaponName"])
        place = at
        if word == "hit" and tgt_o is not None:
            place = at if at is not None else tgt_o
        if place is None and isinstance(d.get("initiator_point"), dict):
            place = Obj("")
            p = d["initiator_point"]
            place.state = {"getPoint.x": p.get("x"), "getPoint.y": p.get("y"), "getPoint.z": p.get("z")}
        row = self._event_row(t, place if place is not None and place.id else None, word, **extra)
        if place is not None and not place.id:
            self._place(row, place)
        for f in ("initiator", "target", "weapon"):
            if isinstance(d.get(f + "_life"), (int, float)):
                row[f"event.{f}Life"] = d[f + "_life"]
        if word == "hit" and tgt_o is not None:
            row["Coalition"] = row.get("Coalition") or ""
        yield row
        if word == "hit" and tgt_o is not None and at is not tgt_o:
            yield self._event_row(t, tgt_o, "hit_taken", **extra)

    def _game_event(self, t: float, d: dict) -> Iterator[dict]:
        """onGameEvent (only without the mission scripting state, which says the same and more): at the own
        aircraft when the player is the local one, else among the rows at no place."""
        name = str(d.get("name") or "")
        args = d.get("args") or []
        me = self.hook.get("me")
        if args and me is not None and args[0] == me and self.own_id and self.own_id in self.objs:
            word = {"kill": "kill", "crash": "crash", "eject": "eject", "takeoff": "takeoff", "landing": "landing",
                    "pilot_death": "pilot_death", "self_kill": "self_kill"}.get(name)
            if word:
                yield self._event_row(t, self.objs[self.own_id], word, Detail=json.dumps(args, ensure_ascii=False))

    # -------------------------------------------------------------- the document

    def document(self) -> dict:
        mission = self.doc.get("mission") or {}
        m = mission.get("mission") if isinstance(mission, dict) else None
        return {
            "format": "heat3d-sim-recording", "version": 1, "game": GAME, "converter": {"name": CONVERTER, "version": __version__},
            "mission": self.hook.get("mission") or "", "file": self.hook.get("file") or "", "map": self.theatre,
            "started": datetime.fromtimestamp(self.os_time, tz=timezone.utc).isoformat() if self.os_time else None,
            "multiplayer": self.hook.get("multiplayer"), "server": self.hook.get("server"),
            "dcs": self.export.get("dcs") or self.hook.get("dcs"), "pilot": self.export.get("pilot"),
            "allowed": self.export.get("allowed") or self.hook.get("allowed"),
            "config": {"export": self.export.get("config"), "hook": self.hook.get("config")},
            "rates": self.doc["rates"], "cost": self.doc["cost"], "deep": self.doc["deep"], "fails": self.doc["fails"],
            "geo": self.geo, "theatre": self.theatre, "lines": self.counts, "objects": len(self.objs),
            "descs": self.doc["descs"], "ammo": self.doc.get("ammodesc"), "sensors": self.doc.get("sensordesc"),
            "inventory": self.doc["inventory"], "options": self.doc.get("options"), "description": self.doc.get("description"),
            "env": self.doc.get("env"), "time": self.doc.get("time"), "missionTable": mission,
            "date": (m or {}).get("date") if isinstance(m, dict) else None,
            "files": [p.name for p in self.files], "selfCheck": {"aim": self.near.check()},
        }


def _apply(state: dict, d) -> None:
    if not isinstance(d, dict):
        return
    for k, v in d.items():
        if v is None:
            state.pop(k, None)
        else:
            state[k] = v


def _show(v) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


# ------------------------------------------------------------------ one mission into one file


class ValuesWriter:
    """The `props` side table, written in chunks as the values come: every value that changed, as a row."""

    def __init__(self, path: Path, chunk: int = 300_000):
        import pyarrow as pa
        import pyarrow.parquet as pq

        self.pa = pa
        self.path = Path(path)
        self.schema = pa.schema([("Time", pa.float64()), ("Object", pa.string()), ("Channel", pa.string()),
                                 ("Key", pa.string()), ("Num", pa.float64()), ("Text", pa.string())])
        self.w = pq.ParquetWriter(str(self.path), self.schema, compression="zstd", compression_level=9)
        self.buf: list[dict] = []
        self.chunk = chunk
        self.rows = 0

    def add(self, r: dict) -> None:
        self.buf.append(r)
        if len(self.buf) >= self.chunk:
            self.flush()

    def flush(self) -> None:
        if self.buf:
            self.w.write_table(self.pa.table({c: [r.get(c) for r in self.buf] for c in self.schema.names}, schema=self.schema))
            self.rows += len(self.buf)
            self.buf = []

    def close(self) -> int:
        self.flush()
        self.w.close()
        if self.rows == 0:
            self.path.unlink(missing_ok=True)
        return self.rows


def game_out(out) -> Path:
    """`<out>/dcs`, or `out` itself when it is the game's folder already (the library's `converted/dcs`)."""
    out = Path(out)
    return out if out.name == GAME else out / GAME


def convert(files: list[Path], out: Path, work: Path | None = None) -> Path:
    """One mission's recording files into `<out>/dcs/<Map>/<name>.3dheat` (out is the 3DHeat data folder's
    telemetry root; the game folder is added here). Returns the container."""
    files = [Path(p) for p in files]
    # pass 1: the columns
    c1 = Converter(files)
    schema = st.Schema()
    n = 0
    for row in c1.rows():
        schema.see(row)
        n += 1
    doc = c1.document()
    started = doc.get("started")
    mode, extra = match_name.dcs_mission(doc.get("mission"))
    kind = "Single-Player" if not doc.get("multiplayer") else ("Server" if doc.get("server") else "Client")
    name = match_name.Name(map=match_name.map_name(GAME, doc.get("map") or "") or match_name.UNKNOWN_MAP, mode=mode, type=kind,
                           id=match_name.match_id(GAME, "-".join(x for x in (c1.files[0].name.split("-hook")[0].split("-export")[0], extra) if x), started))
    if not name.map:
        name.map = match_name.UNKNOWN_MAP
    stem = str(name)
    work = Path(work or (game_out(out) / ".work"))
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob(stem + ".*"):
        old.unlink()
    geo = c1.geo or {"lat0": 0, "lon0": 0}
    extra_cols = [c for c in schema.columns() if c not in st.ACMI_ORDER]
    footer = {"recorder": "heat3d-dcs", "version": __version__, "game": GAME, "theatre": doc.get("theatre"),
              "rates": {"export": (doc["config"].get("export") or {}), "hook": (doc["config"].get("hook") or {})},
              "rateChanges": doc["rates"], "cost": doc["cost"][-20:], "deep": doc["deep"], "rows": n}
    # pass 2: the rows
    values = ValuesWriter(work / f"{stem}.props.parquet")
    c2 = Converter(files, values)
    w = st.SimTable(work / f"{stem}.parquet", schema, st.hints(geo, extra_cols), footer)
    for row in c2.rows():
        w.add(row)
    w.close()
    doc = c2.document()
    doc["rows"] = n
    doc["name"] = stem
    st.write_events(work, stem, c2.events_rows)
    doc["props"] = values.close()
    st.write_raw(work, stem, ((ln.file, ln.raw) for ln in merged(files)))
    st.write_match(work, stem, doc)
    info = {"game": GAME, "source": "heat3d-dcs recorder", "converter": {"name": CONVERTER, "version": __version__},
            "match": stem, "map": doc.get("map"), "mode": mode, "started": started,
            "extensions": {"heat3d/dcs-recorder": {"deep": (doc.get("deep") or {}).get("ok"), "rows": n}}}
    return st.finish(work, stem, info, name, game_out(out))
