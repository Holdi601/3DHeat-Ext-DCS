"""
A whole theatre's ground within a size budget: fine where it matters, coarse where nothing is lost.

One cell size for a whole theatre (`level.cluster`) spends most of its triangles on flat desert and still ruins every
runway. Here every vertex is moved to one per block, as there, but the blocks differ in size (`BASE` metres times a
power of two; where even that is too coarse, the game's own vertices stay): a block is as large as its one vertex can still stand for the ground there within a tolerance, and the
tolerance is the one that meets the budget. Moving vertices alone never opens a crack between a large block and a small
one.

- How far off a block is, is measured with quadrics (Garland and Heckbert; Lindstrom's clustering with them): the
  distances of the block's vertex from the planes of all triangles around the vertices it replaces, and the vertex goes
  where they are least: onto a ridge, not beside it.
- The line where two kinds of ground meet (a shore, the edge of a road, a town or inland water) counts as an upright
  plane, so the line stays where it is (`EDGE`).
- Airfields (their taxiway files' boxes, `MARGIN` metres around) and runways keep the game's own triangles.
- Within `NEAR` metres of where ground units are (`used`: places from missions and matches) and of airfields no block is
  more than `TIGHT` metres off, whatever the rest takes: a tank there stands on the ground. That is a small part of a
  theatre. On roads and in towns, where units may go, a block is at most a `ROADS`th of the rest's tolerance off. Where
  a block of `BASE` metres is too coarse for that, the game's own vertices stay.
- The land and the flat sea share their blocks, so the shore of one is the shore of the other. A river or a lake lies
  as high as its banks (`level.water_level`): laid at sea level it would pull the banks down with it.

Two passes over the tiles, a few neighbouring ones (`BATCH`) in memory at a time: `measure` (how far off every block
is), then `build`.
"""

from __future__ import annotations

from typing import Callable, Iterable

import numpy as np

from . import rim
from .level import CLASSES, COLOURS, SEA, Level, Primitive, Region, classify, water_level
from .surface5 import Surface5

#: The smallest block (m), and how often it may double (50, 100, ... 1600 m).
BASE = 50.0
STEPS = 5
#: Metres around an airfield's points that keep the game's own triangles.
MARGIN = 400.0
#: How far (m) round the places ground units use the ground stays within `TIGHT` metres.
NEAR = 2000.0
TIGHT = 0.1
#: How many times nearer to the game's ground than elsewhere roads and towns are kept, but not below `ROAD` metres.
ROADS, ROAD = 25.0, 0.2
#: The cells (m) those places are noted in.
USE = 250.0
#: The most (m) a block anywhere may be off while there is another way to save.
FAR = 25.0
#: A smallest block less than this (m) off is not worth noting.
LEAST = 0.02
#: How much a metre a shore or a road's edge moves sideways counts against a metre the ground moves up or down, squared.
EDGE = 0.02
FEATURES = tuple(CLASSES.index(c) for c in ("road", "rail", "town", "water"))
LIVED = tuple(CLASSES.index(c) for c in ("road", "town"))
RUNWAY = CLASSES.index("runway")
#: How strongly a block's vertex is drawn to the middle of those it replaces, where the planes leave it free (flat ground).
HOLD = 1e-3
_BITS = 29
#: Vertices read at a time (a theatre has 25,000 tiles of 2,000 vertices: one by one, the calls cost more than the work).
BATCH = 100_000


def _reduce(key: np.ndarray, *cols: tuple[np.ndarray, Callable]) -> list[np.ndarray]:
    """The distinct keys in order, and each column reduced (`np.add`, `np.maximum`) over equal keys."""
    if not len(key):
        return [key] + [c for c, _ in cols]
    order = np.argsort(key, kind="stable")
    k = key[order]
    first = np.flatnonzero(np.concatenate([[True], k[1:] != k[:-1]]))
    return [k[first]] + [f.reduceat(c[order], first) for c, f in cols]


