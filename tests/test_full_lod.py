"""The game's own levels of detail kept whole: level picking, `.lods` chains, level-of-detail nodes by distance,
parts split for the viewer's 16-bit packing, double-sided faces and spot-light sprites. Synthetic data only."""

import json
import struct

import numpy as np
import pytest

from heat3d_ext_dcs import edm, models
from heat3d_ext_dcs.modelpack import VERT_CAP, Pack, levels_of, split_part, untwin

from test_models import W, _box, _render


def _grid(n: int, m: int, z: float = 0.0):
    """A flat n x m vertex grid in the x-y plane, every triangle wound to face +z."""
    x, y = np.meshgrid(np.arange(n, dtype=float), np.arange(m, dtype=float), indexing="ij")
    v = np.stack([x.ravel() * 0.01, y.ravel() * 0.01, np.full(n * m, z)], 1)
    i = np.arange(n * m).reshape(n, m)
    a, b, c, d = i[:-1, :-1].ravel(), i[1:, :-1].ravel(), i[:-1, 1:].ravel(), i[1:, 1:].ravel()
    f = np.stack([np.stack([a, b, d], 1), np.stack([a, d, c], 1)], 1).reshape(-1, 3)  # cell by cell, as models are
    return v, f


def _tri_set(v, f):
    """Each triangle as its corners in winding order, starting at the smallest (so rotations compare equal)."""
    out = set()
    for t in np.round(np.asarray(v)[np.asarray(f)], 6):
        rows = [tuple(r) for r in t]
        k = rows.index(min(rows))
        out.add(tuple(rows[k:] + rows[:k]))
    return out


# ------------------------------------------------------------------------------------------------ level picking

def _plan(tris, coarse=12000):
    """plan_levels on a list of triangle counts (finest first), as [(index, simplify to or None)]."""
    levels = list(range(len(tris)))
    got = models.plan_levels(iter(levels), reversed(levels), lambda i: tris[i], coarse)
    return [(i, want) for i, want in got]


def test_plan_keeps_full_and_next_and_a_light_far_level():
    # lod0 whole, lod1 the next game level, lod2 the coarsest of 600 to 8,000 triangles (the 120-triangle
    # stand-in box at the end of the chain is never a level).
    assert _plan([733000, 384000, 243000, 139000, 94000, 24000, 7000, 120]) == [(0, None), (1, None), (6, None)]


def test_plan_simplifies_the_coarsest_level_when_none_is_light():
    # F-16-like chain whose coarsest real level has 13,675 triangles: it is simplified to 8,000.
    assert _plan([733000, 384000, 243000, 13675, 12]) == [(0, None), (1, None), (3, models.FAR_MAX)]


def test_plan_keeps_lod1_sensible_after_a_huge_full_level():
    # MiG-29-like: the game draws the full model far out, its next level has 2,600 triangles: lod1 is made from
    # lod0 (12,000), lod2 is the game's own far level.
    assert _plan([1050000, 2600]) == [(0, None), (0, 12000), (1, None)]
    # Ships make a larger coarse level.
    assert _plan([1050000, 2600], coarse=30000) == [(0, None), (0, 30000), (1, None)]


def test_plan_small_and_single_level_models():
    assert _plan([5000, 2000, 800]) == [(0, None), (1, None), (2, None)]
    # One level only: lod1 a third of it, lod2 never more than lod1.
    assert _plan([30000]) == [(0, None), (0, 10000), (0, 8000)]
    assert _plan([14000]) == [(0, None), (0, 4666), (0, 4666)]
    assert _plan([400]) == [(0, None), (0, None), (0, None)]
    assert _plan([0, 0]) == []


def test_plan_reads_only_what_it_needs():
    read = []

    class Lv:
        def __init__(self, k, t):
            self.k, self.t = k, t

    chain = [Lv(k, t) for k, t in enumerate([90000, 40000, 20000, 9000, 5000, 100])]

    def fw():
        for lv in chain:
            read.append(lv.k)
            yield lv

    def bw():
        for lv in reversed(chain):
            read.append(lv.k)
            yield lv

    got = models.plan_levels(fw(), bw(), lambda lv: lv.t)
    assert [(lv.k, w) for lv, w in got] == [(0, None), (1, None), (4, None)]
    assert sorted(set(read)) == [0, 1, 4, 5]


