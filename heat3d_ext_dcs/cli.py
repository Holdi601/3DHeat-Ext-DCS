"""
heat3d-dcs-maps list                     the theatres installed, and whether each can be read
heat3d-dcs-maps level <theatre> -o <out> one theatre's ground and sea as a 3DHeat level
heat3d-dcs-maps towns <theatre>          its place names, with DCS coordinates
heat3d-dcs-maps fit <recording>          a theatre's projection from a flight that recorded x, z, lat and lon
heat3d-dcs-maps ranges -o <ranges.json>  weapon and sensor ranges from your own install, for the match replay
heat3d-dcs-maps recorder install|remove|status|config|convert|watch|inventory   the flight recorder (read-only)

`level` writes `<out>/<name>.glb` and `<name>.json` beside it (what was read,
the projection, the bounds, the towns and how many sit on land).
Exit status: 0 done, 1 failed, 2 nothing found (no DCS install, no such theatre).
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from . import airfields, buildings, glb, install, projection, ranges, towns
from .landcolour import NATURAL as NATURAL_CLASSES
from .level import COLOURS, Region, around, build, estimate_vertices, fmt_bounds, ground_height
from .scene5 import Scene5
from .surface5 import FormatError, Surface5

#: Above this many vertices to read, a whole-map export asks for --cell, a region or --force.
LARGE = 30_000_000
#: A level past the 4 GiB one .glb holds is thinned to this cell first (metres), then doubled up to MAX_CELL.
THIN_FIRST = 50.0
MAX_CELL = 400.0


def _dcs(args) -> Path | None:
    dcs = install.find(args.dcs)
    if dcs is None:
        print("no DCS World install found: give it with --dcs <folder> (the one holding Mods\\terrains)", file=sys.stderr)
    return dcs


def cmd_list(args) -> int:
    dcs = _dcs(args)
    if dcs is None:
        return 2
    print(f"DCS World at {dcs}")
    for t in install.theatres(dcs):
        if t.surface is None:
            print(f"  {t.name:16s} no .surface5 (not a version-5 terrain)")
            continue
        state = "readable"
        n = tiles = 0
        try:
            with Surface5(t.surface) as s:
                ground = s.ground_tiles
                tiles = len(ground)
                n = sum(x.vertex_count for x in ground)
        except (FormatError, OSError) as e:
            state = f"not readable: {e}"
        p = "lat/lon" if projection.for_theatre(t.name) else "no lat/lon"
        print(f"  {t.name:16s} {t.size / 1e9:6.1f} GB  {tiles:6d} tiles  {n / 1e6:6.1f} M vertices  {p:10s}  {state}")
    return 0


def _projection(args, name: str):
    if getattr(args, "projection", None):
        lon0, fe, fn = args.projection
        return projection.Projection(lon0, fe, fn, source="given on the command line")
    return projection.for_theatre(name)


def _region(args, proj) -> Region | None:
    if args.bounds:
        return Region(*args.bounds)
    if args.around:
        if proj is None:
            raise SystemExit("--around needs latitude/longitude, which this theatre has no projection for: use --bounds")
        return around(proj, *args.around)
    return None


def cmd_level(args) -> int:
    dcs = _dcs(args)
    if dcs is None:
        return 2
    t = install.theatre(dcs, args.theatre)
    if t is None or t.surface is None:
        names = ", ".join(x.name for x in install.theatres(dcs) if x.surface)
        print(f"no theatre {args.theatre!r} with a .surface5; installed: {names}", file=sys.stderr)
        return 2
    proj = _projection(args, t.name)
    region = _region(args, proj)
    name = args.name or t.name
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    built = objects = None
    mode = "none" if args.no_buildings else args.objects
    fields_read = airfields.read(t.folder / "AirfieldsTaxiways")
    if args.max_gb:
        return _write(args, t, name, region, proj, out, started, *_fill(args, t, name, region, mode, fields_read), fields_read)
    if t.scene is not None and mode == "models":
        try:
            objects = _objects(t, region, trees=not args.no_trees)
            if region is None:
                from . import budget

                budget.shrink(objects["pictures"])
        except (FormatError, OSError, struct.error) as e:
            print(f"{t.name}: the theatre's models not read, buildings drawn as boxes: {e}", file=sys.stderr)
    if t.scene is not None and mode != "none":
        try:
            built = _buildings(t.scene, region, objects["modelled"] if objects else None)
        except (FormatError, OSError, struct.error) as e:
            print(f"{t.name}: buildings not read: {e}", file=sys.stderr)
    structure = [(f"structure:{name}", built["prims"])] if built is not None and built["prims"] else []
    kinds = objects["kinds"] if objects else []
    # One .glb holds at most 4 GiB. A theatre past that is thinned further (the cell doubled, up to
    # MAX_CELL), keeping its buildings; where the buildings alone fill most of it, or the coarsest
    # ground still does not fit with them, they are left out of the .glb (still listed in the .json).
    cell = args.cell
    buildings_in = bool(structure) or bool(kinds)
    objects_in = bool(kinds)
    trees_in = objects_in and not args.no_trees
    while True:
        try:
            with Surface5(t.surface) as s:
                need = estimate_vertices(s, region)
                if need > LARGE and not cell and not args.force:
                    print(
                        f"{t.name}: {need / 1e6:.0f} M vertices to read for the whole map at full detail; "
                        "pick a region (--around LAT LON KM or --bounds), thin it (--cell 50), or --force",
                        file=sys.stderr,
                    )
                    return 1
                level = build(s, name, region=region, cell=cell, seabed=args.seabed, water=not args.no_water,
                              progress=_progress())
        except FormatError as e:
            print(f"{t.name}: not readable: {e}", file=sys.stderr)
            return 1
        if not level.triangle_count:
            print(f"{t.name}: nothing inside the region", file=sys.stderr)
            return 1
        ground = level.parts()
        # The theatre's models past what one .glb holds: trees go first, then every model (buildings back
        # to boxes).
        if kinds and glb.size(ground + structure, kinds) > glb.LIMIT and glb.size([], kinds) > glb.LIMIT * 0.5:
            if any(k.prefix == "plants" for k in kinds):
                kinds = [k for k in kinds if k.prefix != "plants"]
                trees_in = False
                print(f"{t.name}: trees left out of the .glb: with them it is past the 4 GiB one .glb holds; "
                      "pick a region (--around, --bounds) to keep them", file=sys.stderr)
            if kinds and glb.size(ground + structure, kinds) > glb.LIMIT and glb.size([], kinds) > glb.LIMIT * 0.5:
                kinds = []
                objects_in = False
                built = _buildings(t.scene, region)
                structure = [(f"structure:{name}", built["prims"])] if built["prims"] else []
                print(f"{t.name}: the theatre's models left out of the .glb, buildings drawn as boxes: with them "
                      "it is past the 4 GiB one .glb holds", file=sys.stderr)
        if glb.size(ground + structure, kinds) <= glb.LIMIT:
            parts = ground + structure
            break
        heavy = bool(structure) and glb.size(structure) > glb.LIMIT * 0.75
        if (heavy or (cell or 0) >= MAX_CELL) and glb.size(ground, kinds) <= glb.LIMIT:
            parts = ground
            buildings_in = bool(kinds)
            print(f"{t.name}: buildings left out of the .glb: with them it is past the 4 GiB one .glb holds",
                  file=sys.stderr)
            break
        if (cell or 0) >= MAX_CELL:
            print(f"{t.name}: past the 4 GiB one .glb holds even at {cell:g} m cells: pick a region "
                  "(--around LAT LON KM or --bounds)", file=sys.stderr)
            return 1
        was = cell
        cell = min(MAX_CELL, cell * 2 if cell else THIN_FIRST)
        print(f"{t.name}: past the 4 GiB one .glb holds at {f'{was:g} m cells' if was else 'full detail'}; "
              f"thinned to {cell:g} m cells", flush=True)
    return _write(args, t, name, region, proj, out, started, level, kinds, objects, built,
                  {"parts": parts, "cell": cell, "buildings_in": buildings_in, "objects_in": objects_in,
                   "trees_in": trees_in}, fields_read)


def _fill(args, t, name: str, region: Region | None, mode: str, fields_read: list):
    """`--max-gb`: the level that fills the size asked for (`budget`), as `_write` takes it."""
    from . import budget, used

    def say(m: str) -> None:
        print(m, flush=True)

    zones = [a.box for a in fields_read]
    objects, kinds = None, []
    if t.scene is not None and mode == "models":
        try:
            objects = budget.objects(t, region, not args.no_trees, zones, args.max_placed, say)
            kinds = objects["kinds"]
        except (FormatError, OSError, struct.error) as e:
            print(f"{t.name}: the theatre's models not read: {e}", file=sys.stderr)
    whole = min(args.max_gb * 1e9, glb.LIMIT)
    room = max(whole - glb.size([], kinds), whole * budget.GROUND)
    units = used.places(t.name, _dcs(args), args.used or (), say)
    with Surface5(t.surface) as s:
        level, tolerance = budget.ground(s, name, room, region=region, seabed=args.seabed, water=not args.no_water,
                                         airfields=zones, used=units, progress=_progress(), say=say)
    how = {"parts": level.parts(), "cell": 0, "buildings_in": bool(kinds), "objects_in": bool(kinds),
           "trees_in": any(k.prefix == "plants" for k in kinds),
           "thinned": {"max_gb": args.max_gb, "off_m": round(max(tolerance, 0.0), 3), "blocks_m": [50, 1600], "used_places": len(units),
                       "whole": "runways and airfields: the game's own triangles"}}
    return level, kinds, objects, None, how


def _progress():
    last = [0.0]

    def progress(i: int, n: int) -> None:
        now = time.monotonic()
        if now - last[0] > 5 or i == n:
            last[0] = now
            print(f"  {i} of {n}", flush=True)

    return progress


def _write(args, t, name: str, region: Region | None, proj, out: Path, started: float, level, kinds: list,
           objects: dict | None, built: dict | None, how: dict, fields_read: list) -> int:
    """The level's .glb and .json. `how`: its ground and box parts, and how they were made to fit."""
    if not level.triangle_count:
        print(f"{t.name}: nothing inside the region", file=sys.stderr)
        return 1
    parts, objects_in, trees_in = how["parts"], how["objects_in"], how["trees_in"]
    path = out / f"{name}.glb"
    ground_colour = None
    if not args.class_colours:
        from . import landcolour

        lc = landcolour.find(t.folder, log=lambda m: print(m, file=sys.stderr))
        if lc is not None:
            ground_colour = landcolour.colour_ground(level, lc)
            getattr(lc, "close", lambda: None)()
    size = glb.write(path, parts, images=[ground_colour["image"]] if ground_colour else None, kinds=kinds,
                     level=name, pictures=objects["pictures"] if objects else None)

    places = []
    on_land = 0
    for town in towns.read(t.towns):
        row = {"name": town.display, "lat": town.lat, "lon": town.lon}
        if proj is not None:
            x, z = proj.to_dcs(town.lat, town.lon)
            if region is not None and not region.holds(x, z):
                continue
            y = ground_height(level, x, z)
            row.update(x=round(x, 1), z=round(z, 1), ground=None if y is None else round(y, 1))
            on_land += y is not None and y > -1.0
        places.append(row)
    fields = []
    for a in fields_read:
        if region is not None and not region.holds(a.x, a.z):
            continue
        y = ground_height(level, a.x, a.z)
        row = {"name": a.name, "x": round(a.x, 1), "z": round(a.z, 1), "ground": None if y is None else round(y, 1),
               "box": [round(v, 1) for v in a.box]}
        if proj is not None:
            row["lat"], row["lon"] = (round(v, 6) for v in proj.to_latlon(a.x, a.z))
        fields.append(row)
    bounds = fmt_bounds(level)
    corners = None
    if proj is not None and bounds:
        corners = {
            "south_west": proj.to_latlon(bounds["x"][0], bounds["z"][0]),
            "north_east": proj.to_latlon(bounds["x"][1], bounds["z"][1]),
        }
    st = t.surface.stat()
    meta = {
        "tool": "heat3d_ext_dcs",
        "version": __version__,
        "written": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "theatre": t.name,
        "level": name,
        "source": {
            "surface5": str(t.surface),
            "bytes": st.st_size,
            "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
        },
        "coordinates": "DCS world metres: x north, y up, z east. The glTF axes are the same (X = x, Y = y, Z = z), "
        "so DCS telemetry in its own metres (Y up, scale 1) lands on the level with no placement step.",
        "projection": proj.as_dict() if proj else None,
        "bounds": bounds,
        "bounds_latlon": corners,
        "region": None if region is None else {"x": [region.x0, region.x1], "z": [region.z0, region.z1]},
        "cell": how["cell"],
        "thinned": how.get("thinned"),
        "buildings_in_glb": how["buildings_in"],
        "seabed": args.seabed,
        "tiles": level.tiles,
        "triangles": {"ground": sum(len(p.triangles) for p in level.ground),
                      "water": sum(len(p.triangles) for p in level.water)},
        "classes": level.classes,
        "colours": {k: list(v) for k, v in COLOURS.items()},
        "ground_colour": None if ground_colour is None else {
            "source": "the theatre's clipmaps" if type(lc).__name__ == "ClipmapColour" else "the theatre's land textures",
            "classes": list(NATURAL_CLASSES),
            "metres_per_pixel": round(ground_colour["metres_per_pixel"], 2), "image": ground_colour["size"]},
        "towns_on_land": f"{on_land} of {len(places)}" if proj else None,
        "towns": places,
        "airfields": fields,
        "buildings": None if built is None else _buildings_json(built),
        "objects": None if objects is None else _objects_json({**objects, "kinds": kinds}, objects_in, trees_in),
        "glb_bytes": size,
        "seconds": round(time.monotonic() - started, 1),
    }
    (out / f"{name}.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    print(
        f"{t.name}: {level.triangle_count:,} triangles ({meta['triangles']['ground']:,} ground, "
        f"{meta['triangles']['water']:,} sea) from {level.tiles} tiles, {size / 1e6:.0f} MB -> {path}"
    )
    if proj is not None:
        print(f"  towns on land: {meta['towns_on_land']} (a check of the projection)")
    if fields:
        print(f"  airfields: {', '.join(f['name'] for f in fields)}")
    if built is not None:
        print(f"  buildings: {len(built['rows']):,} from {built['source'].name}"
              + (f" ({built['boxed']:,} as boxes, without a model of their own)" if objects is not None else ""))
    if kinds:
        trees = sum(k.count for k in kinds if k.prefix == "plants")
        print(f"  the theatre's models: {sum(k.count for k in kinds):,} placements of {len(kinds)} models "
              f"({trees:,} trees and bushes), each in its levels of detail")
    return 0