def _quadrics(p: np.ndarray, tri: np.ndarray, group: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per vertex the quadric of its triangles' planes (n x 10: xx xy xz yy yz zz, x y z, 1), the same of
    the ground alone, and their area. `group`: per
    triangle the kind of ground; an edge between two kinds adds an upright plane (a tile's own edge is none)."""
    n = len(p)
    a, b, c = p[tri[:, 0]], p[tri[:, 1]], p[tri[:, 2]]
    normal = np.cross(b - a, c - a)
    twice = np.linalg.norm(normal, axis=1)
    normal /= np.maximum(twice, 1e-12)[:, None]
    area = twice / 2
    planes = [(normal, -(normal * a).sum(1), area, tri[:, i]) for i in range(3)]
    # The edges between two kinds of ground.
    e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]).astype(np.int64)
    e.sort(axis=1)
    key = e[:, 0] * n + e[:, 1]
    g = np.tile(group.astype(np.int16), 3)
    order = np.argsort(key, kind="stable")
    same = key[order[1:]] == key[order[:-1]]
    line = np.zeros(len(key), bool)
    line[order[1:][same & (g[order[1:]] != g[order[:-1]])]] = True
    if line.any():
        u, v = e[line, 0], e[line, 1]
        d = p[v] - p[u]
        long = np.hypot(d[:, 0], d[:, 2])
        up = np.stack([-d[:, 2], np.zeros(len(d)), d[:, 0]], 1) / np.maximum(long, 1e-9)[:, None]
        for i in (u, v):
            planes.append((up, -(up * p[u]).sum(1), EDGE * long * long, i))
    q = np.zeros((n, 10))
    flat = q
    for i, (m, d, w, at) in enumerate(planes):
        if i == 3:
            flat = q.copy()
        four = (m[:, 0], m[:, 1], m[:, 2], d)
        for k, (r, c) in enumerate(((0, 0), (0, 1), (0, 2), (1, 1), (1, 2), (2, 2), (0, 3), (1, 3), (2, 3), (3, 3))):
            q[:, k] += np.bincount(at, w * four[r] * four[c], n)
    weight = sum(np.bincount(tri[:, i], area, n) for i in range(3))
    return q, flat, weight


def _moved(q: np.ndarray, o: np.ndarray) -> np.ndarray:
    """The quadrics seen from the points `o` (n x 3) as origin."""
    x, y, z = o.T
    xx, xy, xz, yy, yz, zz, bx, by, bz, c = q.T
    nx, ny, nz = bx + xx * x + xy * y + xz * z, by + xy * x + yy * y + yz * z, bz + xz * x + yz * y + zz * z
    return np.stack([xx, xy, xz, yy, yz, zz, nx, ny, nz, c + x * (bx + nx) + y * (by + ny) + z * (bz + nz)], 1)


def _best(q: np.ndarray, mean: np.ndarray, side: np.ndarray) -> np.ndarray:
    """Per block (its low corner as origin, `side` metres wide) the place least off its quadric: near `mean` where that
    leaves it free, never out of the block."""
    xx, xy, xz, yy, yz, zz, bx, by, bz, _ = q.T
    hold = HOLD * (xx + yy + zz) + 1e-9
    m = np.stack([np.stack([xx + hold, xy, xz], 1), np.stack([xy, yy + hold, yz], 1), np.stack([xz, yz, zz + hold], 1)], 1)
    r = np.stack([hold * mean[:, 0] - bx, hold * mean[:, 1] - by, hold * mean[:, 2] - bz], 1)
    p = np.linalg.solve(m, r[:, :, None])[:, :, 0]
    for a in (0, 2):
        p[:, a] = np.clip(p[:, a], 0, side)
    # The height that fits the place, now that it may have been moved back into the block.
    p[:, 1] = (hold * mean[:, 1] - by - xy * p[:, 0] - yz * p[:, 2]) / (yy + hold)
    return p


def _cost(q: np.ndarray, p: np.ndarray) -> np.ndarray:
    return np.maximum(_moved(q, p)[:, 9], 0.0)


