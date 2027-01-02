"""The ground within a size budget: blocks of different sizes, no cracks, airfields as they are."""

from __future__ import annotations

import numpy as np
import pytest

from heat3d_ext_dcs import adaptive, level
from heat3d_ext_dcs.level import CLASSES


class Tile:
    def __init__(self, positions, tri, kinds, cls):
        self.p, self.tri, self.kinds, self.cls = positions, tri, kinds, cls
        self.vertex_count = len(positions)

    def world_bounds(self):
        return (*self.p.min(0), *self.p.max(0))


class Surface:
    """Tiles of made-up ground, read the way `Surface5` hands them out."""

    def __init__(self, tiles):
        self.ground_tiles = tiles

    def positions(self, t):
        return t.p.copy()

    def ground(self, t):
        return t.tri, t.kinds


def height(x, z):
    """Flat in the west, hills in the east."""
    return np.where(x > 6000, 120 * np.sin(x / 300) * np.cos(z / 260), 3.0) + 5.0


def tile(x0, z0, n=65, step=100.0, sea_below=None, road_z=None):
    ax = np.arange(n) * step
    x, z = np.meshgrid(x0 + ax, z0 + ax, indexing="ij")
    p = np.stack([x.ravel(), height(x, z).ravel(), z.ravel()], 1)
    a = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)).ravel()
    tri = np.concatenate([np.stack([a, a + 1, a + n], 1), np.stack([a + 1, a + n + 1, a + n], 1)])
    mid = p[tri].mean(1)
    sea = np.zeros(len(tri), bool) if sea_below is None else mid[:, 2] < sea_below
    cls = np.zeros(len(tri), np.uint8)
    if road_z is not None:
        cls[(mid[:, 2] > road_z) & (mid[:, 2] < road_z + step)] = CLASSES.index("road")
    cls[sea] = 0
    if sea_below is not None:
        p[p[:, 2] < sea_below, 1] = -20.0
        p[p[:, 2] == sea_below, 1] = 0.0
    return Tile(p, tri, sea.astype(np.uint32), cls)


@pytest.fixture(autouse=True)
def _classes(monkeypatch):
    monkeypatch.setattr(adaptive, "classify", lambda surface, t, tri: t.cls)


def _edges(prims):
    """How many triangles use each edge, by the places of its ends."""
    count = {}
    for p in prims:
        q = np.round(p.positions[:, [0, 2]].astype(np.float64), 2)
        for t in p.triangles:
            c = [tuple(q[i]) for i in t]
            for a, b in ((0, 1), (1, 2), (2, 0)):
                e = tuple(sorted((c[a], c[b])))
                count[e] = count.get(e, 0) + 1
    return count


def _level(tiles, share, **kw):
    g = adaptive.Ground(Surface(tiles), **kw)
    g.measure()
    full = sum(t.vertex_count for t in tiles)
    tol = g.tolerance(int(full * share))
    return g, g.build("T", tol), full


def test_the_flat_goes_first_and_the_hills_stay():
    tiles = [tile(0, 0), tile(6400, 0)]
    g, lv, full = _level(tiles, 0.35)
    p = np.concatenate([q.positions for q in lv.ground])
    flat, hills = p[p[:, 0] < 5500], p[p[:, 0] > 6500]
    assert len(p) <= 0.4 * full
    assert len(hills) > 10 * len(flat)
    # The hills are still where they were: every vertex left lies near the ground it stands for.
    assert np.abs(hills[:, 1] - height(hills[:, 0], hills[:, 2])).max() < 25


def test_no_cracks_between_blocks_or_tiles():
    tiles = [tile(0, 0), tile(6400, 0), tile(0, 6400), tile(6400, 6400)]
    _, lv, _ = _level(tiles, 0.3)
    size = 12800
    open_edges = [e for e, n in _edges(lv.ground).items() if n == 1]
    assert open_edges
    # An edge with one triangle only is on the map's outer edge, never inside.
    inside = [e for e in open_edges if all(1700 < v < size - 1700 for c in e for v in c)]
    assert inside == []