def _buildings(scene: Path, region: Region | None, modelled: set[int] | None = None) -> dict:
    """The scene's buildings inside the region: their boxes, and one primitive per kind of those whose model is
    not drawn as itself (`modelled`: model indices that are)."""
    with Scene5(scene) as sc:
        kinds = buildings.model_kinds(sc.models, sc.boxes)
        inst = sc.instances(touches=None if region is None else region.touches, models=set(kinds))
        if region is not None and len(inst):
            keep = region.holds(inst.position[:, 0], inst.position[:, 2])
            inst = inst.subset(keep)
        rows = buildings.boxes(inst, sc.boxes)
        kind = [buildings.KINDS.index(kinds[int(m)]) for m in inst.model]
        boxed = [i for i, m in enumerate(inst.model.tolist()) if not modelled or m not in modelled]
        prims = []
        for k, label in enumerate(buildings.KINDS):
            sel = [i for i in boxed if kind[i] == k]
            if sel:
                prims.append(buildings.mesh(rows[sel], buildings.KIND_COLOURS[label], label))
        return {"rows": rows, "kind": kind, "prims": prims, "source": scene, "version": sc.version,
                "models": len(kinds), "placed": sc.instance_count, "boxed": len(boxed)}


def _objects(t, region: Region | None, trees: bool) -> dict:
    """The scene's placements inside the region drawn as the theatre's own models: one instanced kind per model
    (`terrainkinds`), and what was left without one."""
    from collections import Counter

    from . import terrainkinds, terrainmodels

    lib = terrainmodels.Library(t.folder)
    with Scene5(t.scene) as sc:
        where = lib.where()
        wanted = {i for i, n in enumerate(sc.models) if n.lower() in where}
        inst = sc.instances(touches=None if region is None else region.touches)
        names, boxes = sc.models, sc.boxes
    if region is not None and len(inst):
        keep = region.holds(inst.position[:, 0], inst.position[:, 2])
        inst = inst.subset(keep)
    placed = Counter(inst.model.tolist())
    models = lib.load([names[m] for m in placed if m in wanted])
    # A placed tree no file holds a shape for: the most placed tree of the region (or the theatre's first) stands
    # in, sized to its own box.
    lost = [m for m in placed if names[m].lower() not in models and terrainkinds.TREE_NAME.search(names[m].lower())]
    if lost and trees:
        have = sorted((c, names[m].lower()) for m, c in placed.items()
                      if names[m].lower() in models and models[names[m].lower()].tree)
        base = models[have[-1][1]] if have else None
        if base is None:
            spare = sorted(n for n, f in where.items() if f.parent.name == "SurfaceDetails")
            got = lib.load(spare[:1])
            base = next(iter(got.values()), None)
        if base is not None:
            for m in lost:
                models[names[m].lower()] = terrainkinds.stand_in(base, names[m].lower(), boxes[m])
    kinds, drawn = terrainkinds.kinds(inst, names, models, boxes, trees=trees)
    missing = Counter()
    for m, c in placed.items():
        if names[m].lower() not in models:
            missing[names[m]] += c
    return {"kinds": kinds, "placed": len(inst), "drawn": int(drawn.sum()),
            "modelled": {m for m in placed if names[m].lower() in models},
            "missing": missing, "errors": dict(lib.errors), "pictures": lib.pictures, "pictured": lib.pictured}


