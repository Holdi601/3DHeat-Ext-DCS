"""
A theatre's placed objects as instanced kinds: each model once, in every level of detail the theatre has for it,
and every placement of it as one instance (glTF `EXT_mesh_gpu_instancing`), so the 3DHeat viewer draws each
placement in the shape its distance asks for - the game's finest level close up ("Level detail: Full" draws it
everywhere), the coarser levels farther out, by the ranges the game itself switches at.

A kind is a node `props:<level> <model>` (buildings, bridges, fences, poles, ...) or `plants:<level> <model>`
(trees, bushes): its mesh the finest shape, `extras.lods` the coarser ones, `extras.lodDistances` the distance up
to which each shape but the last is drawn (metres: the `.m5` ranges where the theatre gives them).

Frames: a model's shape is in DCS's model frame (x forward, y up, z right) and a placement's axes are world axes
(x north, y up, z east), the glTF's own, so a placement is the rotation with columns x, z cross x, z (made exactly
orthonormal; the scene stores the axes as 16-bit values) and the position: no axis is mirrored and the game places
nothing mirrored, so a kind's instances are translation and rotation (glTF's TRS) exactly. A tree's placement has
the scene's size too (`SEED_SCALE`, see `scene5`: 0.3 to 1.0 of its model), the same on every axis (glTF's SCALE);
every other object is drawn at its model's own size (houses are 1 within 1 %; a power line's wire is stretched
along one axis, which a uniform size would not draw).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from . import buildings
from .terrainmodels import Model, Piece

#: The distances (metres) up to which a tree's levels but the last are drawn: the theatre's files give none.
TREE_DISTANCES = (120.0, 300.0, 800.0)
#: A model without `.m5` ranges: its first level is drawn up to this many times its radius, each next one twice
#: as far as the one before.
RADII = 40.0
#: Colour of an object that is not a building kind (poles, fences, wires, bridges, ...).
OBJECT_COLOUR = (0.60, 0.58, 0.55)


@dataclass
class Kind:
    """One model's placements, ready for `glb.write(kinds=...)`."""

    name: str
    prefix: str  # "props" or "plants"
    family: str  # "buildings", "objects" or "trees"
    #: [(verts float32 (k, 3), faces uint32 (m, 3), colours float32 (k, 3)[, pictures])], finest first; a shape laid
    #: with pictures has {"uv": (k, 2), "prims": [(first face, faces, picture name or None)]} fourth
    shapes: list
    labels: list  # "lod0", "lod1", ...
    lod_distances: list  # the distance up to which each shape but the last is drawn
    distance_source: str  # "game" (the theatre's .m5), "default" or "mixed"
    translation: np.ndarray  # (n, 3) float32, world metres
    rotation: np.ndarray  # (n, 4) float32 quaternions x y z w
    height: float  # the tallest placement's top above its foot
    stand_in: str | None = None  # the model whose shape stands in for this one's (no file holds its own)
    scale: np.ndarray | None = None  # (n,) float32 sizes, the same on every axis; None = every one 1

    @property
    def count(self) -> int:
        return len(self.translation)

    @property
    def triangles(self) -> list[int]:
        return [int(len(s[1])) for s in self.shapes]

    def nbytes(self) -> int:
        """The bytes its arrays take in a .glb (each array padded to four bytes)."""
        n = 0
        for v, f, _c, *tex in self.shapes:
            idx = 2 if len(v) <= 65535 else 4
            n += len(v) * 12 + len(v) * 4 + -(-f.size * idx // 4) * 4 + (len(v) * 8 if tex else 0)
        return n + self.count * (40 if self.scale is not None else 28)


def rotations(x_axis: np.ndarray, z_axis: np.ndarray) -> np.ndarray:
    """Placements' rotations (n, 3, 3), column vectors: the model's x, y, z axes in world axes, orthonormal (x as
    given, y = z cross x, z = x cross y)."""
    x = np.asarray(x_axis, np.float64)
    z = np.asarray(z_axis, np.float64)
    x = x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    y = np.cross(z, x)
    ny = np.linalg.norm(y, axis=1, keepdims=True)
    # z along x (a broken axis pair): stand the model upright.
    bad = ny[:, 0] < 1e-6
    if bad.any():
        up = np.broadcast_to([0.0, 1.0, 0.0], (int(bad.sum()), 3))
        y[bad] = up - x[bad] * np.einsum("ij,ij->i", up, x[bad])[:, None]
        ny = np.linalg.norm(y, axis=1, keepdims=True)
        y[ny[:, 0] < 1e-6] = (0.0, 1.0, 0.0)
        ny = np.linalg.norm(y, axis=1, keepdims=True)
    y = y / ny
    z = np.cross(x, y)
    return np.stack([x, y, z], axis=2)


def quaternions(r: np.ndarray) -> np.ndarray:
    """Rotation matrices (n, 3, 3), column vectors, as unit quaternions x y z w (Shepperd's method)."""
    r = np.asarray(r, np.float64)
    q = np.zeros((len(r), 4))
    tr = r[:, 0, 0] + r[:, 1, 1] + r[:, 2, 2]
    case = np.stack([tr, r[:, 0, 0], r[:, 1, 1], r[:, 2, 2]], 1).argmax(1)
    for c in range(4):
        s = case == c
        if not s.any():
            continue
        x = r[s]
        if c == 0:
            k = np.sqrt(np.maximum(tr[s] + 1.0, 1e-12)) * 2
            q[s] = np.stack([(x[:, 2, 1] - x[:, 1, 2]) / k, (x[:, 0, 2] - x[:, 2, 0]) / k,
                             (x[:, 1, 0] - x[:, 0, 1]) / k, 0.25 * k], 1)
        elif c == 1:
            k = np.sqrt(np.maximum(1.0 + x[:, 0, 0] - x[:, 1, 1] - x[:, 2, 2], 1e-12)) * 2
            q[s] = np.stack([0.25 * k, (x[:, 0, 1] + x[:, 1, 0]) / k, (x[:, 0, 2] + x[:, 2, 0]) / k,
                             (x[:, 2, 1] - x[:, 1, 2]) / k], 1)
        elif c == 2:
            k = np.sqrt(np.maximum(1.0 + x[:, 1, 1] - x[:, 0, 0] - x[:, 2, 2], 1e-12)) * 2
            q[s] = np.stack([(x[:, 0, 1] + x[:, 1, 0]) / k, 0.25 * k, (x[:, 1, 2] + x[:, 2, 1]) / k,
                             (x[:, 0, 2] - x[:, 2, 0]) / k], 1)
        else:
            k = np.sqrt(np.maximum(1.0 + x[:, 2, 2] - x[:, 0, 0] - x[:, 1, 1], 1e-12)) * 2
            q[s] = np.stack([(x[:, 0, 2] + x[:, 2, 0]) / k, (x[:, 1, 2] + x[:, 2, 1]) / k, 0.25 * k,
                             (x[:, 1, 0] - x[:, 0, 1]) / k], 1)
    return q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-12)


