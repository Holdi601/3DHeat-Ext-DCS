"""
A local model pack and catalogue in 3DHeat's formats, shared by the `models` and `catalog` commands.

Model pack: a folder with `model-pack.json` (`{format: "3dheat-model-pack", version: 1, game, gameBuild, source,
units: {<unit id>: {file, name, names, displayName, kind, type, domain, key, aliases, parts, box, pivots, length,
width, height, tris, gear}}}`; `name` is the real vehicle's name, the same in every game's pack) and one
`.glb` per unit. A unit's file has a root node `unit` (extras: the index entry) with children `lod0`, `lod1`,
`lod2` (full, coarse, far; extras {triangles, source, simplified}), each holding one mesh node per part (a part over
`VERT_CAP` vertices in chunks `hull`, `hull.2`, ..., each with the part's extras): `hull`, `gear` (a ground unit's wheels and tracks;
an aircraft's retractable landing gear, posed down, extras {retract: true, pivot}, the pivot the top centre of its
box, and `gear: "retract"` in the index entry), `turret` (extras {joint: "yaw", pivot}), `gun` (extras {joint:
"pitch", pivot, parent}) and `rotor` (extras {joint: "spin", pivot}); and an optional child `dm` with one node per
hit region, `dm:<name>`, extras {part, group}. Static objects (buildings, barriers, cargo...) have `kind` and `type`
"static". Positions are float32 metres in the viewer's figure frame (x forward, y up, z right) about the unit's
own origin.

Catalogue: `catalog.json` (`{format: "3dheat-catalog", version: 1, game, gameBuild, source, items: [{id, kind,
name, class, nation, key, model, numbers}]}`). `key` is the real-world name of the vehicle or weapon (like
"T-72B3"), which lets one game's unit be drawn with another game's model of the same real vehicle.

Everything written here stays on this machine: the files are made from the user's own installation.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

import numpy as np

PACK_FORMAT = "3dheat-model-pack"
CATALOG_FORMAT = "3dheat-catalog"
PARTS = ("hull", "gear", "turret", "gun", "rotor")
#: Triangles per level of detail (full, coarse, far), by domain.
BUDGET = {"person": (8000, 2000, 500), "ground": (14000, 2600, 700), "air": (16000, 3000, 800),
          "heli": (16000, 3000, 800), "sea": (30000, 6000, 1500), "item": (3000, 800, 200)}


def norm_key(s: str) -> str:
    """A real-vehicle key as compared across games: lower case, letters and digits only ("T-72B3" -> "t72b3")."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def weld(v: np.ndarray, f: np.ndarray, step: float = 1e-4) -> tuple[np.ndarray, np.ndarray]:
    """Joins vertices closer than `step`, drops degenerate triangles and unused vertices."""
    v = np.asarray(v, np.float64)
    f = np.asarray(f, np.int64).reshape(-1, 3)
    if not len(f):
        return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int64)
    q = np.round(v / step).astype(np.int64)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    f2 = inv.reshape(-1)[f]
    ok = (f2[:, 0] != f2[:, 1]) & (f2[:, 1] != f2[:, 2]) & (f2[:, 0] != f2[:, 2])
    f2 = f2[ok]
    used, inv2 = np.unique(f2, return_inverse=True)
    return v[first][used].astype(np.float32), inv2.reshape(-1, 3)


