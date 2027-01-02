"""
A whole theatre as one level that still loads: `level --max-gb` fills a size instead of failing at it.

- The placed things: the theatre's own models, the biggest and those near airfields first (`placed.Choice`), at most
  `MOST` of them. A building no file holds a model for is a plain box, instanced like a model.
- The pictures: every model's, made smaller together until they fit beside the ground's own (`PIXELS`).
- The ground gets what is left, thinned where nothing is lost (`adaptive.Ground`).
"""

from __future__ import annotations

import numpy as np

from . import adaptive, buildings, glb, placed, terrainkinds, terrainmodels
from .level import Level
from .scene5 import Scene5
from .surface5 import Surface5

#: Placements at most: each is 48 bytes on the graphics card, whatever it shows.
MOST = 20_000_000
#: The ground's share of the size, at least.
GROUND = 0.45
#: Pixels of all the models' pictures together. The page packs them and the ground's picture (4096 x 4096) into one
#: of 8192 x 8192 and shrinks them all alike when they do not fit.
PIXELS = 36_000_000
#: Pixels a side a model's picture is read at.
SIDE = 512
#: Bytes a vertex of the ground takes in the file: place, colour, picture coordinates and two triangles.
VERTEX = 52


def shrink(pictures: dict, pixels: int = PIXELS) -> int:
    """Halve the largest pictures until all together have at most `pixels`; returns the longest side left."""
    from PIL import Image

    def total():
        return sum(p.shape[0] * p.shape[1] for p in pictures.values())

    def side():
        return max((max(p.shape[:2]) for p in pictures.values()), default=0)

    while pictures and total() > pixels and side() > 8:
        s = side()
        for k, p in pictures.items():
            if max(p.shape[:2]) == s:
                size = (max(1, p.shape[1] // 2), max(1, p.shape[0] // 2))
                # Channel by channel: a picture's alpha does not weigh its colour.
                pictures[k] = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(p[:, :, c])).resize(size, Image.BOX))
                                        for c in range(p.shape[2])], 2)
    return side()


def box_model(name: str, box: np.ndarray) -> terrainmodels.Model:
    """A plain box as a model, for a building no file holds a shape for."""
    lo, hi = np.asarray(box[:3], float), np.asarray(box[3:], float)
    v = np.array([[(lo, hi)[i >> a & 1][a] for a in range(3)] for i in range(8)], np.float32)
    f = np.array([[0, 5, 4], [0, 1, 5], [2, 7, 3], [2, 6, 7], [0, 6, 2], [0, 4, 6], [1, 7, 5], [1, 3, 7],
                  [0, 3, 1], [0, 2, 3], [4, 7, 6], [4, 5, 7]], np.uint32)
    return terrainmodels.Model(name, [terrainmodels.Piece(v, f)], [None], ["box"], (*lo, *hi))


def objects(t, region, trees: bool, airfields: list, most: int = MOST, say=lambda m: None) -> dict:
    """The scene's heaviest placements as instanced kinds (as `cli._objects`), and what was left out."""
    lib = terrainmodels.Library(t.folder, side=SIDE, lean=True)
    with Scene5(t.scene) as sc:
        where = lib.where()
        names, boxes = sc.models, sc.boxes
        low = [n.lower() for n in names]
        file = np.array([n in where for n in low], bool)
        plant = np.array([n in where and where[n].parent.name.lower() == "surfacedetails"
                          or n not in where and bool(terrainkinds.TREE_NAME.search(n)) for n in low], bool)
        built = np.zeros(len(low), bool)
        built[list(buildings.model_kinds(names, boxes))] = True
        weight = placed.weights(names, boxes, built & ~plant)
        weight[~file & ~(built & ~plant)] = 0  # nothing to draw it with
        if not trees:
            weight[plant] = 0
        choice = placed.Choice(sc, weight, plant, airfields, region)
        choice.measure(most)
        say(f"  {int(choice.placed.sum()):,} things placed; {most:,} at most are drawn, buildings, big things and those "
            f"near airfields first (weight {choice.floor:.1f} m and more)")
        inst = sc.instances(touches=None if region is None else region.touches, pick=choice)
    kept = np.bincount(inst.model, minlength=len(names))
    models = lib.load([names[m] for m in np.flatnonzero(kept) if file[m]])
    boxed = set()
    for m in np.flatnonzero(kept):
        if low[m] not in models and built[m]:
            models[low[m]] = box_model(low[m], boxes[m])
            boxed.add(int(m))
    kinds, drawn = terrainkinds.kinds(inst, names, models, boxes, trees=trees)
    from collections import Counter

    missing = Counter({names[m]: int(choice.placed[m]) for m in np.flatnonzero(choice.placed) if not file[m] and not built[m]})
    left = choice.placed - np.bincount(inst.model[drawn], minlength=len(names))
    side = shrink(lib.pictures)
    return {"kinds": kinds, "placed": int(choice.placed.sum()), "drawn": int(drawn.sum()), "modelled": set(),
            "missing": missing, "errors": dict(lib.errors), "pictures": lib.pictures, "pictured": lib.pictured,
            "budget": {"most": most, "least_weight_m": round(choice.floor, 2),
                       "building_weight": placed.BUILDING,
                       "near_airfields": [list(n) for n in placed.NEAR], "picture_side": side,
                       "trees_placed": int(choice.placed[plant].sum()), "trees_drawn": int(kept[plant].sum()),
                       "buildings_placed": int(choice.placed[built & ~plant].sum()),
                       "buildings_drawn": int(kept[built & ~plant].sum()),
                       "buildings_as_boxes": int(kept[list(boxed)].sum()) if boxed else 0,
                       "left_out": {names[m]: int(left[m]) for m in np.argsort(-left, kind="stable")[:40] if left[m] > 0}}}


def ground(surface: Surface5, name: str, room: float, *, region=None, seabed=False, water=True, airfields=(),
           used=None, progress=None, say=lambda m: None) -> tuple[Level, float]:
    """The ground in at most about `room` bytes, and the tolerance (m) it took. `used`: places of ground units."""
    g = adaptive.Ground(surface, region=region, seabed=seabed, water=water, zones=airfields, used=used)
    g.measure(progress)
    want = int(room / VERTEX)
    level, tolerance = Level(name), -1.0
    for _ in range(3):
        tolerance = g.tolerance(want)
        level = g.build(name, tolerance, progress)
        got = glb.size(level.parts())
        say(f"  ground: {level.triangle_count:,} triangles, {got / 1e6:.0f} MB, "
            + (f"thinned where that moves it less than about {tolerance:.2g} m "
               f"({min(g.tight, tolerance):.2g} m near ground units, "
               f"{min(max(adaptive.ROAD, tolerance / adaptive.ROADS, g.tight), tolerance):.2g} m on roads and in towns)" if tolerance > 0 else "the game's own"))
        if got <= room * 1.02 or tolerance < 0:
            break
        want = int(want * room / got * 0.98)
    return level, tolerance