def _tree_sizes(kinds) -> dict:
    """The trees' sizes as the scene gives them (times their model's), over every placed tree."""
    import numpy as np

    sizes = [k.scale if k.scale is not None else np.ones(k.count, np.float32) for k in kinds if k.prefix == "plants"]
    if not sizes:
        return {}
    v = np.concatenate(sizes)
    return {"min": round(float(v.min()), 3), "median": round(float(np.median(v)), 3), "max": round(float(v.max()), 3)}


def _objects_json(o: dict, in_glb: bool, trees: bool) -> dict:
    ks = o["kinds"]
    fam = {}
    for k in ks:
        f = fam.setdefault(k.family, {"kinds": 0, "placements": 0})
        f["kinds"] += 1
        f["placements"] += k.count
    src = {}
    for k in ks:
        src[k.distance_source] = src.get(k.distance_source, 0) + 1
    return {
        "drawn_as": "the theatre's own models, one instanced kind each (props:/plants: nodes)",
        "in_glb": in_glb,
        "trees": trees,
        "placements_in_region": o["placed"],
        "placements_drawn": sum(k.count for k in ks) if in_glb else 0,
        "kinds": len(ks),
        "per_family": fam,
        "lod_distances": src,
        "stand_ins": {k.name: k.stand_in for k in ks if k.stand_in},
        "tree_sizes": _tree_sizes(ks),
        "without_a_model": dict(o["missing"].most_common(40)),
        "unreadable_files": o["errors"],
        "budget": o.get("budget"),
    }