class _Places:
    """Cells of `USE` metres that hold places, and the discs round them."""

    def __init__(self) -> None:
        self._cells: list[np.ndarray] = []

    def add(self, xz: np.ndarray) -> None:
        if len(xz):
            self._cells.append(np.unique(np.floor(np.asarray(xz, float) / USE).astype(np.int32), axis=0))

    def box(self, x0: float, z0: float, x1: float, z1: float) -> None:
        a = np.stack(np.meshgrid(np.arange(x0, x1 + USE, USE), np.arange(z0, z1 + USE, USE), indexing="ij"), -1)
        self.add(a.reshape(-1, 2))

    def near(self, radius: float) -> Callable[[np.ndarray, np.ndarray], np.ndarray]:
        """Whether points (x, z) lie within about `radius` metres of the places."""
        if not self._cells:
            return lambda x, z: np.zeros(len(x), bool)
        c = np.concatenate(self._cells)
        r = int(np.ceil(radius / USE))
        lo = c.min(0) - r - 1
        here = np.zeros(c.max(0) - lo + r + 2, bool)
        here[tuple((c - lo).T)] = True
        out = np.zeros_like(here)
        for d in range(-r, r + 1):
            w = int(np.sqrt(r * r - d * d))
            row = here[max(-d, 0):len(here) - max(d, 0)]
            run = np.zeros((len(row), row.shape[1] + 2 * w + 1), np.int32)
            run[:, w + 1:w + 1 + row.shape[1]] = np.cumsum(row, axis=1)
            run[:, w + 1 + row.shape[1]:] = run[:, [w + row.shape[1]]]
            out[max(d, 0):len(here) - max(-d, 0)] |= run[:, 2 * w + 1:] > run[:, :-2 * w - 1]
        shape = np.array(out.shape)

        def holds(x: np.ndarray, z: np.ndarray) -> np.ndarray:
            i = np.floor(np.stack([x, z], 1) / USE).astype(np.int64) - lo
            inside = ((i >= 0) & (i < shape)).all(1)
            got = np.zeros(len(i), bool)
            got[inside] = out[tuple(i[inside].T)]
            return got
        return holds