def test_an_airfield_keeps_the_games_own_triangles():
    tiles = [tile(0, 0), tile(6400, 0)]
    _, lv, _ = _level(tiles, 0.1, zones=[(2000.0, 2000.0, 3000.0, 3000.0)])
    p = np.concatenate([q.positions for q in lv.ground])
    in_zone = (p[:, 0] >= 1600) & (p[:, 0] <= 3400) & (p[:, 2] >= 1600) & (p[:, 2] <= 3400)
    whole = {(float(x), float(z)) for x in range(1600, 3401, 100) for z in range(1600, 3401, 100)}
    assert whole <= {(float(a), float(b)) for a, b in p[in_zone][:, [0, 2]]}


def test_roads_and_shores_stay_finer_than_the_plain_around_them():
    plain = _level([tile(0, 0)], 0.05)[1]
    g, lv, _ = _level([tile(0, 0, road_z=3000.0)], 0.12)
    assert lv.classes["road"] > 0
    road = next(q for q in lv.ground if q.label == "road")
    assert np.abs(road.positions[:, 2] - 3050).max() <= 130
    assert sum(len(q.positions) for q in lv.ground) > sum(len(q.positions) for q in plain.ground)


def test_land_and_sea_meet_at_the_same_shore():
    g, lv, _ = _level([tile(0, 0, sea_below=2500.0)], 0.12)
    sea = lv.water[0].positions
    land = np.concatenate([q.positions for q in lv.ground])
    assert np.all(sea[:, 1] == 0)
    shore = {(float(x), float(z)) for x, z in sea[sea[:, 2] > 2400][:, [0, 2]]}
    assert shore and shore <= {(float(x), float(z)) for x, z in land[:, [0, 2]]}
    assert land[:, 2].min() >= 2400


def _river():
    """Flat land at 8 m and a river 600 m wide in a bed at -1 m, marked like the sea (the Nile in Sinai)."""
    t = tile(0, 0, n=60)
    mid = t.p[t.tri].mean(1)
    t.kinds = ((mid[:, 2] > 3000) & (mid[:, 2] < 3600)).astype(np.uint32)
    t.p[(t.p[:, 2] > 3000) & (t.p[:, 2] < 3600), 1] = -1.0
    return t


def test_a_river_lies_as_high_as_its_banks_and_does_not_pull_them_down():
    # Laid at sea level it pulled the Nile's banks down by up to 20 m (2026-12-31).
    _, lv, _ = _level([_river()], 0.1)
    assert lv.classes["inland water"] > 0 and "sea" not in lv.classes
    for q in lv.ground + lv.water:
        assert np.abs(q.positions[:, 1] - 8.0).max() < 0.05


def test_the_plain_grid_lays_a_river_the_same_way(monkeypatch):
    monkeypatch.setattr(level, "classify", lambda surface, t, tri: t.cls)
    for cell in (0.0, 250.0):
        lv = level.build(Surface([_river()]), "T", cell=cell)
        assert np.abs(lv.water[0].positions[:, 1] - 8.0).max() < 0.05


def test_a_shore_at_sea_level_leaves_the_sea_at_zero():
    t = tile(0, 0, sea_below=2500.0)
    high = level.water_level(t.p, t.tri, t.kinds.astype(bool))
    assert not high.any()


def test_a_budget_nothing_exceeds_keeps_the_smallest_blocks():
    t = tile(0, 0, n=20)
    g, lv, full = _level([t], 2.0)
    assert g.tolerance(full * 2) == -1.0
    assert sum(len(q.triangles) for q in lv.ground) == len(t.tri)


def test_a_mesh_already_sparse_keeps_its_ridges():
    # One vertex a block fits any plane: what counts is the ground around it (2026-12-31: mountains lost 5 m).
    t = tile(6400, 0, n=33, step=200.0)
    flat = tile(-6400, 0, n=65, step=100.0)
    _, lv, _ = _level([t, flat], 0.3)
    p = np.concatenate([q.positions for q in lv.ground])
    hills = p[p[:, 0] > 6500]
    assert len(hills) > 0.75 * t.vertex_count
    assert np.abs(hills[:, 1] - height(hills[:, 0], hills[:, 2])).max() < 12


