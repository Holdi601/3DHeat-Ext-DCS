"""
The DCS flight recorder: putting it into DCS, taking it out, its settings, and turning what it recorded into
3DHeat matches.

    heat3d-dcs-maps recorder status                     where it is installed, the recordings waiting
    heat3d-dcs-maps recorder install [--deep] [--rate ...]   into every Saved Games\\DCS* folder
    heat3d-dcs-maps recorder remove [--keep-deep]
    heat3d-dcs-maps recorder config [--own-hz N] [--world-hz N] ...   the rates (recorder.lua)
    heat3d-dcs-maps recorder convert [--all] [-o out]   finished missions into .3dheat
    heat3d-dcs-maps recorder watch [-o out]             converts each mission when it ends, until stopped
    heat3d-dcs-maps recorder inventory                  what the recordings say DCS offers, against what is recorded

What `install` writes, all in Saved Games\\DCS*\\ (the user's own folder; nothing in the DCS install changes):

    Scripts\\heat3d-recorder\\common.lua, hook.lua, export.lua, deep.lua   the recorder
    Scripts\\Hooks\\heat3d-recorder.lua      a loader for hook.lua (DCS loads every file in Hooks)
    Scripts\\Export.lua                      one line at its end that loads export.lua; the rest stays as it was
    3DHeat\\recorder.lua                     the settings (rates), written only when missing or by `config`
    Config\\autoexec.cfg                     only with --deep: a marked block that lets the hook reach the mission
                                            scripting state (net.allow_unsafe_api "userhooks",
                                            net.allow_dostring_in "mission", "scripting")

Every change is undone by `remove`: our files go, our line and our block are cut out of the two shared files (a
copy of each, as it was before the first install, stays beside it as `.heat3d-backup`).
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import time
from importlib import resources
from pathlib import Path

LUA_FILES = ("common.lua", "hook.lua", "export.lua", "deep.lua")
MARK = "-- 3DHeat recorder"
EXPORT_LINE = ("pcall(function() local lfs = require('lfs'); dofile(lfs.writedir() .. 'Scripts/heat3d-recorder/export.lua') end) "
               + MARK + " (read-only; `heat3d-dcs recorder remove` takes it out)")
HOOK_LOADER = """-- 3DHeat flight recorder for DCS World (read-only): loads Scripts\\heat3d-recorder\\hook.lua.
-- Written by `heat3d-dcs recorder install`; `heat3d-dcs recorder remove` deletes it.
local ok, err = pcall(function() dofile(lfs.writedir() .. 'Scripts/heat3d-recorder/hook.lua') end)
if not ok and log and log.write then log.write('HEAT3D', log.ERROR, tostring(err)) end
"""
AUTOEXEC_BEGIN = "-- 3DHeat recorder: begin (lets the recorder's hook read the mission scripting state; remove deletes this block)"
AUTOEXEC_END = "-- 3DHeat recorder: end"
AUTOEXEC_BLOCK = f"""{AUTOEXEC_BEGIN}
net = net or {{}}
net.allow_unsafe_api = net.allow_unsafe_api or {{}}
table.insert(net.allow_unsafe_api, "userhooks")
net.allow_dostring_in = net.allow_dostring_in or {{}}
table.insert(net.allow_dostring_in, "mission")
table.insert(net.allow_dostring_in, "scripting")
{AUTOEXEC_END}
"""
BACKUP = ".heat3d-backup"

#: The rates, their defaults (recorder.lua; common.lua's DEFAULTS say the same) and what each records.
RATES = {
    "own_hz": (0, "the own aircraft's flight values (0 = every frame)"),
    "own_full_hz": (10, "the own aircraft's other tables: engines, systems, sensors, payload, route"),
    "cockpit_hz": (5, "cockpit arguments, display texts, the aircraft's draw arguments, radios"),
    "world_hz": (10, "every unit's position and attitude"),
    "ballistic_hz": (20, "weapons, shells, flares and chaff in flight"),
    "deep_hz": (1, "every unit's full state (life, fuel, ammo, sensors, targets, tasks ...)"),
    "weapon_hz": (0, "weapons tracked in the mission: target, speed, launcher (0 = every frame)"),
    "slow_hz": (1, "players, pause, mission result, log, chat"),
}
#: The rate presets the window offers (own_hz, world_hz): the highest first.
PRESETS = {
    "auto": "As fast as DCS allows (every frame for your aircraft; lowered by itself if DCS slows down)",
    "high": "High: your aircraft every frame, every unit 20 times a second",
    "normal": "Normal: your aircraft 30 times a second, every unit 10 times a second",
    "low": "Low: 5 times a second (small files, slow PCs)",
    "minimum": "Minimum: once a second",
}
PRESET_VALUES = {
    "auto": {"auto": True, **{k: d for k, (d, _) in RATES.items()}},
    "high": {"auto": False, "own_hz": 0, "own_full_hz": 20, "cockpit_hz": 10, "world_hz": 20, "ballistic_hz": 30, "deep_hz": 2, "weapon_hz": 0},
    "normal": {"auto": False, "own_hz": 30, "own_full_hz": 10, "cockpit_hz": 5, "world_hz": 10, "ballistic_hz": 20, "deep_hz": 1, "weapon_hz": 10},
    "low": {"auto": False, "own_hz": 5, "own_full_hz": 5, "cockpit_hz": 2, "world_hz": 5, "ballistic_hz": 5, "deep_hz": 0.5, "weapon_hz": 5},
    "minimum": {"auto": False, "own_hz": 1, "own_full_hz": 1, "cockpit_hz": 1, "world_hz": 1, "ballistic_hz": 1, "deep_hz": 0.2, "weapon_hz": 1},
}


def lua_source(name: str) -> str:
    return resources.files("heat3d_ext_dcs").joinpath("reclua", name).read_text(encoding="utf-8")


def saved_games() -> list[Path]:
    """Every Saved Games\\DCS* folder DCS has made (stable, open beta, a server's own). HEAT3D_DCS_SAVED_GAMES
    (folders split by `;`) names them instead (tests, a moved folder)."""
    given = os.environ.get("HEAT3D_DCS_SAVED_GAMES")
    if given:
        return [Path(p) for p in given.split(";") if p.strip() and Path(p).is_dir()]
    home = Path(os.environ.get("USERPROFILE") or Path.home()) / "Saved Games"
    try:
        found = sorted(p for p in home.glob("DCS*") if p.is_dir() and ((p / "Config").is_dir() or (p / "Logs").is_dir()))
    except OSError:
        found = []
    return found


def recordings_dir(sg: Path) -> Path:
    return sg / "3DHeat" / "recordings"


def default_out() -> Path:
    """Where converted missions go: the 3DHeat data folder's recordings (as the other recorders)."""
    base = os.environ.get("HEAT3D_DATA_DIR") or os.path.join(os.environ.get("LOCALAPPDATA") or str(Path.home()), "3DHeat")
    return Path(base) / "recordings"


def dcs_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import subprocess

        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq DCS.exe", "/NH"], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "DCS.exe" in r.stdout
    except Exception:
        return False


# ------------------------------------------------------------------ settings


def read_config(sg: Path) -> dict:
    """recorder.lua's values (only plain `key = value` lines, as `write_config` writes them)."""
    p = sg / "3DHeat" / "recorder.lua"
    out: dict = {}
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return out
    for m in re.finditer(r"^\s*([A-Za-z_]\w*)\s*=\s*(.+?),?\s*(?:--.*)?$", text, re.M):
        k, v = m[1], m[2].strip().rstrip(",")
        if v in ("true", "false"):
            out[k] = v == "true"
        elif re.fullmatch(r"-?\d+(\.\d+)?", v):
            out[k] = float(v) if "." in v else int(v)
        elif v.startswith("{"):
            out[k] = [int(x) for x in re.findall(r"-?\d+", v)]
        elif v.startswith(("'", '"')):
            out[k] = v[1:-1]
    return out


def write_config(sg: Path, values: dict) -> Path:
    p = sg / "3DHeat" / "recorder.lua"
    p.parent.mkdir(parents=True, exist_ok=True)
    cur = {k: d for k, (d, _) in RATES.items()}
    cur.update({"auto": True, "budget_ms": 1.0, "deep": True})
    cur.update(read_config(sg))
    cur.update({k: v for k, v in values.items() if v is not None})
    lines = ["-- 3DHeat flight recorder settings (read by Scripts\\heat3d-recorder\\*.lua when a mission starts).",
             "-- Rates in samples a second; 0 = every frame. auto = true lowers a rate by itself while the recorder",
             "-- takes more than budget_ms a frame, and raises it again, never past the value here.", "return {"]
    for k, v in cur.items():
        if isinstance(v, bool):
            s = "true" if v else "false"
        elif isinstance(v, (int, float)):
            s = repr(v)
        elif isinstance(v, (list, tuple)):
            s = "{ " + ", ".join(str(int(x)) for x in v) + " }"
        else:
            s = '"' + str(v).replace("\\", "/").replace('"', "") + '"'
        why = RATES.get(k, (None, ""))[1]
        lines.append(f"    {k} = {s},{'  -- ' + why if why else ''}")
    lines.append("}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


# ------------------------------------------------------------------ install and remove


def _backup(p: Path) -> None:
    b = p.with_name(p.name + BACKUP)
    if p.is_file() and not b.exists():
        shutil.copy2(p, b)


def _nl(data: bytes) -> bytes:
    return b"\r\n" if b"\r\n" in data else b"\n"


def _append(p: Path, block: str) -> None:
    """`block` (lines) at the end of `p`, byte for byte as the file was before it: its own line ends kept. A missing
    last line end is added (and noted beside the file, so `_cut` takes it away again)."""
    data = p.read_bytes() if p.is_file() else b""
    nl = _nl(data)
    if data and not data.endswith(b"\n"):
        data += nl
        p.with_name(p.name + ".heat3d-nl").write_bytes(b"")
    body = nl.join(block.rstrip("\n").encode("utf-8").split(b"\n")) + nl
    p.write_bytes(data + body)


def _cut(p: Path, pattern: bytes) -> bool:
    """Takes out what `pattern` (bytes, with its line end) matches, and the line end `_append` added; every
    other byte stays as it was. Returns whether something was cut."""
    data = p.read_bytes()
    new, n = re.subn(pattern, b"", data, flags=re.S)
    if not n:
        return False
    flag = p.with_name(p.name + ".heat3d-nl")
    if flag.is_file():
        if new.endswith(b"\r\n"):
            new = new[:-2]
        elif new.endswith(b"\n"):
            new = new[:-1]
        flag.unlink()
    p.write_bytes(new)
    return True


_EXPORT_RE = rb"[^\r\n]*" + re.escape(MARK.encode()) + rb"[^\r\n]*(?:\r?\n|$)"
_AUTOEXEC_RE = re.escape(AUTOEXEC_BEGIN.encode()) + rb".*?" + re.escape(AUTOEXEC_END.encode()) + rb"(?:\r?\n|$)"


def install(sg: Path, deep: bool = False, preset: str | None = None, log=print) -> list[str]:
    """The recorder into one Saved Games\\DCS* folder. Returns what was done, line by line."""
    done = []
    rec = sg / "Scripts" / "heat3d-recorder"
    rec.mkdir(parents=True, exist_ok=True)
    for name in LUA_FILES:
        (rec / name).write_text(lua_source(name), encoding="utf-8")
    done.append(f"wrote {rec}")
    hooks = sg / "Scripts" / "Hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    (hooks / "heat3d-recorder.lua").write_text(HOOK_LOADER, encoding="utf-8")
    done.append(f"wrote {hooks / 'heat3d-recorder.lua'}")
    exp = sg / "Scripts" / "Export.lua"
    data = exp.read_bytes() if exp.is_file() else b""
    if MARK.encode() not in data:
        _backup(exp)
        if not exp.is_file():
            (exp.with_name(exp.name + ".heat3d-created")).write_text("Export.lua was made by the 3DHeat recorder\n", encoding="utf-8")
        _append(exp, EXPORT_LINE)
        done.append(f"added one line to {exp} (every other line stays as it was)")
    elif EXPORT_LINE.encode() not in data:  # an older recorder's line: only that line is replaced
        nl = _nl(data)
        exp.write_bytes(re.sub(_EXPORT_RE, lambda m: EXPORT_LINE.encode() + (nl if m.group(0).endswith(b"\n") else b""), data, count=1))
    cfg = sg / "3DHeat" / "recorder.lua"
    if preset or not cfg.is_file():
        write_config(sg, PRESET_VALUES.get(preset or "auto", {}))
        done.append(f"settings in {cfg}")
    recordings_dir(sg).mkdir(parents=True, exist_ok=True)
    if deep:
        done += enable_deep(sg)
    return done


def enable_deep(sg: Path) -> list[str]:
    p = sg / "Config" / "autoexec.cfg"
    if p.is_file() and AUTOEXEC_BEGIN.encode() in p.read_bytes():
        return []
    _backup(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.is_file():
        p.with_name(p.name + ".heat3d-created").write_text("autoexec.cfg was made by the 3DHeat recorder\n", encoding="utf-8")
    _append(p, AUTOEXEC_BLOCK)
    return [f"added the recorder's block to {p}"]


def disable_deep(sg: Path) -> list[str]:
    p = sg / "Config" / "autoexec.cfg"
    if not p.is_file():
        return []
    if not _cut(p, _AUTOEXEC_RE):
        return []
    created = p.with_name(p.name + ".heat3d-created")
    if created.is_file() and not p.read_bytes().strip():
        p.unlink()
        created.unlink()
    return [f"took the recorder's block out of {p}"]


def remove(sg: Path, keep_deep: bool = False) -> list[str]:
    done = []
    rec = sg / "Scripts" / "heat3d-recorder"
    if rec.is_dir():
        for name in LUA_FILES:
            (rec / name).unlink(missing_ok=True)
        try:
            rec.rmdir()
        except OSError:
            pass
        done.append(f"deleted {rec}")
    loader = sg / "Scripts" / "Hooks" / "heat3d-recorder.lua"
    if loader.is_file():
        loader.unlink()
        done.append(f"deleted {loader}")
    exp = sg / "Scripts" / "Export.lua"
    if exp.is_file():
        if _cut(exp, _EXPORT_RE):
            created = exp.with_name(exp.name + ".heat3d-created")
            if created.is_file() and not exp.read_bytes().strip():
                exp.unlink()
                created.unlink()
            done.append(f"took our line out of {exp} (every other line as it was)")
    if not keep_deep:
        done += disable_deep(sg)
    return done


def status(sg: Path) -> dict:
    exp = sg / "Scripts" / "Export.lua"
    ac = sg / "Config" / "autoexec.cfg"
    rec = recordings_dir(sg)
    files = sorted(rec.glob("*.h3r")) if rec.is_dir() else []
    installed = (sg / "Scripts" / "heat3d-recorder" / "hook.lua").is_file()
    current = installed and all(
        (sg / "Scripts" / "heat3d-recorder" / n).read_text(encoding="utf-8") == lua_source(n) for n in LUA_FILES)
    return {
        "folder": str(sg), "installed": installed, "current": current,
        "export_line": exp.is_file() and MARK in exp.read_text(encoding="utf-8", errors="replace"),
        "hook": (sg / "Scripts" / "Hooks" / "heat3d-recorder.lua").is_file(),
        "deep_allowed": ac.is_file() and AUTOEXEC_BEGIN in ac.read_text(encoding="utf-8", errors="replace"),
        "config": read_config(sg), "recordings": str(rec), "files": len(files),
        "bytes": sum(p.stat().st_size for p in files),
    }


# ------------------------------------------------------------------ converting


def done_marker(sg: Path) -> Path:
    return recordings_dir(sg) / "converted.txt"


def converted(sg: Path) -> set[str]:
    try:
        return {ln.strip() for ln in done_marker(sg).read_text(encoding="utf-8").splitlines() if ln.strip()}
    except OSError:
        return set()


def convert_pending(out: Path, all_: bool = False, keep_raw: bool = True, log=print) -> list[Path]:
    """Every finished mission not converted yet (or all with all_) into `out`. The recorder's files stay unless
    keep_raw is False (then they go once the container is written and read back)."""
    from . import recconvert

    made = []
    for sg in saved_games():
        rec = recordings_dir(sg)
        if not rec.is_dir():
            continue
        have = converted(sg)
        for s in recconvert.sessions(rec):
            if not s.finished or (not all_ and s.name in have):
                continue
            log(f"converting {s.name} ({len(s.files)} files, {sum(p.stat().st_size for p in s.files) / 1e6:.1f} MB)")
            try:
                path = recconvert.convert(s.files, out)
            except Exception as e:  # one broken mission never stops the others
                log(f"  failed: {type(e).__name__}: {e}")
                continue
            made.append(path)
            log(f"  -> {path}")
            with open(done_marker(sg), "a", encoding="utf-8") as f:
                f.write(s.name + "\n")
            if not keep_raw:
                for p in s.files:
                    p.unlink(missing_ok=True)
    return made


def watch(out: Path, every: float = 20.0, keep_raw: bool = True, log=print, stop=None) -> None:
    """Converts each mission once it has ended, until stopped (Ctrl+C, or `stop()` returning True)."""
    log(f"watching {', '.join(str(recordings_dir(sg)) for sg in saved_games()) or 'no Saved Games DCS folder'}; output {out}")
    while not (stop and stop()):
        convert_pending(out, keep_raw=keep_raw, log=log)
        for _ in range(int(every * 10)):
            if stop and stop():
                return
            time.sleep(0.1)