class Ground:
    """A theatre's ground and sea, thinned to a number of vertices."""

    def __init__(self, surface: Surface5, *, region: Region | None = None, seabed: bool = False, water: bool = True,
                 zones: Iterable[tuple[float, float, float, float]] = (), used: np.ndarray | None = None):
        zones = list(zones)
        self.surface = surface
        #: Where ground units are (with the airfields), and the roads and towns: `measure` adds those.
        self.used, self.roads = _Places(), _Places()
        if used is not None:
            self.used.add(np.asarray(used)[:, :2])
        for zone in zones:
            self.used.box(*zone)
        self.tight = TIGHT
        self.region = region
        self.seabed = seabed
        self.water = water
        self.zones = [(x0 - MARGIN, z0 - MARGIN, x1 + MARGIN, z1 + MARGIN) for x0, z0, x1, z1 in zones]
        self.tiles = [t for t in surface.ground_tiles if region is None or region.touches(t.world_bounds())]
        self.batches = self._batches()
        self._rim = rim.of_surface(surface, SEA)
        self._kept = 0  # vertices kept as they are
        #: Per size (doublings 0..STEPS): the blocks' keys, how far off a plane each is (never less than a part; `high`:
        #: the ground alone, without how far a shore or a road's edge moves sideways) and its rank (2 near ground units, 1 near roads and towns, 0 elsewhere). Of the smallest only those off at all.
        self.keys: list[np.ndarray] = []
        self.off: list[np.ndarray] = []
        self.high: list[np.ndarray] = []
        self.rank: list[np.ndarray] = []
        self.exact = np.zeros(0, np.int64)
        self._cls: list[np.ndarray] = []

    def _batches(self) -> list[list]:
        """The tiles in groups of neighbours: strips of 40 km, each from west to east."""
        def place(t):
            b = t.world_bounds()
            return (b[0] // 40_000, b[2])

        out, n = [], BATCH
        for t in sorted(self.tiles, key=place):
            if n + t.vertex_count > BATCH:
                out.append([])
                n = 0
            out[-1].append(t)
            n += t.vertex_count
        return out

    def _read(self, i: int):
        """Batch `i`: its vertices, triangles, their classes, which are sea and which inside the region, and per vertex the
        bounds of its tile (x0, z0, x1, z1)."""
        p, tri, sea, cls, box, at = [], [], [], [], [], 0
        for tile in self.batches[i]:
            q = self.surface.positions(tile)
            t, kinds = self.surface.ground(tile)
            if len(self._cls) <= i:
                cls.append(classify(self.surface, tile, t))
            p.append(q)
            tri.append(t.astype(np.int64) + at)
            sea.append((kinds & SEA) != 0)
            b = tile.world_bounds()
            box.append(np.broadcast_to([b[0], b[2], b[3], b[5]], (len(q), 4)))
            at += len(q)
        p, tri, sea, box = (np.concatenate(v) for v in (p, tri, sea, box))
        if cls:
            self._cls.append(np.concatenate(cls))
        use = ~self._rim.of(p, tri, sea)
        if self.region is not None:
            c = p[tri].mean(axis=1)
            use &= self.region.holds(c[:, 0], c[:, 2])
        return p, tri, self._cls[i], sea, use & (self.water | self.seabed | ~sea), box

    @staticmethod
    def _cells(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        half = 1 << (_BITS - 1)
        return (np.floor(p[:, 0] / BASE).astype(np.int64) + half, np.floor(p[:, 2] / BASE).astype(np.int64) + half)

    @staticmethod
    def _key(ix: np.ndarray, iz: np.ndarray, k) -> np.ndarray:
        return ((ix >> k) << _BITS) | (iz >> k)

    def _marks(self, p, tri, sea, use, cls):
        """Per vertex: used at all, on a runway or an airfield, under the sea only."""
        def of(sel):
            m = np.zeros(len(p), bool)
            m[tri[sel].ravel()] = True
            return m

        land, wet = of(use & ~sea), of(use & sea)
        exact = of(use & (cls == RUNWAY))
        lo, hi = p.min(0), p.max(0)
        for x0, z0, x1, z1 in self.zones:
            if hi[0] < x0 or lo[0] > x1 or hi[2] < z0 or lo[2] > z1:
                continue
            exact |= (p[:, 0] >= x0) & (p[:, 0] <= x1) & (p[:, 2] >= z0) & (p[:, 2] <= z1)
        used = land | wet
        return used, exact & used, wet & ~land

    def _shape(self, p, tri, sea, use, cls, deep):
        """The vertices around their middle (the water flat), that middle, each one's quadrics and area, and which triangles
        are a river's or a lake's."""
        mid = (p.min(0) + p.max(0)) / 2 * (1, 0, 1)
        q = p - mid
        river = np.zeros(len(tri), bool)
        if not self.seabed and sea.any():
            high = water_level(p, tri, sea)
            q[deep, 1] = high[deep]
            river = sea & (high[tri] > 0).any(1)
        group = np.where(sea, 100, np.where(np.isin(cls, FEATURES + (RUNWAY,)), cls, 0))
        quad, flat, area = _quadrics(q, tri[use], group[use])
        return q, mid, quad, flat, area, river

    @staticmethod
    def _corner(ix: np.ndarray, iz: np.ndarray, mid: np.ndarray) -> np.ndarray:
        """The low corners (from `mid`) of the cells `ix`, `iz` of `BASE` metres."""
        half = 1 << (_BITS - 1)
        return np.stack([(ix - half) * BASE - mid[0], np.zeros(len(ix)), (iz - half) * BASE - mid[2]], 1)

    def measure(self, progress: Callable[[int, int], None] | None = None) -> None:
        """How far off a plane every block of every size is."""
        found: list[list[tuple]] = [[] for _ in range(STEPS + 1)]
        exact_cells = []
        self._cls, self._kept = [], 0
        for i in range(len(self.batches)):
            if progress:
                progress(i, len(self.batches))
            p, tri, cls, sea, use, _box = self._read(i)
            used, exact, deep = self._marks(p, tri, sea, use, cls)
            at = np.flatnonzero(used)
            if not len(at):
                continue
            self.roads.add(p[tri[use & ~sea & np.isin(cls, LIVED)].ravel()][:, [0, 2]])
            q, mid, quad, flat, area, _river = self._shape(p, tri, sea, use, cls, deep)
            q, quad, flat, area, exact = q[at], quad[at], flat[at], area[at], exact[at]
            ix, iz = self._cells(p[at])
            self._kept += int(exact.sum())
            if exact.any():
                exact_cells.append(np.unique(self._key(ix[exact], iz[exact], 0)))
            base = self._key(ix, iz, 0)
            for k in range(STEPS + 1):
                keys, first, inv = np.unique(self._key(ix, iz, k), return_index=True, return_inverse=True)
                inv = inv.reshape(-1)
                n = len(keys)
                corner = self._corner(ix[first] >> k << k, iz[first] >> k << k, mid)
                count = np.bincount(inv, minlength=n)
                mean = np.stack([np.bincount(inv, q[:, a], n) / count for a in range(3)], 1) - corner
                block, level_ = (_moved(np.stack([np.bincount(inv, v[:, a], n) for a in range(10)], 1), corner)
                                 for v in (quad, flat))
                place = _best(block, mean, BASE * 2**k)
                weight = np.maximum(np.bincount(inv, area, n), 1e-6)
                off, high = (np.sqrt(_cost(v, place) / weight) for v in (block, level_))
                off[count == 1] = high[count == 1] = 0.0  # one vertex alone stays where it is
                off[np.bincount(inv, exact, n) > 0] = np.inf
                if k == 0:
                    some = (off > LEAST) & np.isfinite(off)  # an airfield's are counted already
                    found[0].append((keys[some], off[some].astype(np.float32), high[some].astype(np.float32), count[some].astype(np.int64)))
                elif k == 1:
                    _, one = np.unique(base, return_index=True)
                    parts = np.bincount(inv[one], minlength=n)
                    found[1].append((keys, off.astype(np.float32), high.astype(np.float32), parts.astype(np.int64)))
                else:
                    found[k].append((keys, off.astype(np.float32), high.astype(np.float32)))
        if progress:
            progress(len(self.batches), len(self.batches))
        self.exact = np.unique(np.concatenate(exact_cells)) if exact_cells else np.zeros(0, np.int64)
        self.keys, self.off, self.high = [], [], []
        for k in range(STEPS + 1):
            rows = found[k]
            key = np.concatenate([r[0] for r in rows]) if rows else np.zeros(0, np.int64)
            off, high = (np.concatenate([r[a] for r in rows]) if rows else np.zeros(0, np.float32) for a in (1, 2))
            if k < 2:
                n = np.concatenate([r[3] for r in rows]) if rows else np.zeros(0, np.int64)
                key, off, high, n = _reduce(key, (off, np.maximum), (high, np.maximum), (n, np.add))
                if k == 0:
                    self._own = n  # a smallest block's vertices
                else:
                    self._children = n
            else:
                key, off, high = _reduce(key, (off, np.maximum), (high, np.maximum))
            if k and len(self.keys[-1]):  # never less off than a part of it
                below, worst, highest = _reduce(self._parent(self.keys[-1]), (self.off[-1], np.maximum),
                                                (self.high[-1], np.maximum))
                at = np.searchsorted(key, below)
                off[at], high[at] = np.maximum(off[at], worst), np.maximum(high[at], highest)
            self.keys.append(key)
            self.off.append(off)
            self.high.append(high)
            found[k] = []
        self.ranks()

    def ranks(self, near: float = NEAR, roads: float = 0.0) -> None:
        """Every block's rank: of the 100 m blocks by where they are, of a larger one its parts' highest."""
        half = 1 << (_BITS - 1)
        used, lived = self.used.near(near), self.roads.near(roads)

        def at(key: np.ndarray) -> np.ndarray:
            x = (((key >> _BITS) << 1) - half) * BASE
            z = (((key & ((1 << _BITS) - 1)) << 1) - half) * BASE
            rank = np.zeros(len(key), np.int8)
            for a in (1e-3, 2 * BASE - 1e-3):  # a block lies in up to four cells
                for b in (1e-3, 2 * BASE - 1e-3):
                    rank = np.maximum(rank, np.maximum(used(x + a, z + b) * 2, lived(x + a, z + b) * 1))
            return rank.astype(np.int8)

        self.rank = [at(self._parent(self.keys[0])), at(self.keys[1])]
        for k in range(2, STEPS + 1):
            _, top = _reduce(self._parent(self.keys[k - 1]), (self.rank[-1], np.maximum))
            self.rank.append(top)

    def _fits(self, k: int, tolerance: float) -> np.ndarray:
        """Which blocks doubled `k` times may be one vertex."""
        high = np.array([np.inf, max(ROAD, tolerance / ROADS, self.tight), self.tight], np.float32)
        return (self.off[k] <= tolerance) & (self.high[k] <= high[self.rank[k]])

    @staticmethod
    def _parent(key: np.ndarray) -> np.ndarray:
        return ((key >> (_BITS + 1)) << _BITS) | ((key & ((1 << _BITS) - 1)) >> 1)

    def count(self, tolerance: float) -> int:
        """About how many vertices are left when blocks may be `tolerance` metres off."""
        left = self._kept + int((self._own[~self._fits(0, tolerance)] - 1).sum())
        fits = self._fits(1, tolerance)
        left += int(self._children[~fits].sum())
        for k in range(1, STEPS + 1):
            if k < STEPS:
                up = self._fits(k + 1, tolerance)
                left += int((~up[np.searchsorted(self.keys[k + 1], self._parent(self.keys[k][fits]))]).sum())
                fits = up
            else:
                left += int(fits.sum())
        return left

    def tolerance(self, vertices: int) -> float:
        """The smallest tolerance (m) that leaves at most `vertices` (-1: the game's own ground fits). Where even the
        ground near units alone is too much, `tight` grows with it."""
        if self.count(-1.0) <= vertices:
            return -1.0
        self.tight = TIGHT
        while self.count(FAR) > vertices and self.tight < FAR:
            self.tight *= 1.5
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
            at = np.searchsorted(self.keys[k], self._key(ix, iz, k))
            size[self._fits(k, tolerance)[at]] = k
        key = self._key(ix, iz, 0)
        if len(self.keys[0]):
            at = np.minimum(np.searchsorted(self.keys[0], key), len(self.keys[0]) - 1)
            size[(self.keys[0][at] == key) & ~self._fits(0, tolerance)[at]] = -1
        if len(self.exact):
            at = np.minimum(np.searchsorted(self.exact, key), len(self.exact) - 1)
            size[self.exact[at] == key] = -1
        return size

    def build(self, name: str, tolerance: float, progress: Callable[[int, int], None] | None = None) -> Level:
        """The level with blocks up to `tolerance` metres off a plane."""
        level = Level(name, tiles=len(self.tiles))
        sums: list[tuple] = []  # per batch: its blocks' keys, the settled ones' places, which are settled
        open_: list[tuple] = []  # per batch: the blocks a neighbour shares: key, sums, corner, side
        own: list[np.ndarray] = []  # per batch: the vertices kept as they are
        tris: list[tuple] = []
        for i in range(len(self.batches)):
            if progress:
                progress(i, len(self.batches))
            p, tri, cls, sea, use, box = self._read(i)
            used, _exact, deep = self._marks(p, tri, sea, use, cls)
            at = np.flatnonzero(used)
            if not len(at):
                continue
            q, mid, quad, _flat, _area, river = self._shape(p, tri, sea, use, cls, deep)
            q, quad = q[at], quad[at]
            ix, iz = self._cells(p[at])
            size = self._sizes(ix, iz, tolerance)
            merged = size >= 0
            k = size[merged]
            key = ((k + 1) << (2 * _BITS)) | self._key(ix[merged], iz[merged], k)
            keys, first, inv = np.unique(key, return_index=True, return_inverse=True)
            inv = inv.reshape(-1)
            n = len(keys)
            kk = k[first]
            bx, bz = ix[merged][first] >> kk << kk, iz[merged][first] >> kk << kk
            corner = self._corner(bx, bz, mid)
            block = _moved(np.stack([np.bincount(inv, quad[merged, a], n) for a in range(10)], 1), corner)
            count = np.bincount(inv, minlength=n)
            total = np.stack([np.bincount(inv, q[merged, a], n) for a in range(3)], 1) - corner * count[:, None]
            side = BASE * 2.0**kk
            # A block the neighbouring tile has a part of is settled when all parts are in; the others here.
            b = box[at[merged][first]]
            low = corner + mid
            inside = (low[:, 0] > b[:, 0]) & (low[:, 2] > b[:, 1]) & (low[:, 0] + side < b[:, 2]) & (low[:, 2] + side < b[:, 3])
            place = np.zeros((n, 3))
            if inside.any():
                mean = total[inside] / count[inside][:, None]
                place[inside] = np.where((count[inside] == 1)[:, None], mean, _best(block[inside], mean, side[inside])) + low[inside]
            out_ = ~inside
            open_.append((keys[out_], np.concatenate([block[out_], total[out_], count[out_][:, None]], 1), low[out_], side[out_]))
            sums.append((keys, place.astype(np.float64)[inside], inside))
            own.append(q[~merged] + mid)
            # The batch's own numbering: its merged vertices, then the kept ones.
            number = np.full(len(p), -1, np.int64)
            number[at[merged]] = inv
            number[at[~merged]] = len(keys) + np.arange(int((~merged).sum()))
            t = number[tri[use]]
            c = np.where(sea[use], len(CLASSES) + river[use], cls[use]).astype(np.uint8)
            alive = np.flatnonzero((t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2]))
            s = np.sort(t[alive], axis=1)
            n = len(keys) + len(own[-1]) + 1
            _, first = np.unique((s[:, 0] * n + s[:, 1]) * n + s[:, 2] if n < 2_000_000 else s,
                                 axis=None if n < 2_000_000 else 0, return_index=True)
            keep = alive[np.sort(first)]
            tris.append((t[keep].astype(np.uint32), c[keep], len(sums) - 1))
        if progress:
            progress(len(self.batches), len(self.batches))
        if not sums:
            return level
        shared = np.concatenate([o[0] for o in open_])
        order = np.argsort(shared, kind="stable")
        shared = shared[order]
        head = np.flatnonzero(np.concatenate([[True], shared[1:] != shared[:-1]])) if len(shared) else np.zeros(0, np.int64)
        done = np.zeros((0, 3))
        if len(head):
            total = np.add.reduceat(np.concatenate([o[1] for o in open_])[order], head, axis=0)
            low, side = (np.concatenate([o[a] for o in open_])[order][head] for a in (2, 3))
            mean = total[:, 10:13] / total[:, 13:]
            done = np.where(total[:, 13:] == 1, mean, _best(total[:, :10], mean, side)) + low
        key = np.concatenate([shared[head]] + [k[i] for k, _p, i in sums])
        order = np.argsort(key)
        key = key[order]
        pos = np.concatenate([np.concatenate([done] + [p for _k, p, _i in sums])[order], *own])
        del open_, done
        start = len(key) + np.concatenate([[0], np.cumsum([len(o) for o in own])])
        tri, cls = [], []
        for t, c, i in tris:
            lookup = np.concatenate([np.searchsorted(key, sums[i][0]), start[i] + np.arange(len(own[i]))])
            tri.append(lookup[t].astype(np.uint32))
            cls.append(c)
        del sums, own, tris
        tri, cls = np.concatenate(tri), np.concatenate(cls)
        for k, cname in enumerate(CLASSES + ("sea", "inland water")):
            sel = tri[cls == k]
            if not len(sel):
                continue
            sets = [(level.ground, cname, COLOURS[cname], False)] if k < len(CLASSES) else \
                [(level.water, cname, None, False)] * self.water if cname != "sea" else \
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