def merge(items: list[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, np.ndarray]:
    vs, fs, at = [], [], 0
    for v, f in items:
        if not len(f):
            continue
        vs.append(np.asarray(v, np.float64))
        fs.append(np.asarray(f, np.int64).reshape(-1, 3) + at)
        at += len(v)
    if not vs:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    return np.concatenate(vs), np.concatenate(fs)


def tris(parts: dict) -> int:
    return sum(len(f) for _, f in parts.values())


#: An aircraft's landing gear at most this share of a level's triangles: modelled in fine detail (struts, links,
#: hoses), it came to 30 % of an F-16's, taken from the airframe seen far more often.
GEAR_SHARE = 0.12


def simplify(parts: dict, budget: int, domain: str = "") -> dict:
    """Quadric simplification of the parts to `budget` triangles in all; the gun and rotor keep more of theirs, an
    aircraft's landing gear (`domain` air or heli) at most `GEAR_SHARE` of them."""
    total = tris(parts)
    if total <= budget:
        return parts
    import fast_simplification

    weight = {"gun": 3.0, "turret": 1.5, "rotor": 2.0}
    ratio = budget / total
    keep = {n: min(len(f), int(len(f) * min(1.0, ratio * weight[n]))) for n, (_, f) in parts.items() if n in weight}
    if domain in ("air", "heli") and "gear" in parts:
        keep["gear"] = min(len(parts["gear"][1]), int(budget * GEAR_SHARE))
    rest = sum(len(f) for n, (_, f) in parts.items() if n not in keep)
    rest_ratio = max(0.002, (budget - sum(keep.values())) / rest) if rest else 1.0
    out = {}
    for name, (v, f) in parts.items():
        want = max(12, keep.get(name, int(len(f) * rest_ratio)))
        if len(f) <= want:
            out[name] = (v, f)
            continue
        lo, hi = v.min(0), v.max(0)
        pad = 0.01 * float((hi - lo).max()) + 1e-3
        try:
            v2, f2 = fast_simplification.simplify(np.asarray(v, np.float64), np.asarray(f, np.int64),
                                                  target_reduction=1 - want / len(f), agg=5)
        except Exception:  # noqa: BLE001
            out[name] = (v, f)
            continue
        if not len(f2):
            out[name] = (v, f)
            continue
        bad = ~((v2 >= lo - pad) & (v2 <= hi + pad)).all(1)
        if bad.any():
            f2 = f2[~bad[f2].any(1)]
        v2, f2 = weld(v2, f2, 1e-5)
        if len(f2) > want * 1.25:
            v2, f2 = cull_small(v2, f2, want)
        out[name] = (v2, f2)
    return out


def unique_faces(f: np.ndarray) -> np.ndarray:
    """Each triangle once (twins: the same three corners), each as it was wound: sorting a triangle's corners to
    compare them, and keeping them sorted, turned about half of a clustered model's triangles inside out - the dark
    blotches over DCS jets, as the viewer takes a face's side from its winding."""
    if not len(f):
        return f
    _, first = np.unique(np.sort(f, 1), axis=0, return_index=True)
    return f[np.sort(first)]


def cull_small(v: np.ndarray, f: np.ndarray, want: int) -> tuple[np.ndarray, np.ndarray]:
    """Vertex clustering where quadric simplification stalls (models of many open surfaces, whose borders it
    keeps): vertices are joined on a grid whose cell grows until `want` triangles are left."""
    if len(f) <= want:
        return v, f
    whole = float(np.linalg.norm(v.max(0) - v.min(0))) or 1.0
    lo_s, hi_s = whole / 4000, whole / 8
    best = None
    for _ in range(14):
        step = (lo_s * hi_s) ** 0.5
        v2, f2 = weld(v, f, step)
        if len(f2) > want:
            f2 = unique_faces(f2)
        if len(f2) > want:
            lo_s = step
        else:
            hi_s = step
            best = (v2, f2)
    if best is None:
        best = weld(v, f, hi_s)
    v2, f2 = best
    return weld(v2, f2, 1e-6)


#: The viewer packs a part's positions in 16 bits and its indices in u16: a part holds at most this many vertices;
#: one over it is split in chunks `hull`, `hull.2`, ... (the viewer draws them alike, a jointed part's chunks with the
#: same joint).
VERT_CAP = 65000
#: Triangles of a coarse and a far level the pack makes where the game has none (the full level is never cut).
MADE = {"ground": (12000, 1500), "air": (12000, 1500), "heli": (12000, 1500), "sea": (30000, 4000)}
#: A far level made by simplification keeps at least this many triangles (fewer only if the level before has fewer).
FAR_MIN = 600


def split_part(v: np.ndarray, f: np.ndarray, cap: int = VERT_CAP) -> list[tuple[np.ndarray, np.ndarray]]:
    """A part as chunks of at most `cap` vertices each, its triangles in order (each whole, wound as it was): the
    faces are taken in runs whose vertices stay under the cap."""
    v = np.asarray(v)
    f = np.asarray(f, np.int64).reshape(-1, 3)
    if len(v) <= cap:
        return [(v, f)]
    out = []
    k = 0
    while k < len(f):
        j = min(len(f), k + int(cap * 1.8))
        used = np.unique(f[k:j])
        while len(used) > cap and j - k > 1:
            j = k + max(1, int((j - k) * 0.85))
            used = np.unique(f[k:j])
        # Grow again in small steps while there is room (the shrinking above can leave much of the cap unused).
        while j < len(f):
            step = max(1, (cap - len(used)) // 3)
            more = np.unique(np.concatenate([used, f[j:j + step].reshape(-1)]))
            if len(more) > cap:
                break
            used, j = more, min(len(f), j + step)
        out.append((v[used], np.searchsorted(used, f[k:j]).astype(np.int64)))
        k = j
    return out


def split_parts(parts: dict, cap: int = VERT_CAP) -> dict:
    """{part: (verts, faces)} with every part over `cap` vertices split: `hull`, `hull.2`, `hull.3` ..."""
    out = {}
    for name, (v, f) in parts.items():
        for k, chunk in enumerate(split_part(v, f, cap)):
            out[name if k == 0 else f"{name}.{k + 1}"] = chunk
    return out


def untwin(v: np.ndarray, f: np.ndarray, centre: np.ndarray) -> np.ndarray:
    """Drops the inward triangle of each double-sided pair (the same three corners, either winding: a plate modelled
    as two faces): the one whose normal points towards the model's middle, as the viewer would draw it. The faces
    left keep their order."""
    f = np.asarray(f, np.int64).reshape(-1, 3)
    if len(f) < 2:
        return f
    _, inv, cnt = np.unique(np.sort(f, 1), axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    dup = np.nonzero(cnt[inv] > 1)[0]
    if not len(dup):
        return f
    tri = np.asarray(v, np.float64)[f[dup]]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    outward = ((tri.mean(1) - centre) * n).sum(1)
    order = np.lexsort((-outward, inv[dup]))  # per pair (or group), the most outward first
    g = inv[dup][order]
    first = np.r_[True, g[1:] != g[:-1]]
    keep = np.ones(len(f), bool)
    keep[dup[order[~first]]] = False
    return f[keep]


def levels_of(levels: list[dict], domain: str) -> tuple[list[dict], list[bool]]:
    """Three levels of detail from the game's own (finest first, one to three): kept whole, welded and split to fit
    the viewer; a level the game lacks is simplified from the one before. Returns the levels and which were made."""
    coarse, far = MADE.get(domain, MADE["ground"])
    out = [{p: weld(*x) for p, x in lv.items() if len(x[1])} for lv in levels[:3]]
    out = [{p: x for p, x in lv.items() if len(x[1])} for lv in out]
    if out and out[0]:
        allv = np.concatenate([v for v, _ in out[0].values()])
        centre = (allv.min(0) + allv.max(0)) / 2
        out = [{p: (v, untwin(v, f, centre)) for p, (v, f) in lv.items()} for lv in out]
    made = [False] * len(out)
    while len(out) < 3:
        last = out[-1]
        n = tris(last)
        want = max(min(coarse if len(out) == 1 else far, n // 3), min(FAR_MIN, n))
        out.append(simplify(last, want, domain) if want < n else last)
        made.append(want < n)
    return [split_parts(lv) for lv in out], made


def base_part(name: str) -> str:
    return name.split(".")[0]


def lods_of(parts: dict, domain: str) -> list[dict]:
    """Three levels of detail, each simplified from the full-detail part set to its budget, 16-bit indexable."""
    out = []
    for budget in BUDGET.get(domain, BUDGET["ground"]):
        lod = simplify(parts, budget, domain)
        while any(len(v) >= 65535 for v, _ in lod.values()):
            lod = simplify(lod, int(tris(lod) * 0.7), domain)
        out.append(lod)
    return out


class _Bin:
    def __init__(self):
        self.chunks: list[bytes] = []
        self.size = 0
        self.views: list[dict] = []
        self.accessors: list[dict] = []

    def add(self, data: bytes, target: int) -> int:
        pad = (-self.size) % 4
        if pad:
            self.chunks.append(b"\0" * pad)
            self.size += pad
        self.views.append({"buffer": 0, "byteOffset": self.size, "byteLength": len(data), "target": target})
        self.chunks.append(data)
        self.size += len(data)
        return len(self.views) - 1

    def mesh(self, v: np.ndarray, f: np.ndarray) -> dict:
        v = np.ascontiguousarray(v, np.float32)
        pv = self.add(v.tobytes(), 34962)
        self.accessors.append({"bufferView": pv, "componentType": 5126, "count": len(v), "type": "VEC3",
                               "min": v.min(0).tolist(), "max": v.max(0).tolist()})
        pa = len(self.accessors) - 1
        idx = np.ascontiguousarray(np.asarray(f).reshape(-1), np.uint16 if len(v) < 65536 else np.uint32)
        iv = self.add(idx.tobytes(), 34963)
        self.accessors.append({"bufferView": iv, "componentType": 5123 if idx.dtype == np.uint16 else 5125,
                               "count": len(idx), "type": "SCALAR"})
        return {"primitives": [{"attributes": {"POSITION": pa}, "indices": len(self.accessors) - 1, "mode": 4}]}


def write_unit_glb(path: Path, lods: list[dict], pivots: dict, meta: dict, asset_extras: dict,
                   dm: list | None = None, lod_extras: list[dict] | None = None) -> int:
    """Writes one unit; `dm` is a list of (name, verts, faces, extras). A part split in chunks (`hull.2`) carries
    its part's extras. Returns the file's size."""
    b = _Bin()
    meshes: list[dict] = []
    nodes: list[dict] = [{"name": "unit", "children": [], "extras": meta}]

    def node(name: str, parent: int, v=None, f=None, extras=None) -> int:
        n: dict = {"name": name}
        if v is not None and len(f):
            meshes.append(b.mesh(v, f))
            n["mesh"] = len(meshes) - 1
        if extras:
            n["extras"] = extras
        nodes.append(n)
        nodes[parent].setdefault("children", []).append(len(nodes) - 1)
        return len(nodes) - 1

    def rank(n: str):
        b, _, k = n.partition(".")
        return (PARTS.index(b) if b in PARTS else len(PARTS), int(k) if k.isdigit() else 0, n)

    for k, lod in enumerate(lods):
        li = node(f"lod{k}", 0, extras={"triangles": tris(lod), **((lod_extras or [{}] * 3)[k] if lod_extras else {})})
        for name in sorted(lod, key=rank):
            part = base_part(name)
            if part not in PARTS or not len(lod[name][1]):
                continue
            v, f = lod[name]
            ex = None
            if part == "turret" and "turret" in pivots:
                ex = {"joint": "yaw", "pivot": pivots["turret"]}
            elif part == "gun" and "gun" in pivots:
                ex = {"joint": "pitch", "pivot": pivots["gun"], "parent": "turret" if "turret" in pivots else None}
            elif part == "rotor" and "rotor" in pivots:
                ex = {"joint": "spin", "pivot": pivots["rotor"]}
            elif part == "gear" and "gear" in pivots:
                ex = {"retract": True, "pivot": pivots["gear"]}
            node(name, li, v, f, ex)
    if dm:
        di = node("dm", 0)
        for name, v, f, ex in dm:
            node(f"dm:{name}", di, v, f, ex)
    gltf = {
        "asset": {"version": "2.0", "generator": asset_extras.get("source", ""), "extras": asset_extras},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes, "meshes": meshes,
        "buffers": [{"byteLength": b.size}], "bufferViews": b.views, "accessors": b.accessors,
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * ((-len(js)) % 4)
    binb = b"".join(b.chunks)
    binb += b"\0" * ((-len(binb)) % 4)
    total = 12 + 8 + len(js) + 8 + len(binb)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".glb.part")
    with tmp.open("wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, total))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(binb), 0x004E4942) + binb)
    tmp.replace(path)
    return total


def write_json(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


class Pack:
    """A model pack folder: its index, kept up to date as units are written."""

    def __init__(self, folder: Path, game: str, game_build: str, source: str):
        self.folder = Path(folder)
        self.index_path = self.folder / "model-pack.json"
        self.index = {"format": PACK_FORMAT, "version": 1, "game": game, "gameBuild": game_build, "source": source,
                      "units": {}}
        if self.index_path.is_file():
            try:
                old = json.loads(self.index_path.read_text(encoding="utf-8"))
                if old.get("format") == PACK_FORMAT and old.get("game") == game:
                    self.index["units"] = old.get("units", {})
            except (OSError, ValueError):
                pass
        self.index.update({"gameBuild": game_build, "source": source})
        self.bytes = 0

    def fresh(self, unit: str, fingerprint: str) -> bool:
        e = self.index["units"].get(unit)
        return bool(e and e.get("fingerprint") == fingerprint and e.get("source") == self.index["source"]
                    and (self.folder / e["file"]).is_file())

    def add(self, unit: str, parts: dict, domain: str, kind: str, key: str = "", pivots: dict | None = None,
            aliases: list | None = None, dm: list | None = None, fingerprint: str = "", extra: dict | None = None,
            anchor: str | None = None, levels: list[tuple[str, dict]] | None = None) -> dict:
        """Writes the unit: `levels` [(source, {part: (verts, faces)})], the game's own levels of detail finest
        first, kept whole (a missing coarser one simplified from the one before); without them `parts` (figure
        frame) simplified to three levels."""
        pivots = pivots or {}
        lod_extras = None
        if levels:
            lods, made = levels_of([lv for _src, lv in levels], domain)
            if not lods[0]:
                raise ValueError("no geometry")
            srcs = [src for src, _lv in levels]
            lod_extras = [{"source": srcs[min(k, len(srcs) - 1)], "simplified": made[k]} for k in range(3)]
        else:
            parts = {p: weld(*parts[p]) for p in parts if len(parts[p][1])}
            parts = {p: x for p, x in parts.items() if len(x[1])}
            if not parts:
                raise ValueError("no geometry")
            lods = lods_of(parts, domain)
        allv = np.concatenate([v for v, _ in lods[0].values()])
        lo, hi = allv.min(0), allv.max(0)
        base = re.sub(r"[^a-z0-9_.-]", "_", unit.lower())
        fname, n = base + ".glb", 1
        taken = {e.get("file") for u, e in self.index["units"].items() if u != unit}
        while fname in taken:  # units whose names differ only in case ("Container_20ft", "container_20ft")
            n += 1
            fname = f"{base}-{n}.glb"
        retract = "gear" in pivots and any(base_part(n) == "gear" for n in lods[0])
        meta = {
            "kind": kind, "type": kind + (" helicopter" if kind.startswith("heli") else ""), "domain": domain,
            "key": key, "anchor": anchor or ("centre" if domain in ("air",) else "ground"),
            "box": [round(float(x), 4) for x in (*lo, *hi)], "pivots": {p: v for p, v in pivots.items() if p != "gear"},
            "length": round(float(hi[0] - lo[0]), 3), "width": round(float(hi[2] - lo[2]), 3),
            "height": round(float(hi[1] - lo[1]), 3),
            "parts": sorted({base_part(n) for n in lods[0]}), "tris": [tris(x) for x in lods], "dm": len(dm or []),
        }
        if retract:
            meta["gear"] = "retract"
        if extra:
            meta.update(extra)
        size = write_unit_glb(self.folder / fname, lods, pivots, {"unit": unit, **meta},
                              {"source": self.index["source"], "version": 1, "game": self.index["game"],
                               "gameBuild": self.index["gameBuild"], "unit": unit, "scale": 1}, dm, lod_extras)
        self.bytes += size
        entry = {**meta, "file": fname, "aliases": sorted(set(aliases or [])), "fingerprint": fingerprint,
                 "gameBuild": self.index["gameBuild"], "source": self.index["source"],
                 "sha256": hashlib.sha256((self.folder / fname).read_bytes()).hexdigest()}
        # `name` is the real vehicle's name (what other games' units are matched on), `names` further names;
        # `type` (in `meta`) is the class word the viewer picks a stand-in figure by.
        display = entry.get("name") or ""
        entry["displayName"] = display
        entry["name"] = key or display
        entry["names"] = [display] if display and display != entry["name"] else []
        self.index["units"][unit] = entry
        return entry

    def save(self) -> None:
        write_json(self.index_path, self.index)


def write_catalog(path: Path, game: str, game_build: str, source: str, items: list[dict]) -> None:
    write_json(path, {"format": CATALOG_FORMAT, "version": 1, "game": game, "gameBuild": game_build,
                      "source": source, "items": sorted(items, key=lambda i: (i.get("kind", ""), i["id"]))})


def levels_dir(given: str | None = None) -> Path | None:
    import os

    lv = given or os.environ.get("HEAT3D_LEVELS")
    return Path(lv) if lv else None