def test_chain_reads_the_lods_file(tmp_path):
    shapes = tmp_path / "Shapes"
    shapes.mkdir()
    for name in ("tank_lod0.edm", "tank_lod1.EDM", "ld_box.edm", "other.edm"):
        (shapes / name).write_bytes(b"EDM")
    (shapes / "tank.lods").write_text('model = { lods = { {"tank_lod0.edm", 50.0}, {"tank_lod1.edm",150.0},'
                                      ' {"missing.edm", 300.0}, {"ld_box.edm", 20000.0}, }; collision_shell="c.edm"; }')
    index = models.shape_index([tmp_path])
    got = models.chain("tank", index)
    assert [(p.name, d) for p, d in got] == [("tank_lod0.edm", 50.0), ("tank_lod1.EDM", 150.0), ("ld_box.edm", 20000.0)]
    assert models.resolve("tank", index).name == "tank_lod0.edm"
    assert [(p.name, d) for p, d in models.chain("other.edm", index)] == [("other.edm", None)]
    assert models.chain("none", index) == []


# ------------------------------------------------------------------------------------------------ LOD nodes

def lod_edm() -> bytes:
    """A level-of-detail node with two children: a fine box (12 triangles x 3 boxes) up to 30 m, a coarse one
    (one box) from 30 to 100 m."""
    w = W()
    w.u32(0)
    w.u32(0)
    w.sym("model::RootNode")
    w.text("Scene Root")
    w.u32(0)
    w.props()
    w.f64s(-3, 0, -2, 3, 3, 2)
    w.f64s(*([0.0] * 12))
    w.u32(1)
    w.u32(3)
    w.sym("BLENDING")
    w.u8(0)
    w.sym("MATERIAL_NAME")
    w.sym("def_material")
    w.sym("VERTEX_FORMAT")
    w.u32(2)
    w.body += bytes([4, 0])
    w.u32(0)
    w.u32(0)
    w.u32(4)
    w.node_base("model::Node", "")
    w.node_base("model::LodNode", "lod")
    w.u32(2)
    w.f64s(0.0, 30.0 ** 2, 30.0 ** 2, 100.0 ** 2)  # stored squared
    w.node_base("model::Node", "fine")
    w.node_base("model::Node", "coarse")
    for p in (-1, 0, 1, 1):
        w.i32(p)
    w.u32(1)
    w.sym("RENDER_NODES")
    w.u32(4)
    for k in range(3):
        _render(w, f"fine{k}", [2], *_box((k, 0, 0), (k + 0.9, 1, 1)))
    _render(w, "coarse", [3], *_box((0, 0, 0), (2.9, 1, 1)))
    return w.done()


def test_a_lod_node_shows_the_child_for_the_distance():
    e = edm.read(lod_edm())
    assert e.nodes[1].lods == [(0.0, 30.0), (30.0, 100.0)]
    assert models.lod_steps(e) == [30.0]
    near = models.assemble(e, "ground", "mbt", 0.0)["parts"]["hull"]
    far = models.assemble(e, "ground", "mbt", 30.0)["parts"]["hull"]
    assert len(near[1]) == 36 and len(far[1]) == 12
    assert models.visible_nodes(e, {}, 200.0)[2:].tolist() == [False, False]  # past every range: nothing


def test_game_levels_walk_files_and_lod_nodes(tmp_path):
    (tmp_path / "a.edm").write_bytes(lod_edm())
    levels = list(models.game_levels([(tmp_path / "a.edm", 50.0)], "ground", "mbt"))
    assert [lv[0] for lv in levels] == ["a.edm@0m", "a.edm@30m"]
    assert [models.tris(lv[2]["parts"]) for lv in levels] == [36, 12]


# ------------------------------------------------------------------------------------------------ split + pack

def test_split_keeps_every_triangle_under_the_cap():
    v, f = _grid(300, 300)  # 90,000 vertices
    chunks = split_part(v, f, VERT_CAP)
    assert len(chunks) == 2
    assert all(len(cv) <= VERT_CAP and int(cf.max()) < len(cv) for cv, cf in chunks)
    assert sum(len(cf) for _, cf in chunks) == len(f)
    assert set().union(*(_tri_set(cv, cf) for cv, cf in chunks)) == _tri_set(v, f)
    small = split_part(v[:10], np.array([[0, 1, 2]]))
    assert len(small) == 1


def test_untwin_drops_the_inward_face_of_a_pair():
    v = np.array([[0, 1, 0], [1, 1, 0], [0, 1, 1]], float)
    f = np.array([[0, 2, 1], [0, 1, 2]])  # the same plate both ways, above the middle
    kept = untwin(v, f, np.zeros(3))
    assert len(kept) == 1
    n = np.cross(v[kept[0, 1]] - v[kept[0, 0]], v[kept[0, 2]] - v[kept[0, 0]])
    assert n[1] > 0  # facing up, away from the middle