def lod_distances(model: Model) -> tuple[list[float], str]:
    """The distance up to which each of the model's levels but the last is drawn, and where they come from. A range
    the theatre does not give, or one not past the one before it, is filled in: a tree's from `TREE_DISTANCES`,
    another model's from its size (`RADII` radii, then twice the one before)."""
    n = len(model.levels) - 1
    lo, hi = np.asarray(model.bounds[:3]), np.asarray(model.bounds[3:])
    radius = max(float(np.linalg.norm(hi - lo)) / 2, 1.0)
    out: list[float] = []
    given = filled = 0
    for i in range(n):
        d = model.distances[i] if i < len(model.distances) else None
        prev = out[-1] if out else 0.0
        if d is not None and np.isfinite(d) and d > prev:
            given += 1
        else:
            filled += 1
            if model.tree:
                d = TREE_DISTANCES[i] if i < len(TREE_DISTANCES) else prev * 2
            else:
                d = prev * 2 if prev > 0 else RADII * radius
            d = max(float(d), prev * 1.25 if prev > 0 else 1.0)
        out.append(round(float(d), 3))
    return out, ("game" if not filled else "default" if not given else "mixed")


#: Names of tree models (a placed tree whose model no file holds is drawn as a stand-in tree).
TREE_NAME = re.compile(r"tree|shrub|bush|spruce|pine|palm|_fir|fir_|beech|_ash|cypress|poplar|mesquite|maple|oak")


