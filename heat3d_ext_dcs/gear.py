"""
DCS World's catalogue: every aircraft, helicopter, ground unit and ship, and every weapon, of your own install
(the modules', asset packs' and Saved Games mods' plain Lua, read as `ranges` reads it), as `catalog.json`.

Each unit: its type name (what recordings and missions name it by), display name, class (from its attributes:
fighter, attack helicopter, tank, SAM radar, ship...), domain, the model it is drawn with (`Shape`), the weapons its
pylons or launchers carry and a few numbers its table states. DCS units have no fixed side, so `nation` is left
empty. The core database the game keeps packed (`Scripts/Database.edce`) is not read; the units defined only there
(the E-3A, the Su-27, the Ural trucks, the Ticonderoga...) are taken from the countries' unit lists in the plain
`Scripts/Database/db_countries.lua` (`core_units`): their type name, domain and a class from the name, their model
by `CORE_SHAPES` or by its file name (`models.shape_by_name`), without numbers or weapons.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import __version__
from .lua import LuaTable, Ref
from .ranges import Catalogue, _s, _n, read_install

#: A unit's class from the words of its `attribute` list, first match wins: (pattern, domain, class).
CLASSES = (
    (r"attack helicopters", "air", "heli-attack"), (r"helicopters?", "air", "heli-transport"),
    (r"strategic bombers|bombers", "air", "bomber"), (r"awacs", "air", "awacs"), (r"tankers", "air", "tanker"),
    (r"transports", "air", "transport"), (r"uav", "air", "uav"), (r"battleplanes|attack", "air", "attack"),
    (r"multirole fighters|fighters|interceptors", "air", "fighter"), (r"planes|aircraft", "air", "aircraft"),
    (r"aircraft carriers", "sea", "carrier"), (r"cruisers|destroyers|frigates|corvettes|heavy armed ships", "sea", "warship"),
    (r"submarines", "sea", "submarine"), (r"ships|boats|unarmed ships|armed ships|ship", "sea", "boat"),
    (r"sam sr|sam tr|sam elements|sam cc|sam ll|sam|ewr", "ground", "sam"),
    (r"aaa|ir guided sam|manpads", "ground", "spaa"), (r"tanks|modern tanks|old tanks", "ground", "mbt"),
    (r"ifv", "ground", "ifv"), (r"apc|armored vehicles", "ground", "apc"),
    (r"mlrs|artillery|indirect fire", "ground", "artillery"), (r"infantry", "ground", "infantry"),
    (r"trucks|cars|unarmed vehicles|vehicles", "ground", "car"), (r"fortifications|buildings|static", "ground", "static"),
)
#: Real vehicles' names that DCS's type names put differently (the rest use the display name).
KEYS = {"t-72b": "T-72B", "t-72b3": "T-72B3", "t-80ud": "T-80UD", "t-90": "T-90", "m-1 abrams": "M1A2",
        "m1a2c sep v3": "M1A2C SEP v3", "leopard-2": "Leopard 2A6M", "leopard-2a5": "Leopard 2A5",
        "leopard1a3": "Leopard 1A3", "challenger2": "Challenger 2", "merkava_mk4": "Merkava Mk.4",
        "bmp-1": "BMP-1", "bmp-2": "BMP-2", "bmp-3": "BMP-3", "btr-80": "BTR-80", "btr-82a": "BTR-82A",
        "m-2 bradley": "M2A2 Bradley", "lav-25": "LAV-25", "m1126 stryker icv": "M1126 Stryker", "zsu-23-4 shilka": "ZSU-23-4",
        "2s6 tunguska": "2K22 Tunguska", "gepard": "Gepard", "f-16c_50": "F-16C", "fa-18c_hornet": "F/A-18C",
        "f-15c": "F-15C", "f-15esE": "F-15E", "su-27": "Su-27", "su-33": "Su-33", "mig-29a": "MiG-29A",
        "mig-29s": "MiG-29S", "su-25": "Su-25", "su-25t": "Su-25T", "a-10c": "A-10C", "a-10c_2": "A-10C",
        "ah-64d_blk_ii": "AH-64D", "ka-50": "Ka-50", "mi-8mt": "Mi-8MTV2", "mi-24p": "Mi-24P", "uh-1h": "UH-1H",
        "uh-60a": "UH-60A", "ch-47d": "CH-47D", "oh58d": "OH-58D", "f-14b": "F-14B", "f-14a-135-gr": "F-14A",
        "av8bna": "AV-8B", "m-2000c": "Mirage 2000C", "jf-17": "JF-17", "f-5e-3": "F-5E", "mig-21bis": "MiG-21bis"}


#: Category words DCS puts before a display name ("MBT T-72B", "SAM SA-11 Buk LN 9A310M1").
PREFIX = re.compile(r"^(?:(?:MBT|IFV|APC|MT|LT|AAA|SAM|SPAAA|SPAAG|EWR|ARV|ATGM|SPG|SPH|MLRS|CV|FFG|FF|CG|DDG|LHA|LST|"
                    r"Scout|IFV/APC|Armed truck|Truck|Tanker|Bus|Car|SAM/AAA|AAA/SAM)\s+)+")


#: A mod's tag after the name ("T-90M [CH]").
TAG = re.compile(r"\s*\[[^\]]*\]\s*$")


def _words(t) -> list[str]:
    if not isinstance(t, LuaTable):
        return []
    return [x.lower() for x in t.array() if isinstance(x, str)]


def _shape(u: LuaTable) -> str:
    for key in ("Shape",):
        s = _s(u.get(key))
        if s:
            return s
    std = u.get("shape_table_data")
    if isinstance(std, LuaTable):
        for row in std.array():
            if isinstance(row, LuaTable) and _s(row.get("file")):
                return _s(row.get("file"))
    vis = u.get("visual")
    if isinstance(vis, LuaTable) and _s(vis.get("shape")):
        return _s(vis.get("shape"))
    return ""


#: Table categories of static objects (barriers, buildings, containers, cargo, FARP pieces, markers...).
STATIC_CATEGORIES = {"fortification", "fortifications", "cargo", "cargos", "warehouse", "warehouses", "heliport",
                     "heliports", "effects", "grassairfields", "grass airfields"}
#: `wsType_Static`, the first word of a static object's `attribute` list.
WS_STATIC = 5


def is_static(table: LuaTable, words: list[str]) -> bool:
    """A static object rather than a unit: its table's `category`, a `wsType_Static` first attribute or the
    `Cargos` attribute say so. Railway cars, trailers and towed guns are units (their first attribute is
    `wsType_Ground`)."""
    if (_s(table.get("category")) or "").strip().lower() in STATIC_CATEGORIES or "cargos" in words:
        return True
    att = table.get("attribute")
    first = att.array()[0] if isinstance(att, LuaTable) and att.array() else None
    if isinstance(first, (int, float)) and not isinstance(first, bool):
        return int(first) == WS_STATIC
    return isinstance(first, Ref) and first.path.rsplit(".", 1)[-1] == "wsType_Static"


def _classify(words: list[str], default_domain: str) -> tuple[str, str]:
    text = " | ".join(words)
    for rx, dom, cls in CLASSES:
        if re.search(rf"(^|\| ){rx}($| \|)", text):
            if default_domain == "air" and dom == "ground":
                continue
            return dom, cls
    return default_domain, "aircraft" if default_domain == "air" else "vehicle"


def build(dcs: Path, extra: list[Path]) -> list[dict]:
    col, reader = read_install(dcs, extra)
    cat = Catalogue(col, reader)
    by_name = {u["names"][0]: u for u in cat.units}
    items: list[dict] = []
    seen: set[str] = set()
    for table, default in ([(a, "air") for a, _f in col.aircraft] + [(u, "ground") for u, _f in col.surface]):
        uid = _s(table.get("Name"))
        if not uid or uid in seen:
            continue
        seen.add(uid)
        words = _words(table.get("attribute"))
        dom, cls = _classify(words, default)
        if default == "ground" and is_static(table, words):
            dom, cls = "ground", "static"
        if default == "air" and re.search(r"helicopter", " ".join(words)) and not cls.startswith("heli"):
            cls = "heli-transport"
        name = _s(table.get("DisplayName")) or uid
        u = by_name.get(uid, {})
        nums = {}
        for k, out in (("M_empty", "emptyKg"), ("M_max", "maxKg"), ("V_max_sea_level", "vmaxSeaLevel"),
                        ("H_max", "ceiling"), ("range", "rangeKm"), ("max_speed", "maxSpeed")):
            v = _n(table.get(k))
            if v is not None:
                nums[out] = round(v, 3)
        items.append({
            "id": uid, "kind": "vehicle", "name": name, "short": _s(table.get("DisplayNameShort")) or "",
            "class": cls, "domain": dom, "nation": "", "key": KEYS.get(uid.lower(), TAG.sub("", PREFIX.sub("", name)).strip()),
            "shape": _shape(table), "weapons": [cat.weapons[w]["name"] for w in u.get("weapons", []) if w in cat.weapons],
            "attributes": words[:12], "numbers": nums,
        })
    # The core database's units, from the countries' lists (their tables are packed).
    items += core_units(dcs, seen)
    for wid, w in cat.weapons.items():
        items.append({"id": wid, "kind": "weapon", "name": w.get("name", wid), "class": w.get("cls", ""), "nation": "",
                      "key": w.get("name", wid), "numbers": {"rangeMax": (w.get("range") or [None, None, None])[-1]}})
    return items


#: `db_countries.lua`'s unit categories: (domain, class) of a core unit before its name says more.
CORE_CATEGORIES = {"planes": ("air", "aircraft"), "helicopters": ("air", "heli-transport"), "ships": ("sea", "warship"),
                   "cars": ("ground", "car")}
_CORE_RX = re.compile(r'cnt_unit\(\s*units\.(\w+)\.\w+\s*,\s*"([^"]+)"')
#: A core unit's class by its type name, first match wins (the packed database holds its attributes).
CORE_CLASSES = (
    (r"kuznecow|vinson|stennis|cvn|lha|tarawa", "sea", "carrier"), (r"kilo|\bsom\b|submarine", "sea", "submarine"),
    (r"bus|car\b|cargo ship|dry-cargo|tanker|zwezdny|elnya|handy|seawise|barge", None, None),
    (r"igla(-s)? (manpad|comm)|soldier stinger|stinger comm|igla manpad", "person", "manpads"),
    (r"soldier|infantry|paratrooper|technician|jtac", "person", "infantry"),
    (r"\bmi-24|\bmi-28|\bka-50|\bka-52|\bah-", "air", "heli-attack"),
    (r"\be-3|\be-2|\ba-50|kj-2000", "air", "awacs"), (r"kc-|il-78|kc1", "air", "tanker"),
    (r"\bb-52|\bb-1|tu-22|tu-95|tu-142|tu-160|h-6", "air", "bomber"),
    (r"c-17|c-130|il-76|an-26|an-30|yak-40|\bc-", "air", "transport"),
    (r"predator|reaper|\brq-|\bmq-|wing loong", "air", "uav"),
    (r"\bsu-25|\ba-10|su-24|su-17|mig-27|tornado|\bav-?8|f-117", "air", "attack"),
    (r"\bmig-|su-27|su-30|su-33|\bf-1[456]|\bf-[45]\b|\bf-[45][a-z]|mirage|j-11|f/a-18|jf-17", "air", "fighter"),
    (r"patriot|hawk|\bkub\b|\bbuk\b|sa-\d|\btor\b|\bosa\b|strela|s-300|s-125|5p73|1l13|55g6|dog ear|roland|"
     r"rapier|nasams|hq-7|\bigla|stinger|chaparral|avenger|linebacker|ewr", "ground", "sam"),
    (r"zsu|\bzu-23|vulcan|shilka|gepard|tunguska|2s6", "ground", "spaa"),
    (r"\bt-\d|leopard|merkava|challenger|abrams|\bm-1\b|chieftain|centurion|tiger|panther|sherman|\bm4", "ground", "mbt"),
    (r"bmp|bmd|bradley|\bm-2\b|marder|warrior|lav-25", "ground", "ifv"),
    (r"btr|m-113|\baav|mtlb|cobra|stryker|brdm|tpz|\bm1126|\bm1134", "ground", "apc"),
    (r"grad|uragan|smerch|mlrs|\bsau\b|\b2s\d|m-109|akatsia|gvozdika|msta|2b11|mortar|howitzer|lefh", "ground", "artillery"),
)
#: Core units whose model file is not named for them (checked against the install's `Bazar/World/Shapes`).
CORE_SHAPES = {
    "E-3A": "e-3", "TICONDEROG": "ticonderoga", "PIOTR": "piotr_velikiy", "IMPROVED_KILO": "kilo_636",
    "Mi-24V": "mi-24w", "Hummer": "hmmwv_m1025", "M1043 HMMWV Armament": "hmmwv_m1043",
    "M1045 HMMWV TOW": "hmmwv_m1045", "M978 HEMTT Tanker": "hemtt", "HEMTT TFFT": "hemtt_fire", "M6 Linebacker": "m6",
    "M-2 Bradley": "m-2", "Merkava_Mk4": "merkava_mk_iv", "ATMZ-5": "ural_atmz-5", "ATZ-10": "ural_atz-10",
    "Ural ATsP-6": "ural_acp6", "Ural-375 ZU-23": "ural_zu-23", "Ural-375 ZU-23 Insurgent": "ural_zu-23_chech",
    "Ural-4320 APA-5D": "ural-apa", "KAMAZ Truck": "kamaz-tent", "ZIL-131 KUNG": "zil_kung", "SKP-11": "zil_skp-11",
    "Kub 1S91 str": "1s91", "Kub 2P25 ln": "2p25", "SA-11 Buk LN 9A310M1": "9a310m1", "SA-11 Buk SR 9S18M1": "9s18m1",
    "SA-11 Buk CC 9S470M1": "9s470m1", "5p73 s-125 ln": "5p73_launch", "Patriot cp": "patriot-kp",
    "Patriot ln": "patriot-pu", "Patriot str": "patriot-rls", "Patriot AMG": "patriot-ag", "Uragan_BM-27": "uragan_9k57",
    "Cobra": "otokar_cobra", "Paratrooper AKS-74": "infantry_typed_aks-74", "Paratrooper RPG-16": "infantry_typed_rpg-16",
    "RQ-1A Predator": "predator", "LAZ Bus": "laz-695", "LiAZ Bus": "liaz-677",
    "Tor 9A331": "9a331", "Osa 9A33 ln": "9a33", "Strela-10M3": "9k35m3", "Grad-URAL": "bm-21-40",
    "Dog Ear radar": "sborka", "Hawk ln": "hawk-pu", "Hawk sr": "hawk-rls", "Hawk tr": "hawk-r", "IKARUS Bus": "ikarus",
    "VAZ Car": "vaz", "Tornado GR4": "tornado", "2B11 mortar": "2b11", "ZiL-131 APA-80": "zil_apa-80",
    "p-19 s-125 sr": "zil_p19_radar",
    # People. The game's soldiers of today (`soldier_ru_00`...) carry a skeleton, the older ones (`soldier_m4`) one
    # whole figure per pose.
    "Infantry AK": "soldier_ru_00", "Infantry AK ver2": "soldier_ru_01", "Infantry AK ver3": "soldier_ru_02",
    "Infantry AK Ins": "soldier_ins_00", "Soldier M4 GRG": "soldier_ge_00", "Soldier AK": "soldier_ak",
    "SA-18 Igla manpad": "sa18_manpad2", "SA-18 Igla comm": "sa18_com2", "SA-18 Igla-S manpad": "soldier_ru_03",
    "SA-18 Igla-S comm": "sa18_com1", "Igla manpad INS": "soldier_ins_03", "Stinger comm": "stinger_com",
    "Stinger comm dsr": "stinger_com2", "JTAC": "stinger_com2", "soldier_wwii_us": "soldier_wwii_us_01",
    "soldier_mauser98": "soldier_wwii_de_01",
}


def core_class(uid: str, domain: str, cls: str) -> tuple[str, str]:
    """A core unit's domain and class by its type name (`CORE_CLASSES`), else its category's."""
    low = uid.lower()
    for rx, dom, c in CORE_CLASSES:
        if re.search(rx, low):
            if dom is None:
                return domain, cls
            # A soldier of the vehicle lists is a person.
            if dom == domain or (dom == "person" and domain == "ground"):
                return dom, c
    return domain, cls


def core_units(dcs: Path, have: set[str]) -> list[dict]:
    """The units of the core database the countries' lists name (`db_countries.lua`, plain Lua) that `have` lacks:
    type name, domain and class, the model by `CORE_SHAPES` (the rest is found by name, `models.shape_by_name`)."""
    f = dcs / "Scripts" / "Database" / "db_countries.lua"
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[dict] = []
    seen = set(have)
    for cat, uid in _CORE_RX.findall(text):
        base = CORE_CATEGORIES.get(cat.lower())
        if base is None or uid in seen:
            continue
        seen.add(uid)
        dom, cls = core_class(uid, *base)
        out.append({"id": uid, "kind": "vehicle", "name": uid, "short": "", "class": cls, "domain": dom, "nation": "",
                    "key": KEYS.get(uid.lower(), TAG.sub("", PREFIX.sub("", uid)).strip()),
                    "shape": CORE_SHAPES.get(uid, ""), "weapons": [], "attributes": [], "numbers": {}, "core": True})
    return out


#: A weapon's declaration in plain Lua (the weapon packs of CoreMods and mods): its type name, then its model.
_WEAPON_DECL = re.compile(r'\bname\s*=\s*"([^"]+)"(?:(?!\bname\s*=).){0,1500}?\bmodel\s*=\s*"([^"]+)"', re.S)
_WEAPON_CLASS = re.compile(r'class_name\s*=\s*"([^"]+)"')
#: The core weapons' type names (`wsTypes.lua`, from its air-to-air missiles on: missiles, rockets, bombs, tanks and
#: containers), each with the name its comment gives (`Mk_82 = 31; -- Mk-82`).
_WS_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\d+\s*;\s*(?:--\s*([^'\n(]*))?", re.M)
_WS_SECTIONS = [(re.compile(r"Air-to-Air Missiles|Unguided rockets|Air-to-Surface Missiles|Surface-to-Air Missiles|"
                            r"Surface-to-Surface Missiles|Added missiles"), "missile"),
                (re.compile(r"Bombs\."), "bomb"), (re.compile(r"Контейнеры и баки|Гидры"), "store")]


def _weapon_class(text: str, name: str) -> str:
    low = name.lower()
    if re.search(r"tank|ptb|fuel|pod|container|lau|cont", low):
        return "store"
    if re.search(r"bomb|gbu|mk_?8\d|mk-8\d|cbu|kab|fab|ofab|rbk|bdu|blu|sab|zab|betab|durandal|bl755|samp|mk_?20|"
                 r"rockeye|bk90", low):
        return "bomb"
    return "missile"


def weapon_units(dcs: Path, extra: list[Path], have: set[str]) -> list[dict]:
    """Weapons as units of a model pack (domain `missile`), under the type names recordings give them (Tacview's
    `AIM_120C`, `Mk-82`): the plain-Lua declarations of the install's and the mods' weapon packs with their model,
    and the core weapons `wsTypes.lua` lists (their declarations are packed) with the name its comment gives, their
    model found by name (`models.shape_by_name`). Not part of the catalogue: its weapons are the range data."""
    out: dict[str, dict] = {}
    roots = [dcs / "CoreMods", dcs / "Mods", dcs / "Scripts" / "Database"] + [Path(x) / "Mods" for x in extra]
    for root in roots:
        if not root.is_dir():
            continue
        for f in sorted(root.rglob("*.lua")):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "wAmmunition" not in text and "shape_table_data" not in text:
                continue
            for m in _WEAPON_DECL.finditer(text):
                name, model = m.group(1).strip(), m.group(2).strip()
                if not name or name in have or name in out or not model:
                    continue
                cm = _WEAPON_CLASS.search(m.group(0))
                cls = "bomb" if cm and cm.group(1) in ("wAmmunitionBallute", "wAmmunitionCluster") else _weapon_class(m.group(0), name)
                out[name] = {"id": name, "name": name, "shape": model, "class": cls,
                             "aliases": [name.replace("_", "-")] if "_" in name else []}
    ws = dcs / "Scripts" / "Database" / "wsTypes.lua"
    try:
        text = ws.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    cls = None
    for line in text.splitlines():
        if line.lstrip().startswith("--"):
            for rx, c in _WS_SECTIONS:
                if rx.search(line):
                    cls = c
            continue
        m = _WS_LINE.match(line)
        if not m or cls is None:
            continue
        name, said = m.group(1), (m.group(2) or "").strip().split("  ")[0].strip()
        if name in have or name in out or re.search(r"^(MBD|BD|PU|APU|LAU_88|MER|TER|BRU|O25|O_25)", name):
            continue
        aliases = sorted({a for a in (name.replace("_", "-"), said) if a and a != name})
        out[name] = {"id": name, "name": said or name, "shape": "", "class": "store" if cls == "store" and
                     re.search(r"(?i)tank|ptb|fuel", name) else (cls if cls != "store" else _weapon_class("", name)),
                     "aliases": aliases}
    return [{"id": w["id"], "kind": "vehicle", "name": w["name"], "short": "", "class": w["class"], "domain": "missile",
             "nation": "", "key": w["name"], "shape": w["shape"], "weapons": [], "attributes": [], "numbers": {},
             "core": True, "aliases": w["aliases"]} for w in out.values()]


#: The ejected pilot under his canopy (`Bazar/World/Shapes/pilot_parashut`): recordings name him `Pilot` (3DHeat asks
#: a DCS recording's `Pilot` of this id) or, where the install has no pilot of its own for the F-16C, `PILOT_F16`.
EJECTED_PILOT = "pilot_parashut"
#: Soldiers the countries' lists leave out (add-on units), by type name: added where the install has their model.
MORE_PEOPLE = {"soldier_wwii_us": "soldier_wwii_us_01"}
#: The crew a recording names by their model after they left an aircraft (`PILOT_F86`, `F-15E_PILOTF`, `F-4E_WSO`),
#: under the canopy or in the ejection seat. Left out: the canopies alone, the crews that only sit in a cockpit, the
#: old low-detail ones (`pilot+k36`).
_CREW = re.compile(r"(^|[_+-])pilot|_wso$", re.I)
_NO_CREW = re.compile(r"collision|_lod\d*$|x-ray|canopy|_d$|_p_\d$|destr|parachute|^pilot$|^pilot\+|^c130|^chap_|_ah64|_uh1",
                      re.I)


def people_units(dcs: Path, extra: list[Path], have: set[str]) -> list[dict]:
    """People no unit list names, where the install has their model: the ejected pilot (class `parachutist`), the
    soldiers of `MORE_PEOPLE`, and every aircraft's crew by their model's name (class `aircrew`), hanging under
    their open canopies or strapped into their ejection seats."""
    from .models import roots_of, shape_index

    index = shape_index(roots_of(dcs, extra))
    out: list[dict] = []

    def person(uid: str, name: str, cls: str, shape: str, **more) -> None:
        out.append({"id": uid, "kind": "vehicle", "name": name, "short": "", "class": cls, "domain": "person",
                    "nation": "", "key": name, "shape": shape, "weapons": [], "attributes": [], "numbers": {},
                    "core": True, **more})

    if EJECTED_PILOT not in have and EJECTED_PILOT in index:
        # Argument 0 plays his descent: the canopy opens by 0.13, is whole to 0.48, folds on landing.
        person(EJECTED_PILOT, "Ejected pilot", "parachutist", EJECTED_PILOT, pose={0: 0.3},
               aliases=[] if "pilot_f16" in index or "pilot_f16.lods" in index else ["PILOT_F16"])
    for uid, shape in MORE_PEOPLE.items():
        if uid not in have and shape in index:
            person(uid, uid, "infantry", shape)
    for key in sorted(index):
        shape = re.sub(r"(_lod0)?(\.lods)?$", "", key)
        if shape == EJECTED_PILOT or not _CREW.search(shape) or _NO_CREW.search(shape) or shape in have:
            continue
        if any(u["shape"] == shape for u in out):
            continue
        # Argument 3 plays a crew member's descent (canopy whole from about 0.1 to 0.93); one in his ejection seat
        # has not opened it yet.
        person(shape.upper(), shape, "aircrew", shape, **({} if "seat" in shape.lower() else {"pose": {3: 0.3}}))
    return out


def fill_shapes(dcs: Path, extra: list[Path], items: list[dict]) -> None:
    """The model of units whose Lua sets `<T>.visual.shape` field by field, which the table reading misses."""
    from .models import roots_of, shapes_from_lua

    found = shapes_from_lua(roots_of(dcs, extra)[1:])
    for it in items:
        if it.get("kind") == "vehicle" and not it.get("shape") and found.get(it["id"]):
            it["shape"] = found[it["id"]]


def source() -> str:
    return f"heat3d-dcs-maps {__version__}"


def game_build(dcs: Path) -> str:
    cfg = dcs / "autoupdate.cfg"
    if cfg.is_file():
        m = re.search(r'"version"\s*:\s*"([^"]+)"', cfg.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    return "unknown"


def cmd_catalog(args) -> int:
    import json
    import os
    import time

    from . import install, ranges

    dcs = install.find(args.dcs)
    if dcs is None:
        print("no DCS World install found: give it with --dcs <folder>", flush=True)
        return 2
    extra = [] if args.no_saved_games else ([Path(args.saved_games)] if args.saved_games else ranges.saved_games())
    lv = os.environ.get("HEAT3D_LEVELS")
    out = Path(args.out) if args.out else (Path(lv) / "dcs" / "catalog.json" if lv else Path("catalog.json"))
    t0 = time.monotonic()
    items = build(dcs, extra)
    fill_shapes(dcs, extra, items)
    pack = out.parent.parent / "model-packs" / "dcs" / "model-pack.json"
    if pack.is_file():
        units = json.loads(pack.read_text(encoding="utf-8")).get("units", {})
        files = {uid: u["file"] for uid, u in units.items()}
        for u in units.values():  # units drawn with another unit's file
            for alias in u.get("aliases", []):
                files.setdefault(alias, u["file"])
        for it in items:
            if it["id"] in files:
                it["model"] = f"model-packs/dcs/{files[it['id']]}"
    doc = {"format": "3dheat-catalog", "version": 1, "game": "dcs", "gameBuild": game_build(dcs), "source": source(),
           "items": sorted(items, key=lambda i: (i["kind"], i["id"]))}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.part")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out)
    kinds: dict[str, int] = {}
    for it in items:
        kinds[it.get("domain", it["kind"])] = kinds.get(it.get("domain", it["kind"]), 0) + 1
    print(f"{len(items)} items {kinds} in {time.monotonic() - t0:.0f} s -> {out}")
    return 0


def cmd_models(args) -> int:
    import os

    from . import install, models, ranges

    dcs = install.find(args.dcs)
    if dcs is None:
        print("no DCS World install found: give it with --dcs <folder>", flush=True)
        return 2
    extra = [] if args.no_saved_games else ([Path(args.saved_games)] if args.saved_games else ranges.saved_games())
    lv = os.environ.get("HEAT3D_LEVELS")
    out = Path(args.out) if args.out else (Path(lv) / "model-packs" / "dcs" if lv else Path("model-packs") / "dcs")
    print(f"reading the unit list of {dcs} ...", flush=True)
    items = build(dcs, extra)
    fill_shapes(dcs, extra, items)
    if not args.no_weapons:
        items += weapon_units(dcs, extra, {it["id"] for it in items})
    items += people_units(dcs, extra, {it["id"] for it in items})
    only = {u.strip() for u in args.units.split(",")} if args.units else None
    what = {w.strip().lower() for w in args.only.split(",") if w.strip()} if args.only else None
    stats = models.build(dcs, extra, out, items, game_build(dcs), source(), only=only,
                         log=lambda m: print(m, flush=True), what=what, force=args.force,
                         textures=not args.no_textures)
    print(f"{stats['written']} written, {stats['fresh']} up to date, {stats['failed']} failed, "
          f"{stats['nomodel']} with no model file; {stats['units']} units, {stats['bytes'] / 1e6:.0f} MB "
          f"in {stats['seconds']} s -> {out}")
    if stats["partial"]:
        print(f"{stats['partial']} models read in part (an item type this reader does not know ends them early)")
    if stats["protected"]:
        print(f"{len(stats['protected'])} model files skipped: not EDM models this reader can open "
              "(protected third-party files, for one):")
        for p in stats["protected"][:20]:
            print(f"   {p}")
    return 1 if stats["failed"] and not stats["written"] and not stats["fresh"] else 0


def add_verbs(sub) -> None:
    p = sub.add_parser("catalog", help="every aircraft, ground unit, ship and weapon of your install -> catalog.json")
    p.add_argument("-o", "--out", help="the .json to write (default <HEAT3D_LEVELS>/dcs/catalog.json)")
    p.add_argument("--dcs", help="the DCS World folder")
    p.add_argument("--saved-games", help="the DCS Saved Games folder whose Mods to read too (default: found)")
    p.add_argument("--no-saved-games", action="store_true", help="read the install only, not mods in Saved Games")
    p.set_defaults(run=cmd_catalog)
    p = sub.add_parser("models", help="every unit's model of your install -> a local model pack (model-packs/dcs)")
    p.add_argument("-o", "--out", help="the pack folder (default <HEAT3D_LEVELS>/model-packs/dcs)")
    p.add_argument("--dcs", help="the DCS World folder")
    p.add_argument("--units", help="only these type names, comma separated")
    p.add_argument("--no-weapons", action="store_true", help="units only, no missiles, bombs, rockets or tanks")
    p.add_argument("--only", help="only units of these domains or classes, comma separated (air, heli, ground, sea, "
                                  "static, mbt...)")
    p.add_argument("--force", action="store_true", help="rewrite models that are up to date too")
    p.add_argument("--no-textures", action="store_true", help="geometry only: no textures or material colours")
    p.add_argument("--saved-games", help="the DCS Saved Games folder whose Mods to read too (default: found)")
    p.add_argument("--no-saved-games", action="store_true", help="read the install only, not mods in Saved Games")
    p.set_defaults(run=cmd_models)