def test_game_levels_are_kept_whole_and_split():
    big = _grid(300, 300)
    mid = _grid(200, 200)
    far = _grid(30, 30)
    lods, made = levels_of([({"hull": big}, None), ({"hull": mid}, None), ({"hull": far}, None)], "ground")
    assert made == [False, False, False]
    assert set(lods[0]) == {"hull", "hull.2"} and set(lods[1]) == {"hull"}
    assert sum(len(f) for _, f in lods[0].values()) == len(big[1])
    assert len(lods[2]["hull"][1]) == len(far[1])


def test_a_level_made_from_another_is_simplified():
    v, f = _grid(60, 60)
    full = {"hull": (v, f)}
    lods, made = levels_of([(full, None), (full, 2000), (full, 600)], "ground")
    assert made == [False, True, True]
    assert len(lods[0]["hull"][1]) == len(f)
    assert len(lods[1]["hull"][1]) <= 2000 * 1.3 and len(lods[2]["hull"][1]) <= 600 * 1.3


def test_a_small_model_reuses_its_one_level():
    v, f = _box((0, 0, 0), (1, 1, 1))
    lods, made = levels_of([({"hull": (v, f)}, None)], "ground")
    assert made == [False, False, False] and all(len(lv["hull"][1]) == 12 for lv in lods)


def test_pack_writes_split_parts_with_their_joint(tmp_path):
    hull = _grid(300, 300)
    tv, tf = _grid(260, 260, 2.0)  # a turret over the cap: both chunks turn with it
    pack = Pack(tmp_path, "dcs", "1", "test")
    entry = pack.add("Big", {}, "ground", "mbt", pivots={"turret": [0.5, 2.0, 0.0]},
                     levels=[("big_lod0.edm", {"hull": hull, "turret": (tv, tf)}, None),
                             ("big_lod1.edm", {"hull": _grid(40, 40), "turret": _grid(20, 20, 2.0)}, None)])
    assert entry["parts"] == ["hull", "turret"]
    b = (tmp_path / entry["file"]).read_bytes()
    n = struct.unpack_from("<I", b, 12)[0]
    g = json.loads(b[20:20 + n])
    lod0 = next(x for x in g["nodes"] if x["name"] == "lod0")
    kids = {g["nodes"][i]["name"]: g["nodes"][i] for i in lod0["children"]}
    assert set(kids) == {"hull", "hull.2", "turret", "turret.2"}
    assert kids["turret.2"]["extras"] == {"joint": "yaw", "pivot": [0.5, 2.0, 0.0]}
    assert lod0["extras"]["source"] == "big_lod0.edm" and lod0["extras"]["simplified"] is False
    for k in kids.values():
        assert g["accessors"][g["meshes"][k["mesh"]]["primitives"][0]["attributes"]["POSITION"]]["count"] <= VERT_CAP
    assert next(x for x in g["nodes"] if x["name"] == "lod1")["extras"]["source"] == "big_lod1.edm"


# ------------------------------------------------------------------------------------------------ spot lights

def _spot(w: W, version: int, lights: int):
    w.sym("model::FakeSpotLightsNode")
    w.text("spot")
    w.u32(0)
    w.u32(1)
    w.sym("model::Property<unsigned int>")
    w.sym("__VERSION__")
    w.u32(version)
    w.u32(0)
    w.u32(0)  # material
    w.u32(1)
    w.u32(1)
    w.i32(0)
    w.f32s(0, 0, 1)
    w.u32(lights)
    for k in range(lights):
        w.f64s(k, 0, 0)
        w.f32s(*([0.5] * 10))
        w.u8(0)
        if version == 2:
            w.f32s(0, 0, 1)


@pytest.mark.parametrize("version", [1, 2])
def test_spot_light_sprites_are_passed_whole(version):
    w = W()
    w.u32(0)
    w.u32(0)
    w.sym("model::RootNode")
    w.text("Scene Root")
    w.u32(0)
    w.props()
    w.f64s(-1, -1, -1, 1, 1, 1)
    w.f64s(*([0.0] * 12))
    w.u32(1)
    w.u32(1)
    w.sym("MATERIAL_NAME")
    w.sym("def_material")
    w.u32(0)
    w.u32(0)
    w.u32(2)
    w.node_base("model::Node", "")
    w.node_base("model::TransformNode", "body")
    w.matrix(np.eye(4))
    w.i32(-1)
    w.i32(0)
    w.u32(1)
    w.sym("RENDER_NODES")
    w.u32(4)
    _render(w, "a", [1], *_box((0, 0, 0), (1, 1, 1)))
    _spot(w, version, 3)
    _render(w, "b", [1], *_box((2, 0, 0), (3, 1, 1)))
    _spot(w, version, 2)  # the category's last item, the file's end after it
    e = edm.read(w.done())
    assert not e.stopped and not e.skipped
    assert [m.name for m in e.meshes["RENDER_NODES"] if m is not None] == ["a", "b"]
