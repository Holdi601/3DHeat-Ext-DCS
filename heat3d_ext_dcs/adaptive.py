"""
A whole theatre's ground within a size budget: fine where it matters, coarse where nothing is lost.

One cell size for a whole theatre (`level.cluster`) spends most of its triangles on flat desert and still ruins every
runway. Here every vertex is moved to one per block, as there, but the blocks differ in size (`BASE` metres times a
power of two): a block is as large as its ground stays within a tolerance of a plane, and the tolerance is the one
that meets the budget. Moving vertices alone never opens a crack between a large block and a small one.

- Airfields (their taxiway files' boxes, `MARGIN` metres around) and runways keep the game's own triangles.
- Blocks with a shore, a road, a railway, a town or inland water count as at least `FEATURE` metres off, more the
  larger they are, so they stay smaller than their height alone asks for.
- The land and the flat sea share their blocks, so the shore of one is the shore of the other.

Two passes over the tiles, each tile alone in memory: `measure` (how far off every block is), then `build`.
"""

from __future__ import annotations

from typing import Callable, Iterable

import numpy as np

from .level import CLASSES, COLOURS, SEA, Level, Primitive, Region, classify
from .surface5 import Surface5

#: The smallest block (m), and how often it may double (50, 100, ... 1600 m).
BASE = 50.0
STEPS = 5
#: Metres around an airfield's points that keep the game's own triangles.
MARGIN = 400.0
#: How far off (m) a block with a feature counts at least, per doubling.
FEATURE = (0.0, 0.8, 2.5, 8.0, 25.0, 80.0)
FEATURES = tuple(CLASSES.index(c) for c in ("road", "rail", "town", "water"))
RUNWAY = CLASSES.index("runway")
#: A shore or road vertex says where its block's one vertex goes (the others hardly count).
PULL = 50.0
_BITS = 29


def _reduce(key: np.ndarray, *cols: tuple[np.ndarray, Callable]) -> list[np.ndarray]:
    """The distinct keys in order, and each column reduced (`np.add`, `np.maximum`) over equal keys."""
    if not len(key):
        return [key] + [c for c, _ in cols]
    order = np.argsort(key, kind="stable")
    k = key[order]
    first = np.flatnonzero(np.concatenate([[True], k[1:] != k[:-1]]))
    return [k[first]] + [f.reduceat(c[order], first) for c, f in cols]