def test_the_frame_round_the_land_is_left_out(monkeypatch):
    """Huge triangles outside the land go, in both ways to build a level; one with land all round it stays."""
    n, step = 41, 2000.0
    ax = np.arange(n) * step
    x, z = np.meshgrid(ax, ax, indexing="ij")
    p = np.stack([x.ravel(), 5.0 + 60 * np.sin(x / 9000).ravel(), z.ravel()], 1)
    a = (np.arange(n - 1)[:, None] * n + np.arange(n - 1)).ravel()
    tri = np.concatenate([np.stack([a, a + 1, a + n], 1), np.stack([a + 1, a + n + 1, a + n], 1)])
    mid = p[tri].mean(1)
    lake = (np.abs(mid[:, [0, 2]] - 40_000) < 10_000).all(1)
    dry = np.array([[30_000.0, 5, 30_000], [30_000, 5, 50_000], [50_000, 5, 50_000], [50_000, 5, 30_000]])
    quad = np.array([[0, 1, 2], [0, 2, 3]])
    land = Tile(np.concatenate([p, dry]), np.concatenate([tri[~lake], quad + len(p)]), None, None)
    out = Tile(dry + [70_000, -5, 0], quad, None, None)  # x 100 to 120 km, the land ends at 80
    for t in (land, out):
        t.kinds, t.cls = np.zeros(len(t.tri), np.uint32), np.zeros(len(t.tri), np.uint8)
    s = Surface([land, out])
    monkeypatch.setattr(level, "classify", lambda surface, t, tri: t.cls)
    g = adaptive.Ground(s)
    g.measure()
    flat = sum(abs(np.cross(q.positions[q.triangles][:, 1] - q.positions[q.triangles][:, 0],
                            q.positions[q.triangles][:, 2] - q.positions[q.triangles][:, 0])[:, 1]).sum() / 2
               for q in g.build("T", -1.0).ground)
    assert flat == pytest.approx(80_000.0**2, rel=0.02)
    lv = level.build(s, "T")
    assert max(q.positions[:, 0].max() for q in lv.ground) == 80_000
    assert sum(len(q.triangles) for q in lv.ground) == (~lake).sum() + 2


def _worst(lv, x, z):
    """How far the level's ground is off `height` at the points, by the triangle over each."""
    best = np.full(len(x), np.inf)
    for q in lv.ground:
        a, b, c = (q.positions[q.triangles[:, i]].astype(float) for i in range(3))
        det = (b[:, 0] - a[:, 0]) * (c[:, 2] - a[:, 2]) - (c[:, 0] - a[:, 0]) * (b[:, 2] - a[:, 2])
        for i in range(len(x)):
            u = ((x[i] - a[:, 0]) * (c[:, 2] - a[:, 2]) - (c[:, 0] - a[:, 0]) * (z[i] - a[:, 2])) / det
            v = ((b[:, 0] - a[:, 0]) * (z[i] - a[:, 2]) - (x[i] - a[:, 0]) * (b[:, 2] - a[:, 2])) / det
            on = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6)
            if on.any():
                y = a[on, 1] + u[on] * (b[on, 1] - a[on, 1]) + v[on] * (c[on, 1] - a[on, 1])
                best[i] = min(best[i], np.abs(y - height(x[i], z[i])).min())
    return best


def test_the_ground_is_right_where_ground_units_are():
    # A whole theatre in 2 GB left a tank 1 to 3 m in or above the ground (2027-01-02).
    tiles = [tile(6400, 0), tile(12800, 0)]
    units = np.array([[9000.0, 3000.0], [9300.0, 3300.0]])
    x, z = (v.ravel() for v in np.meshgrid(np.arange(8000.0, 10_001, 100), np.arange(2000.0, 4001, 100)))
    plain, kept = (_level(tiles, 0.45, used=u)[1] for u in (None, units))
    assert np.percentile(_worst(plain, x, z), 90) > 1
    assert _worst(kept, x, z).max() < 0.5
    size = [sum(len(q.positions) for q in lv.ground) for lv in (plain, kept)]
    assert size[1] < 1.1 * size[0]  # paid for by the ground further away


def test_the_ground_along_a_road_is_right():
    tiles = [tile(6400, 0, road_z=3000.0), tile(12800, 0)]
    lv = _level(tiles, 0.45)[1]
    x = np.arange(7000.0, 12_000, 100)
    assert _worst(lv, x, np.full(len(x), 3100.0)).max() < 0.5


def test_a_budget_too_small_for_all_that_matters_still_holds():
    tiles = [tile(6400, 0), tile(12800, 0)]
    g, lv, full = _level(tiles, 0.1, used=np.array([[x, 3000.0] for x in range(6400, 19_000, 500)], float))
    assert g.tight > adaptive.TIGHT
    assert sum(len(q.positions) for q in lv.ground) < 0.2 * full