def _buildings_json(b: dict) -> dict:
    """The level's buildings for the viewer's hybrid backdrop: a row per building."""
    rows = []
    for (x, z, base, top, hx, hz, ux, uz), k in zip(b["rows"].tolist(), b["kind"]):
        rows.append([round(x, 1), round(z, 1), round(base, 1), round(top - base, 1), round(hx, 1), round(hz, 1),
                     round(math.degrees(math.atan2(uz, ux)), 1), k])
    counts = {label: b["kind"].count(i) for i, label in enumerate(buildings.KINDS)}
    return {
        "source": str(b["source"]),
        "scene_version": b["version"],
        "placements_in_scene": b["placed"],
        "building_models": b["models"],
        "count": len(rows),
        "kinds": list(buildings.KINDS),
        "per_kind": counts,
        "columns": ["x", "z", "base", "height", "half_x", "half_z", "heading_deg", "kind"],
        "heading": "the model's x axis, degrees from DCS x (north) toward z (east); half_x lies along it",
        "rows": rows,
    }


def cmd_towns(args) -> int:
    dcs = _dcs(args)
    if dcs is None:
        return 2
    t = install.theatre(dcs, args.theatre)
    if t is None:
        print(f"no theatre {args.theatre!r}", file=sys.stderr)
        return 2
    proj = projection.for_theatre(t.name)
    rows = []
    for town in towns.read(t.towns):
        row = {"name": town.display, "lat": town.lat, "lon": town.lon}
        if proj:
            x, z = proj.to_dcs(town.lat, town.lon)
            row.update(x=round(x, 1), z=round(z, 1))
        rows.append(row)
    print(json.dumps(rows, indent=1, ensure_ascii=False))
    return 0