def _off_plane(inv: np.ndarray, n: int, x: np.ndarray, z: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Per group, the root mean square distance (m, in height) of its points from their best plane."""
    c = np.bincount(inv, minlength=n).astype(np.float64)
    mean = lambda v: np.bincount(inv, v, n) / c  # noqa: E731
    dx, dz, dy = (v - mean(v)[inv] for v in (x, z, y))
    xx, zz, yy = mean(dx * dx), mean(dz * dz), mean(dy * dy)
    xz, xy, zy = mean(dx * dz), mean(dx * dy), mean(dz * dy)
    det = xx * zz - xz * xz
    flat = det <= 1e-9 * np.maximum(xx * zz, 1e-9)  # all on one line: no plane, the height itself counts
    det = np.where(flat, 1.0, det)
    a, b = (xy * zz - zy * xz) / det, (zy * xx - xy * xz) / det
    return np.sqrt(np.maximum(np.where(flat, yy, yy - a * xy - b * zy), 0.0))


class Ground:
    """A theatre's ground and sea, thinned to a number of vertices."""

    def __init__(self, surface: Surface5, *, region: Region | None = None, seabed: bool = False, water: bool = True,
                 zones: Iterable[tuple[float, float, float, float]] = ()):
        self.surface = surface
        self.region = region
        self.seabed = seabed
        self.water = water
        self.zones = [(x0 - MARGIN, z0 - MARGIN, x1 + MARGIN, z1 + MARGIN) for x0, z0, x1, z1 in zones]
        self.tiles = [t for t in surface.ground_tiles if region is None or region.touches(t.world_bounds())]
        #: Per size (doublings 1..STEPS): the blocks' keys, and how far off a plane each is (never less than a part).
        self.keys: list[np.ndarray] = []
        self.off: list[np.ndarray] = []
        self.exact = np.zeros(0, np.int64)
        self._cls: list[np.ndarray] = []
        self._gone: list[np.ndarray] = []  # what the tolerance has to pass for a vertex of each size to go

    def _tile(self, tile):
        """A tile's vertices, its triangles inside the region with their classes, and which are sea."""
        p = self.surface.positions(tile)
        tri, kinds = self.surface.ground(tile)
        sea = (kinds & SEA) != 0
        use = np.ones(len(tri), bool)
        if self.region is not None:
            c = p[tri].mean(axis=1)
            use = self.region.holds(c[:, 0], c[:, 2])
        return p, tri, sea, use & (self.water | self.seabed | ~sea)

    @staticmethod
    def _cells(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        half = 1 << (_BITS - 1)
        return (np.floor(p[:, 0] / BASE).astype(np.int64) + half, np.floor(p[:, 2] / BASE).astype(np.int64) + half)

    @staticmethod
    def _key(ix: np.ndarray, iz: np.ndarray, k) -> np.ndarray:
        return ((ix >> k) << _BITS) | (iz >> k)

    def _marks(self, p, tri, sea, use, cls):
        """Per vertex: used at all, on a shore or a feature's triangle, on a runway or an airfield."""
        n = len(p)

        def of(sel):
            m = np.zeros(n, bool)
            m[tri[sel].ravel()] = True
            return m

        land, wet = of(use & ~sea), of(use & sea)
        feature = (land & wet) | of(use & np.isin(cls, FEATURES))
        exact = of(use & (cls == RUNWAY))
        for x0, z0, x1, z1 in self.zones:
            exact |= (p[:, 0] >= x0) & (p[:, 0] <= x1) & (p[:, 2] >= z0) & (p[:, 2] <= z1)
        used = land | wet
        return used, feature & used, exact & used, wet & ~land

    def measure(self, progress: Callable[[int, int], None] | None = None) -> None:
        """How far off a plane every block of every size is."""
        found: list[list[tuple]] = [[] for _ in range(STEPS)]
        exact_cells = []
        for i, tile in enumerate(self.tiles):
            if progress:
                progress(i, len(self.tiles))
            p, tri, sea, use = self._tile(tile)
            cls = classify(self.surface, tile, tri)
            self._cls.append(cls)
            used, feature, exact, deep = self._marks(p, tri, sea, use, cls)
            at = np.flatnonzero(used)
            if not len(at):
                continue
            q, feature, exact = p[at], feature[at], exact[at]
            y = np.where(deep[at] & (not self.seabed), 0.0, q[:, 1])
            ix, iz = self._cells(q)
            if exact.any():
                exact_cells.append(np.unique(self._key(ix[exact], iz[exact], 0)))
            base = self._key(ix, iz, 0)
            for k in range(1, STEPS + 1):
                keys, inv = np.unique(self._key(ix, iz, k), return_inverse=True)
                inv = inv.reshape(-1)
                off = _off_plane(inv, len(keys), q[:, 0], q[:, 2], y)
                has = np.bincount(inv, feature, len(keys)) > 0
                off = np.where(has, np.maximum(off, FEATURE[k]), off)
                off[np.bincount(inv, exact, len(keys)) > 0] = np.inf
                if k == 1:
                    ub, first = np.unique(base, return_index=True)
                    n = np.bincount(inv[first], minlength=len(keys))
                    found[0].append((keys, off.astype(np.float32), n.astype(np.int64)))
                else:
                    found[k - 1].append((keys, off.astype(np.float32)))
        if progress:
            progress(len(self.tiles), len(self.tiles))
        self.exact = np.unique(np.concatenate(exact_cells)) if exact_cells else np.zeros(0, np.int64)
        self.keys, self.off, self._gone = [], [], []
        for k in range(1, STEPS + 1):
            rows = found[k - 1]
            key = np.concatenate([r[0] for r in rows]) if rows else np.zeros(0, np.int64)
            off = np.concatenate([r[1] for r in rows]) if rows else np.zeros(0, np.float32)
            if k == 1:
                n = np.concatenate([r[2] for r in rows]) if rows else np.zeros(0, np.int64)
                key, off, n = _reduce(key, (off, np.maximum), (n, np.add))
                self._children = n
            else:
                key, off = _reduce(key, (off, np.maximum))
                # Never less off than a part of it.
                below, worst = _reduce(self._parent(self.keys[-1]), (self.off[-1], np.maximum))
                off = np.maximum(off, worst[np.searchsorted(below, key)])
            self.keys.append(key)
            self.off.append(off)
            found[k - 1] = []

    @staticmethod
    def _parent(key: np.ndarray) -> np.ndarray:
        return ((key >> (_BITS + 1)) << _BITS) | ((key & ((1 << _BITS) - 1)) >> 1)

    def count(self, tolerance: float) -> int:
        """About how many vertices are left when blocks may be `tolerance` metres off."""
        left = int(self._children[self.off[0] > tolerance].sum())
        for k in range(STEPS):
            fits = self.off[k] <= tolerance
            if k + 1 < STEPS:
                up = self.off[k + 1][np.searchsorted(self.keys[k + 1], self._parent(self.keys[k][fits]))]
                left += int((up > tolerance).sum())
            else:
                left += int(fits.sum())
        return left

    def tolerance(self, vertices: int) -> float:
        """The smallest tolerance (m) that leaves at most `vertices` (0: everything fits at `BASE` metres)."""
        if self.count(-1.0) <= vertices:
            return -1.0
        lo, hi = 1e-3, 1e3
        if self.count(lo) <= vertices:
            return lo
        for _ in range(22):
            mid = (lo * hi) ** 0.5
            if self.count(mid) <= vertices:
                hi = mid
            else:
                lo = mid
        return hi

    def _sizes(self, ix: np.ndarray, iz: np.ndarray, tolerance: float) -> np.ndarray:
        """Per vertex, how often its block is doubled; -1 where the game's own vertex stays."""
        size = np.zeros(len(ix), np.int64)
        for k in range(1, STEPS + 1):
            at = np.searchsorted(self.keys[k - 1], self._key(ix, iz, k))
            size[self.off[k - 1][at] <= tolerance] = k
        if len(self.exact):
            key = self._key(ix, iz, 0)
            at = np.minimum(np.searchsorted(self.exact, key), len(self.exact) - 1)
            size[self.exact[at] == key] = -1
        return size

    def build(self, name: str, tolerance: float, progress: Callable[[int, int], None] | None = None) -> Level:
        """The level with blocks up to `tolerance` metres off a plane."""
        level = Level(name, tiles=len(self.tiles))
        sums: list[tuple] = []  # per tile: the keys of its merged vertices, their weighted sums
        own: list[np.ndarray] = []  # per tile: the vertices kept as they are
        tris: list[tuple] = []
        for i, tile in enumerate(self.tiles):
            if progress:
                progress(i, len(self.tiles))
            p, tri, sea, use = self._tile(tile)
            cls = self._cls[i]
            used, feature, _exact, deep = self._marks(p, tri, sea, use, cls)
            at = np.flatnonzero(used)
            if not len(at):
                continue
            q = p[at]
            if not self.seabed:
                q[deep[at], 1] = 0.0
            ix, iz = self._cells(q)
            size = self._sizes(ix, iz, tolerance)
            merged = size >= 0
            k = size[merged]
            key = ((k + 1) << (2 * _BITS)) | self._key(ix[merged], iz[merged], k)
            keys, inv = np.unique(key, return_inverse=True)
            inv = inv.reshape(-1)
            w = np.where(feature[at][merged], PULL, 1.0)
            sums.append((keys, *(np.bincount(inv, w * q[merged, a], len(keys)) for a in range(3)),
                         np.bincount(inv, w, len(keys))))
            own.append(q[~merged])
            # The tile's own numbering: its merged vertices, then the kept ones.
            number = np.full(len(p), -1, np.int64)
            number[at[merged]] = inv
            number[at[~merged]] = len(keys) + np.arange(int((~merged).sum()))
            t = number[tri[use]]
            c = np.where(sea[use], len(CLASSES), cls[use]).astype(np.uint8)
            alive = np.flatnonzero((t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2]))
            s = np.sort(t[alive], axis=1)
            n = len(keys) + len(own[-1]) + 1
            _, first = np.unique((s[:, 0] * n + s[:, 1]) * n + s[:, 2] if n < 2_000_000 else s,
                                 axis=None if n < 2_000_000 else 0, return_index=True)
            keep = alive[np.sort(first)]
            tris.append((t[keep].astype(np.uint32), c[keep], len(sums) - 1))
        if progress:
            progress(len(self.tiles), len(self.tiles))
        if not sums:
            return level
        key, sx, sy, sz, sw = _reduce(np.concatenate([s[0] for s in sums]),
                                      *((np.concatenate([s[a] for s in sums]), np.add) for a in range(1, 5)))
        pos = np.concatenate([np.stack([sx / sw, sy / sw, sz / sw], 1), *own])
        start = len(key) + np.concatenate([[0], np.cumsum([len(o) for o in own])])
        tri, cls = [], []
        for t, c, i in tris:
            lookup = np.concatenate([np.searchsorted(key, sums[i][0]), start[i] + np.arange(len(own[i]))])
            tri.append(lookup[t].astype(np.uint32))
            cls.append(c)
        del sums, own, tris
        tri, cls = np.concatenate(tri), np.concatenate(cls)
        for k, cname in enumerate(CLASSES + ("sea",)):
            sel = tri[cls == k]
            if not len(sel):
                continue
            sets = [(level.ground, cname, COLOURS[cname], False)] if cname != "sea" else \
                [(level.water, "sea", None, True)] * self.water + \
                [(level.ground, "seabed", COLOURS["seabed"], False)] * self.seabed
            for out, label, colour, flat in sets:
                on = np.zeros(len(pos), bool)
                on[sel.ravel()] = True
                number = np.cumsum(on, dtype=np.int64) - 1
                q = pos[on].astype(np.float32)
                if flat:
                    q[:, 1] = 0.0
                out.append(Primitive(q, number[sel].astype(np.uint32), colour, label))
                level.classes[label] = len(sel)
        return level
