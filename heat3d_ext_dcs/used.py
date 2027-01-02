"""
Where ground units stand and drive on a theatre: the places a level's ground must be right at (`adaptive`).

Read from every mission of the install (`.miz`, its `mission` table only: vehicles, statics and the vehicles' waypoints),
and from what the user names: a folder of more missions, or a table of places (`x` north and `z` east in DCS metres, one a
line, as a converted match gives them).
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Callable, Iterable

import numpy as np

from . import layouts

_TOKEN = re.compile(r'\["?([^"\]]+)"?\]\s*=\s*(\{|"(?:[^"\\]|\\.)*"|[^,\n{}]+)|"(?:[^"\\]|\\.)*"|(\})|(\{)')
_THEATRE = re.compile(r'\["theatre"\]\s*=\s*"([^"]+)"')


def mission_places(text: str) -> np.ndarray:
    """The places (x, z) of a mission's vehicles and statics, and of the vehicles' waypoints."""
    out: list[tuple[float, float]] = []
    open_: list[tuple[str, dict[str, float]]] = []
    for m in _TOKEN.finditer(text):
        key, value, close, bare = m.groups()
        if close:
            if not open_:
                continue
            _, own = open_.pop()
            path = [k for k, _ in open_]
            if len(own) == 2 and ("vehicle" in path or "static" in path) and \
                    ("units" in path or "points" in path and "vehicle" in path):
                out.append((own["x"], own["y"]))
        elif bare or value == "{":
            open_.append((key or "", {}))
        elif open_ and key in ("x", "y"):
            try:
                open_[-1][1][key] = float(value)
            except ValueError:
                pass
    return np.array(out, float).reshape(-1, 2)


def _missions(files: Iterable[Path], theatre: str) -> list[np.ndarray]:
    out = []
    for f in files:
        try:
            with zipfile.ZipFile(f) as z:
                names = {n.replace("\\", "/").lower(): n for n in z.namelist()}
                if "mission" not in names:
                    continue
                if "theatre" in names and z.read(names["theatre"]).decode("utf-8", "replace").strip().lower() != theatre.lower():
                    continue
                text = z.read(names["mission"]).decode("utf-8", "replace")
        except (zipfile.BadZipFile, OSError, KeyError, RuntimeError, NotImplementedError):
            continue
        m = _THEATRE.search(text)
        if m and m.group(1).lower() == theatre.lower():
            out.append(mission_places(text))
    return out


def table(path: Path) -> np.ndarray:
    """Places from a table: two numbers a line (x, z), or the columns `x` and `z` by name."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    cut = re.compile(r"[,;\t ]+")
    at, rows = (0, 1), []
    for i, line in enumerate(lines):
        cells = cut.split(line.strip())
        if i == 0 and {"x", "z"} <= {c.lower() for c in cells}:
            low = [c.lower() for c in cells]
            at = (low.index("x"), low.index("z"))
            continue
        try:
            rows.append((float(cells[at[0]]), float(cells[at[1]])))
        except (ValueError, IndexError):
            continue
    return np.array(rows, float).reshape(-1, 2)


def places(theatre: str, dcs: Path, more: Iterable[Path] = (), say: Callable[[str], None] = lambda s: None) -> np.ndarray:
    """Every place (n x 2: x, z) ground units are known to use on `theatre` (its folder's name)."""
    theatre = layouts._theatre_id(theatre)  # as missions call it
    got = _missions(sorted(Path(dcs).rglob("*.miz")), theatre)
    n = len(got)
    for p in map(Path, more):
        if p.is_dir():
            found = _missions(sorted(p.rglob("*.miz")), theatre)
            n += len(found)
            got += found
        else:
            got.append(table(p))
    out = np.concatenate(got) if got else np.zeros((0, 2))
    out = out[np.isfinite(out).all(1)]
    say(f"  ground units: {len(out):,} places from {n:,} missions" + (" and the tables named" if len(got) > n else "")
        + "; the ground is right there and along roads and towns")
    return out