def samples(path: Path, limit: int = 5000) -> list[tuple[float, float, float, float]]:
    """(lat, lon, x, z) rows from a .csv, .jsonl or .parquet that has all four columns."""
    rows: list[dict] = []
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq  # optional: only this verb needs it

        rows = pq.read_table(path, columns=["lat", "lon", "x", "z"]).to_pylist()
    elif path.suffix == ".jsonl":
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    else:
        import csv

        with open(path, newline="", encoding="utf-8", errors="replace") as f:
            rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        try:
            v = tuple(float(r[k]) for k in ("lat", "lon", "x", "z"))
        except (KeyError, TypeError, ValueError):
            continue
        if all(map(math.isfinite, v)):
            out.append(v)
    step = max(1, len(out) // limit)
    return out[::step]


def cmd_fit(args) -> int:
    path = Path(args.recording)
    if not path.is_file():
        print(f"no file {path}", file=sys.stderr)
        return 2
    pts = samples(path)
    if len(pts) < 3:
        print(f"{path.name}: fewer than three rows with lat, lon, x and z", file=sys.stderr)
        return 1
    proj, err = projection.fit(pts)
    print(json.dumps({**proj.as_dict(), "points": len(pts), "rms_metres": round(err, 3)}, indent=1))
    verdict = "a good fit" if err < 5 else "a poor fit: the points may not be from one theatre"
    print(f"{verdict} ({err:.2f} m rms over {len(pts)} points); use it with:")
    print(f"  heat3d-dcs-maps level <theatre> --projection {proj.central_meridian} "
          f"{proj.false_easting:.3f} {proj.false_northing:.3f} -o <out>")
    return 0 if err < 5 else 1


def cmd_ranges(args) -> int:
    dcs = _dcs(args)
    if dcs is None:
        return 2
    extra = [] if args.no_saved_games else ([Path(args.saved_games)] if args.saved_games else ranges.saved_games())
    print(f"DCS World at {dcs}" + (f"; mods from {', '.join(map(str, extra))}" if extra else ""))
    started = time.monotonic()
    cat, summary = ranges.build(dcs, extra)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cat, separators=(",", ":"), sort_keys=True, ensure_ascii=False), encoding="utf-8")
    print(f"{len(cat['weapons'])} weapons, {len(cat['sensors'])} sensors ({summary['sensors_with_numbers']} with "
          f"their numbers), {len(cat['units'])} units from {summary['files']} files in "
          f"{time.monotonic() - started:.1f} s -> {out}")
    print(f"  not drawn: {summary['skipped']['weapons_without_range']} weapons that state no range")
    return 0 if cat["weapons"] or cat["sensors"] else 1