def stand_in(tree: Model, name: str, box) -> Model:
    """A tree the theatre's files hold no shape for, drawn as `tree` scaled to its own box's height (the scene's)."""
    top = float(tree.bounds[4])
    want = float(box[4]) if box is not None and np.isfinite(box[4]) and box[4] > 0 else top
    s = float(np.clip(want / top, 0.2, 5.0)) if top > 0 else 1.0
    levels = [Piece(np.asarray(p.positions, np.float32) * np.float32(s), p.triangles, p.uv, p.colours, p.prims)
              for p in tree.levels]
    return Model(name, levels, [None] * len(levels), list(tree.shaders), tuple(float(v) * s for v in tree.bounds),
                 tree=True, stand_in=tree.name)


def family_of(model: Model, box: np.ndarray | None) -> tuple[str, str, tuple]:
    """(prefix, family, colour) of a model: trees are plants; a model the box path would draw as a building keeps
    that kind's colour."""
    if model.tree:
        return "plants", "trees", (0.27, 0.37, 0.18)
    kind = buildings.kind_of(model.name, np.asarray(model.bounds if box is None else box, np.float64))
    if kind is not None:
        return "props", "buildings", buildings.KIND_COLOURS[kind]
    return "props", "objects", OBJECT_COLOUR


def make_kind(model: Model, positions: np.ndarray, x_axis: np.ndarray, z_axis: np.ndarray,
              box: np.ndarray | None = None, scale: np.ndarray | None = None) -> Kind:
    """The kind of one model from its placements (world positions and axes, and for a tree its sizes: `scale`,
    one each; None or all 1 = the model's own size)."""
    prefix, family, colour = family_of(model, box)
    shapes = []
    for p in model.levels:
        v = np.ascontiguousarray(p.positions, np.float32)
        c = p.colours if p.colours is not None else np.broadcast_to(np.asarray(colour, np.float32), (len(v), 3))
        shape = (v, np.ascontiguousarray(p.triangles, np.uint32), np.asarray(c, np.float32))
        if p.prims and p.uv is not None and len(p.uv) == len(v):
            shape += ({"uv": np.asarray(p.uv, np.float32), "prims": list(p.prims)},)
        shapes.append(shape)
    dists, source = lod_distances(model)
    rot = rotations(x_axis, z_axis)
    # The tallest top: the model's box corners turned by each placement's rotation (its y row).
    lo, hi = model.bounds[:3], model.bounds[3:]
    corners = np.array([[a, b, c] for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])])
    size = None
    if scale is not None and model.tree and len(scale) == len(rot):
        size = np.asarray(scale, np.float32)
        if np.all(size == 1):
            size = None
    tops = corners @ rot[:, 1, :].T  # (8, n)
    if size is not None:
        tops = tops * size
    top = float(tops.max()) if len(rot) else 0.0
    return Kind(model.name, prefix, family, shapes, [f"lod{i}" for i in range(len(shapes))], dists, source,
                np.asarray(positions, np.float32), quaternions(rot).astype(np.float32), max(top, 0.0),
                model.stand_in, size)


def kinds(inst, names: list[str], models: dict[str, Model], boxes: np.ndarray | None = None,
          trees: bool = True) -> tuple[list[Kind], np.ndarray]:
    """The kinds of a scene's placements (`scene5.Instances`, model indices into `names`) whose model is in
    `models` (lower-case names), trees left out unless `trees`. Returns the kinds and, per placement, whether a
    kind draws it."""
    drawn = np.zeros(len(inst), bool)
    out: list[Kind] = []
    if not len(inst):
        return out, drawn
    order = np.argsort(inst.model, kind="stable")
    ids, starts = np.unique(inst.model[order], return_index=True)
    ends = list(starts[1:]) + [len(order)]
    for m, a, b in zip(ids.tolist(), starts.tolist(), ends):
        model = models.get(names[m].lower())
        if model is None or not model.levels or (model.tree and not trees):
            continue
        sel = order[a:b]
        out.append(make_kind(model, inst.position[sel], inst.x_axis[sel], inst.z_axis[sel],
                             None if boxes is None else boxes[m], inst.sizes()[sel]))
        drawn[sel] = True
    return out, drawn