def cmd_layouts(args) -> int:
    from . import layouts

    dcs = _dcs(args)
    if dcs is None:
        return 2
    out = Path(args.out)
    tool = f"heat3d-dcs-maps {__version__}"
    wanted = [t for t in install.theatres(dcs) if not args.theatres or t.name.lower() in {x.lower() for x in args.theatres}]
    if not wanted:
        print("no such theatre (see list)", file=sys.stderr)
        return 2
    print(f"reading the stands of the missions under {dcs} ...", flush=True)
    stands = layouts.stands(dcs, log=lambda m: print(m, flush=True))
    # The levels already written into the output folder, by theatre: each gets the part of its theatre it holds.
    levels: dict[str, list[tuple[Path, dict]]] = {}
    for meta in out.rglob("*.json"):
        if meta.name.endswith(".layouts.json"):
            continue
        try:
            d = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("tool") == "heat3d_ext_dcs" and d.get("theatre") and d.get("bounds"):
            levels.setdefault(d["theatre"].lower(), []).append((meta, d))
    for t in wanted:
        doc = layouts.theatre_layout(t.folder, stands.get(layouts._theatre_id(t.name), {}), tool)
        o, z, sp = layouts.counts(doc)
        if not o and not sp:
            print(f"{t.name}: no airbases found")
            continue
        path = out / f"{doc['level']}.layouts.json"
        layouts.write(path, doc)
        print(f"ok {path} {o} objectives, {sp} stands", flush=True)
        for meta, d in levels.get(t.name.lower(), []):
            b = d["bounds"]
            part = layouts.within(doc, d.get("level") or meta.stem, (b["x"][0], b["z"][0], b["x"][1], b["z"][1]))
            dest = meta.with_name(f"{part['level']}.layouts.json")
            o, z, sp = layouts.counts(part)
            if not o and not sp:
                dest.unlink(missing_ok=True)
                print(f"{part['level']}: no airbase inside", flush=True)
                continue
            layouts.write(dest, part)
            print(f"ok {dest} {o} objectives, {sp} stands", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        from . import update

        update.startup("heat3d_ext_dcs")
    except Exception:  # an update check never stops an export
        pass
    ap = argparse.ArgumentParser(prog="heat3d-dcs-maps", description="DCS World theatres into 3DHeat levels")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="the theatres installed, and whether each can be read")
    p.add_argument("--dcs", help="the DCS World folder (the one holding Mods\\terrains)")
    p.set_defaults(run=cmd_list)

    p = sub.add_parser("level", help="one theatre's ground and sea as a .glb level")
    p.add_argument("theatre", help="the folder name under Mods\\terrains, as list prints it")
    p.add_argument("-o", "--out", required=True, help="folder to write <name>.glb and <name>.json into")
    p.add_argument("--dcs", help="the DCS World folder")
    p.add_argument("--name", help="the level's name (default: the theatre's)")
    p.add_argument("--cell", type=float, default=0.0, help="thin the mesh to this many metres (default 0: the game's own triangles)")
    where = p.add_mutually_exclusive_group()
    where.add_argument("--around", nargs=3, type=float, metavar=("LAT", "LON", "KM"),
                       help="only a square this many km either side of a point")
    where.add_argument("--bounds", nargs=4, type=float, metavar=("X0", "Z0", "X1", "Z1"),
                       help="only this box, in DCS metres (x north, z east)")
    p.add_argument("--seabed", action="store_true", help="keep the sea floor as ground (default: left out)")
    p.add_argument("--no-water", action="store_true", help="leave out the flat sea")
    p.add_argument("--objects", choices=("models", "boxes", "none"), default="models",
                   help="the scene's placed objects: the theatre's own models in their levels of detail (default), "
                   "buildings as plain boxes (the earlier look), or none")
    p.add_argument("--no-trees", action="store_true", help="leave out the trees and bushes (with --objects models)")
    p.add_argument("--no-buildings", action="store_true", help="leave out the buildings of the theatre's scene "
                   "(the same as --objects none)")
    p.add_argument("--class-colours", action="store_true",
                   help="colour the ground by class only, not with the land's own colour where the theatre has it")
    p.add_argument("--max-gb", type=float, default=0.0,
                   help="a whole theatre in at most about this many GB (1.8 loads anywhere the page runs): the ground "
                   "thinned where nothing is lost, the biggest things and those near airfields kept")
    p.add_argument("--used", action="append", metavar="PATH",
                   help="with --max-gb: more places of ground units, where the ground stays as the game has it: a folder "
                   "of missions (.miz) or a table of x, z in DCS metres (the install's own missions are always read)")
    p.add_argument("--max-placed", type=int, default=20_000_000,
                   help="with --max-gb: how many placed things at most (default 20000000)")
    p.add_argument("--force", action="store_true", help="export a very large map whole at full detail")
    p.add_argument("--projection", nargs=3, type=float, metavar=("LON0", "FE", "FN"),
                   help="the theatre's Transverse Mercator constants, for one this tool does not know (see fit)")
    p.set_defaults(run=cmd_level)

    p = sub.add_parser("towns", help="a theatre's place names with DCS coordinates, as JSON")
    p.add_argument("theatre")
    p.add_argument("--dcs", help="the DCS World folder")
    p.set_defaults(run=cmd_towns)

    p = sub.add_parser("fit", help="a theatre's projection from a recording holding x, z, lat and lon")
    p.add_argument("recording", help=".parquet, .jsonl or .csv with columns lat, lon, x, z (DCS metres)")
    p.set_defaults(run=cmd_fit)

    p = sub.add_parser("ranges", help="weapon and sensor ranges from your own install, as JSON for the match replay")
    p.add_argument("-o", "--out", default="ranges.json", help="the .json to write (default: ranges.json here)")
    p.add_argument("--dcs", help="the DCS World folder")
    p.add_argument("--saved-games", help="the DCS Saved Games folder whose Mods to read too (default: found)")
    p.add_argument("--no-saved-games", action="store_true", help="read the install only, not mods in Saved Games")
    p.set_defaults(run=cmd_ranges)

    from . import gear

    gear.add_verbs(sub)

    p = sub.add_parser("layouts", help="each theatre's airbases, runways and parking stands as 3DHeat layouts")
    p.add_argument("theatres", nargs="*", help="folder names under Mods\\terrains (default: every one)")
    p.add_argument("-o", "--out", required=True,
                   help="the levels folder: writes <theatre>.layouts.json there, and beside each level of it found below")
    p.add_argument("--dcs", help="the DCS World folder")
    p.set_defaults(run=cmd_layouts)

    from . import reccli

    reccli.add(sub)

    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
