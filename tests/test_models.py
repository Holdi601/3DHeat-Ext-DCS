"""The EDM reader and the model pack on a small model written here: no game file is read."""

import math
import json
import struct

import numpy as np
import pytest

from heat3d_ext_dcs import edm, models


class W:
    """Writes a version 10 EDM file the way the reader expects one."""

    def __init__(self):
        self.strings: list[str] = []
        self.body = bytearray()

    def sym(self, s: str) -> None:
        if s not in self.strings:
            self.strings.append(s)
        self.u32(self.strings.index(s))

    def text(self, s: str) -> None:
        b = s.encode()
        self.u32(len(b))
        self.body += b

    def u8(self, v):
        self.body += struct.pack("<B", v)

    def u32(self, v):
        self.body += struct.pack("<I", v)

    def i32(self, v):
        self.body += struct.pack("<i", v)

    def f64s(self, *v):
        self.body += struct.pack(f"<{len(v)}d", *v)

    def f32s(self, *v):
        self.body += struct.pack(f"<{len(v)}f", *v)

    def matrix(self, m):
        self.f64s(*np.asarray(m, float).T.reshape(-1))

    def props(self):
        self.u32(1)
        self.sym("model::Property<unsigned int>")
        self.sym("__VERSION__")
        self.u32(1)

    def node_base(self, type_, name):
        self.sym(type_)
        self.text(name)
        self.u32(0)
        self.props()

    def done(self) -> bytes:
        table = "\0".join(self.strings).encode() + b"\0"
        return b"EDM" + struct.pack("<H", 10) + struct.pack("<I", len(table)) + table + bytes(self.body)


def _box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
    f = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [2, 3, 7], [2, 7, 6], [1, 2, 6], [1, 6, 5], [0, 4, 7], [0, 7, 3]])
    return v, f


def _render(w: W, name: str, parents: list[int], v: np.ndarray, f: np.ndarray, which: np.ndarray | None = None):
    w.sym("model::RenderNode")
    w.text(name)
    w.u32(0)
    w.props()
    w.u32(0)
    w.u32(0)  # material
    if len(parents) == 1:
        w.u32(1)
        w.u32(parents[0])
        w.i32(-1)
    else:
        w.u32(len(parents))
        for p in parents:
            w.u32(p)
            w.i32(-1)
            w.u32(0xFFFFFFFF)
    w.u32(len(v))
    w.u32(4)
    for i, p in enumerate(v):
        w.f32s(*p, float(which[i]) if which is not None else 0.0)
    w.u8(1)
    w.u32(f.size)
    w.u32(5)
    w.body += np.asarray(f, "<u2").tobytes()


def tank_edm(root_version: int = 1) -> bytes:
    """A hull box, a turret box on a yaw node (argument 0) 1.5 m up, a gun box on a pitch node (argument 1), wheels
    split over two nodes in one render node, a muzzle flash hidden at rest, a collision shell on the turret.
    `root_version` 2: the root as some files write it, with one byte more before its boxes."""
    w = W()
    w.u32(0)  # two maps of object counts, empty
    w.u32(0)
    w.sym("model::RootNode")
    w.text("Scene Root")
    w.u32(0)
    w.u32(1)
    w.sym("model::Property<unsigned int>")
    w.sym("__VERSION__")
    w.u32(root_version)
    if root_version == 2:
        w.u8(2)
    w.f64s(-3, 0, -2, 3, 3, 2)
    w.f64s(*([0.0] * 12))
    w.u32(1)  # one material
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
    nodes = []

    def transform(name, m):
        w.node_base("model::TransformNode", name)
        w.matrix(m)
        nodes.append(name)

    def rotation(name, arg, pos):
        w.node_base("model::ArgRotationNode", name)
        w.matrix(np.eye(4))
        w.f64s(*pos)
        w.f64s(0, 0, 0, 1)
        w.f64s(0, 0, 0, 1)
        w.f64s(1, 1, 1)
        w.u32(0)  # position tracks
        w.u32(1)  # rotation tracks
        w.u32(arg)
        w.u32(2)
        w.f64s(-1, 0, 1, 0, 0)  # frame -1: half a turn about y
        w.f64s(0, 0, 0, 0, 1)  # frame 0: rest
        w.u32(0)  # scale tracks
        nodes.append(name)

    w.u32(7)  # nodes
    w.node_base("model::Node", "")
    nodes.append("")
    transform("body", np.eye(4))
    rotation("Dummy Tower", 0, (0.5, 1.5, 0))
    rotation("Dummy Gun", 1, (1.0, 0.3, 0))
    transform("wheel_L", np.eye(4))
    transform("wheel_R", np.eye(4))
    w.node_base("model::ArgVisibilityNode", "Flame")
    w.u32(1)
    w.u32(44)
    w.u32(1)
    w.f64s(0.5, 1.0)
    w.f32s(*np.eye(4).reshape(-1))  # a visibility node of version 1 carries a transform
    nodes.append("Flame")
    for p in (-1, 0, 1, 2, 1, 1, 3):
        w.i32(p)
    w.u32(2)  # categories
    w.sym("SHELL_NODES")
    w.u32(1)
    sv, sf = _box((-1, 0, -1), (1, 0.8, 1))
    w.sym("model::ShellNode")
    w.text("Target_turret")
    w.u32(0)
    w.props()
    w.u32(2)
    w.u32(1)
    w.u8(3)
    w.u32(len(sv))
    w.u32(3)
    w.f32s(*sv.reshape(-1))
    w.u8(1)
    w.u32(sf.size)
    w.u32(5)
    w.body += np.asarray(sf, "<u2").tobytes()
    w.sym("RENDER_NODES")
    w.u32(5)
    hv, hf = _box((-3, 0.5, -1.5), (3, 1.5, 1.5))
    _render(w, "hull", [1], hv, hf)
    tv, tf = _box((-1, 0, -1), (1, 0.8, 1))
    _render(w, "turret", [2], tv, tf)
    gv, gf = _box((0, -0.1, -0.1), (3, 0.1, 0.1))
    _render(w, "gun", [3], gv, gf)
    lv, lf = _box((-2, 0, -1.6), (2, 0.6, -1.2))
    rv, rf = _box((-2, 0, 1.2), (2, 0.6, 1.6))
    which = np.r_[np.zeros(8), np.ones(8)]
    _render(w, "wheels", [4, 5], np.r_[lv, rv], np.r_[lf, rf + 8], which)
    fv, ff = _box((4, 1.7, -0.2), (5, 2.0, 0.2))
    _render(w, "flame", [6], fv, ff)
    return w.done()


def test_reads_the_tree_and_meshes():
    e = edm.read(tank_edm())
    assert e.version == 10 and not e.stopped
    assert [n.name for n in e.nodes][:4] == ["", "body", "Dummy Tower", "Dummy Gun"]
    assert e.nodes[3].parent == 2 and e.nodes[2].children == [3]
    assert [a for a, _ in e.nodes[2].rot] == [0]
    rn = [m for m in e.meshes["RENDER_NODES"] if m is not None]
    assert [m.name for m in rn] == ["hull", "turret", "gun", "wheels", "flame"]
    assert rn[3].parents[1][0] == 5 and len(rn[3].indices) == 72
    assert e.meshes["SHELL_NODES"][0].name == "Target_turret"


def test_rest_pose_parts_and_pivots():
    got = models.assemble(edm.read(tank_edm()), "ground", "mbt")
    parts = got["parts"]
    assert set(parts) == {"hull", "turret", "gun", "gear"}
    tv, _ = parts["turret"]
    assert tv[:, 1].min() == pytest.approx(1.5) and tv[:, 0].min() == pytest.approx(-0.5)
    gv, _ = parts["gun"]
    assert gv[:, 0].max() == pytest.approx(4.5) and gv[:, 1].mean() == pytest.approx(1.8)
    wv, wf = parts["gear"]
    assert len(wf) == 24 and wv[:, 2].min() == pytest.approx(-1.6) and wv[:, 2].max() == pytest.approx(1.6)
    assert got["pivots"]["turret"] == [0.5, 1.5, 0.0]
    assert got["pivots"]["gun"] == [1.5, 1.8, 0.0]
    hv, _ = parts["hull"]
    assert hv[:, 0].max() == pytest.approx(3)  # the muzzle flash at rest is hidden
    assert got["dm"][0][0] == "Target_turret" and got["dm"][0][3]["part"] == "turret"


def test_an_argument_turns_the_turret():
    e = edm.read(tank_edm())
    world = models.world_matrices(e, {0: -1.0})
    gun = world[3][:3, 3]
    assert gun == pytest.approx([0.5 - 1.0, 1.8, 0.0])


def test_not_an_edm_is_refused():
    with pytest.raises(edm.EdmError):
        edm.read(b"PK\x03\x04protected")


def test_pack_from_a_model(tmp_path):
    shapes = tmp_path / "dcs" / "Bazar" / "World" / "Shapes"
    shapes.mkdir(parents=True)
    (shapes / "tank.edm").write_bytes(tank_edm())
    (shapes / "locked.edm").write_bytes(b"\x00\x11protected bytes")
    (shapes / "tank.lods").write_text('model = { lods = { {"tank.edm", 100.0}, }, }')
    items = [{"id": "Tank A", "kind": "vehicle", "class": "mbt", "domain": "ground", "name": "MBT Tank A",
              "key": "Tank A", "shape": "tank"},
             {"id": "Tank B", "kind": "vehicle", "class": "mbt", "domain": "ground", "name": "Tank B", "key": "Tank A",
              "shape": "tank"},
             {"id": "Locked", "kind": "vehicle", "class": "apc", "domain": "ground", "name": "Locked", "shape": "locked"},
             {"id": "Nothing", "kind": "vehicle", "class": "apc", "domain": "ground", "name": "Nothing", "shape": "none"}]
    out = tmp_path / "pack"
    stats = models.build(tmp_path / "dcs", [], out, items, "1.0", "test", log=lambda m: None)
    assert stats["written"] == 1 and stats["nomodel"] == 1 and len(stats["protected"]) == 1
    index = json.loads((out / "model-pack.json").read_text(encoding="utf-8"))
    unit = index["units"]["Tank A"]
    assert unit["aliases"] == ["Tank B"] and unit["name"] == "Tank A"
    assert {"hull", "turret", "gun", "gear"} <= set(unit["parts"]) and unit["dm"] == 1
    assert (out / unit["file"]).read_bytes()[:4] == b"glTF"
    again = models.build(tmp_path / "dcs", [], out, items, "1.0", "test", log=lambda m: None)
    assert again["fresh"] == 1 and again["written"] == 0


def _arg_rotation(w: W, name: str, pos, tracks):
    """An ArgRotationNode at `pos`; `tracks` is [(argument, [(frame, quaternion x, y, z, w)])]."""
    w.node_base("model::ArgRotationNode", name)
    w.matrix(np.eye(4))
    w.f64s(*pos)
    w.f64s(0, 0, 0, 1)
    w.f64s(0, 0, 0, 1)
    w.f64s(1, 1, 1)
    w.u32(0)  # position tracks
    w.u32(len(tracks))
    for arg, keys in tracks:
        w.u32(arg)
        w.u32(len(keys))
        for frame, q in keys:
            w.f64s(frame, *q)
    w.u32(0)  # scale tracks


S45 = 0.5 ** 0.5


def aircraft_edm(lowered: bool = True) -> bytes:
    """A hull box; a nose gear strut on argument 0, folded forward into the hull at 0 and hanging down at 1, with a
    wheel below a shock-strut joint (argument 1); a gear door on argument 0, shut at 0 and swung down at 1. With
    `lowered` False the strut only turns about the vertical and there is no door."""
    w = W()
    w.u32(0)
    w.u32(0)
    w.sym("model::RootNode")
    w.text("Scene Root")
    w.u32(0)
    w.props()
    w.f64s(-3, -2, -1, 3, 1, 1)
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
    w.u32(5 if lowered else 4)
    w.node_base("model::Node", "")
    w.node_base("model::TransformNode", "body")
    w.matrix(np.eye(4))
    folded = (0, 0, S45, S45) if lowered else (0, S45, 0, S45)
    _arg_rotation(w, "Dummy_strut", (2, -0.4, 0), [(0, [(0.0, folded), (1.0, (0, 0, 0, 1))])])
    _arg_rotation(w, "Dummy_shock", (0, -1.0, 0), [(1, [(0.0, (0, 0, 0, 1)), (1.0, (0, 0, 0.1, 0.995))])])
    if lowered:
        _arg_rotation(w, "Dummy_door", (2, -0.5, 0.3), [(0, [(0.0, (0, 0, 0, 1)), (1.0, (S45, 0, 0, S45))])])
    for p in ((-1, 0, 1, 2, 1) if lowered else (-1, 0, 1, 2)):
        w.i32(p)
    w.u32(1)
    w.sym("RENDER_NODES")
    w.u32(4 if lowered else 3)
    _render(w, "hull", [1], *_box((-3, -0.5, -1), (3, 0.5, 1)))
    _render(w, "strut", [2], *_box((-0.05, -1.0, -0.05), (0.05, 0, 0.05)))
    _render(w, "wheel", [3], *_box((-0.2, -0.3, -0.1), (0.2, 0, 0.1)))
    if lowered:
        _render(w, "door", [4], *_box((-0.3, -0.02, 0), (0.3, 0, 0.4)))
    return w.done()


def test_landing_gear_is_a_part_posed_down():
    got = models.assemble(edm.read(aircraft_edm()), "air", "fighter")
    parts = got["parts"]
    assert set(parts) == {"hull", "gear"}
    gv, gf = parts["gear"]
    assert len(gf) == 36  # strut, wheel and the door, down
    assert gv[:, 1].min() == pytest.approx(-1.7)  # the wheel below the strut
    assert got["pivots"]["gear"] == pytest.approx([2.0, -0.4, 0.1])  # the top centre of the gear's box
    hv, hf = parts["hull"]
    assert len(hf) == 36  # the hull, the folded strut and the shut door; the wheel (its own joint) is gone
    assert hv[:, 1].min() == pytest.approx(-0.52)  # nothing hangs below the shut door at rest


def test_arguments_that_lower_nothing_make_no_gear():
    got = models.assemble(edm.read(aircraft_edm(lowered=False)), "air", "fighter")
    assert set(got["parts"]) == {"hull"} and "gear" not in got["pivots"]
    assert len(got["parts"]["hull"][1]) == 36  # the strut and wheel stay in the hull at rest


def test_a_ground_unit_has_no_retracting_gear():
    got = models.assemble(edm.read(aircraft_edm()), "ground", "car")
    assert "gear" not in got["pivots"]


def _glb_json(path):
    data = path.read_bytes()
    size = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + size])


def test_pack_tags_retracting_gear_and_statics(tmp_path):
    shapes = tmp_path / "dcs" / "Bazar" / "World" / "Shapes"
    shapes.mkdir(parents=True)
    (shapes / "jet.edm").write_bytes(aircraft_edm())
    (shapes / "tank.edm").write_bytes(tank_edm())
    (shapes / "crate.edm").write_bytes(tank_edm())
    items = [{"id": "Jet", "kind": "vehicle", "class": "fighter", "domain": "air", "name": "Jet", "shape": "jet"},
             {"id": "Tank", "kind": "vehicle", "class": "mbt", "domain": "ground", "name": "Tank", "shape": "tank"},
             {"id": "Crate", "kind": "vehicle", "class": "static", "domain": "ground", "name": "Crate",
              "shape": "crate"}]
    out = tmp_path / "pack"
    stats = models.build(tmp_path / "dcs", [], out, items, "1.0", "test", log=lambda m: None)
    assert stats["written"] == 3
    units = json.loads((out / "model-pack.json").read_text(encoding="utf-8"))["units"]
    jet = units["Jet"]
    assert jet["gear"] == "retract" and "gear" in jet["parts"] and "gear" not in jet["pivots"]
    doc = _glb_json(out / jet["file"])
    gear = [n for n in doc["nodes"] if n["name"] == "gear"]
    assert len(gear) == 3 and gear[0]["extras"] == {"retract": True, "pivot": [2.0, -0.4, 0.1]}
    tank = units["Tank"]
    assert "gear" not in tank and "gear" in tank["parts"]
    assert all("extras" not in n for n in _glb_json(out / tank["file"])["nodes"] if n["name"] == "gear")
    crate = units["Crate"]
    assert crate["kind"] == "static" and crate["type"] == "static" and crate["domain"] == "ground"
    root = _glb_json(out / crate["file"])["nodes"][0]
    assert root["extras"]["kind"] == "static" and root["extras"]["type"] == "static"
    # only some kinds of unit, rewritten although up to date
    again = models.build(tmp_path / "dcs", [], out, items, "1.0", "test", log=lambda m: None, what={"static"},
                         force=True)
    assert again["written"] == 1 and again["fresh"] == 0


def test_a_version_2_root_reads_whole():
    e = edm.read(tank_edm(root_version=2))
    assert not e.stopped and e.bbox[0] == (-3, 0, -2)
    assert [m.name for m in e.meshes["RENDER_NODES"] if m is not None] == ["hull", "turret", "gun", "wheels", "flame"]


def _sphere(n: int = 40):
    """A UV sphere, every triangle wound to face out."""
    th, ph = np.meshgrid(np.linspace(0, np.pi, n), np.linspace(0, 2 * np.pi, n, endpoint=False), indexing="ij")
    v = np.stack([np.sin(th) * np.cos(ph), np.cos(th), np.sin(th) * np.sin(ph)], -1).reshape(-1, 3)
    f = []
    for i in range(n - 1):
        for j in range(n):
            a, b, c, d = i * n + j, i * n + (j + 1) % n, (i + 1) * n + j, (i + 1) * n + (j + 1) % n
            f += [(a, c, b), (b, c, d)]
    f = np.array(f)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    out = (np.cross(b - a, c - a) * (a + b + c)).sum(1) >= 0
    return v, np.where(out[:, None], f, f[:, [0, 2, 1]])


def test_clustering_keeps_each_triangle_facing_out():
    from heat3d_ext_dcs.modelpack import cull_small, unique_faces

    v, f = _sphere()
    twice = np.concatenate([f, f[:, [1, 2, 0]]])
    once = unique_faces(twice)
    assert len(once) == len(f)
    a, b, c = v[once[:, 0]], v[once[:, 1]], v[once[:, 2]]
    assert ((np.cross(b - a, c - a) * (a + b + c)).sum(1) >= -1e-12).all()
    v2, f2 = cull_small(v, f, 300)
    assert 0 < len(f2) <= 300
    a, b, c = v2[f2[:, 0]], v2[f2[:, 1]], v2[f2[:, 2]]
    n = np.cross(b - a, c - a)
    big = np.linalg.norm(n, axis=1) > 1e-9
    assert ((n * (a + b + c)).sum(1)[big] > 0).mean() > 0.9


def test_landing_gear_keeps_to_its_share():
    from heat3d_ext_dcs.modelpack import GEAR_SHARE, simplify

    hv, hf = _sphere(60)
    gv, gf = _sphere(50)
    parts = {"hull": (hv * 4, hf), "gear": (gv * 0.5 + [0, -4, 0], gf)}
    out = simplify(parts, 3000, "air")
    assert len(out["gear"][1]) <= 3000 * GEAR_SHARE * 1.3
    assert len(out["hull"][1]) > len(out["gear"][1]) * 4
    # A ground unit's running gear is simplified like the rest.
    assert len(simplify(parts, 3000, "ground")["gear"][1]) > 3000 * GEAR_SHARE * 1.3


def test_stretch_rotation_is_no_rotation_of_its_own():
    """quat2 turns the axes the scale works along (U K U^T): with a uniform scale it changes nothing. Applied as a
    rotation it pointed the T-80B's barrel (scale 2.457, a skew quat2) sideways."""
    s = math.sqrt(0.5)
    n = edm.Node("model::ArgPositionNode", "barrel")
    n.base = {"matrix": np.eye(4), "position": (1.0, 0.0, 0.0), "quat1": (0.0, 0.0, 0.0, 1.0),
              "quat2": (0.0, s, 0.0, s), "scale": (2.0, 2.0, 2.0)}
    m = models.local_matrix(n, {})
    assert np.allclose(m[:3, :3], 2 * np.eye(3))
    assert np.allclose(m[:3, 3], (1.0, 0.0, 0.0))
    # A scale along turned axes stretches along them and stays symmetric: x and z swap under a quarter turn about y.
    n.base["scale"] = (3.0, 1.0, 1.0)
    m = models.local_matrix(n, {})
    assert np.allclose(m[:3, :3], m[:3, :3].T)
    assert np.allclose(np.diag(m[:3, :3]), (1.0, 1.0, 3.0))


def test_a_scale_track_scales_by_its_scale_keys_not_its_axes():
    """A scale track is the axes' quaternions, then (frame, sx, sy, sz): the quaternions taken for the scale squashed
    every scale-animated node to nothing at rest (DCS's ejected pilot had no canopy)."""
    body = struct.pack("<3I", 0, 0, 1) + struct.pack("<2I", 0, 2)
    body += struct.pack("<5d", 0.0, 0.0, 0.0, 0.0, -1.0) + struct.pack("<5d", 1.0, 0.0, 0.0, 0.0, -1.0)
    body += struct.pack("<I", 2) + struct.pack("<4d", 0.0, 0.001, 0.001, 0.001) + struct.pack("<4d", 1.0, 2.0, 3.0, 4.0)
    r = edm.Reader(body)
    n = edm.Node("model::ArgScaleNode", "canopy")
    edm._anim_keys(r, n)
    assert r.o == len(body)
    n.base = {"matrix": np.eye(4), "position": (0.0, 0.0, 0.0), "quat1": (0.0, 0.0, 0.0, 1.0),
              "quat2": (0.0, 0.0, 0.0, 1.0), "scale": (1.0, 1.0, 1.0)}
    assert np.allclose(np.diag(models.local_matrix(n, {})[:3, :3]), (0.001, 0.001, 0.001))
    assert np.allclose(np.diag(models.local_matrix(n, {0: 1.0})[:3, :3]), (2.0, 3.0, 4.0))
    assert np.allclose(np.diag(models.local_matrix(n, {0: 0.5})[:3, :3]), (1.0005, 1.5005, 2.0005))


def _scaled_edm() -> edm.Edm:
    """A hull 5 m long and a part 100 units long under a node with a base scale of 0.015 and a scale track keyed 1 at
    rest (argument 21: 1 -> 0.888 in y), as the Otokar Cobra's suspension parts and a Snakeye's fins are keyed."""
    body = struct.pack("<3I", 0, 0, 1) + struct.pack("<2I", 21, 1) + struct.pack("<5d", 0.0, 0.0, 0.0, 0.0, 1.0)
    body += struct.pack("<I", 2) + struct.pack("<4d", 0.0, 1.0, 1.0, 1.0) + struct.pack("<4d", 1.0, 1.0, 0.888, 1.0)
    part = edm.Node("model::ArgScaleNode", "spring", parent=0)
    edm._anim_keys(edm.Reader(body), part)
    part.base = {"matrix": np.eye(4), "position": (0.0, 0.5, 0.0), "quat1": (0.0, 0.0, 0.0, 1.0),
                 "quat2": (0.0, 0.0, 0.0, 1.0), "scale": (0.015, 0.015, 0.015)}
    nodes = [edm.Node("model::Node", "root"), part]
    mat = edm.Material(name="m", material="def_material")

    def mesh(name, parent, pts):
        p = np.asarray(pts, np.float32)
        return edm.Mesh("model::RenderNode", name, mat, p, np.array([0, 1, 2, 0, 2, 3], np.int64), [(parent, -1, 0)])

    meshes = [mesh("hull", 0, [(-2.5, 0, -1), (2.5, 0, -1), (2.5, 1, 1), (-2.5, 1, 1)]),
              mesh("spring", 1, [(-50, 0, -10), (50, 0, -10), (50, 20, 10), (-50, 20, 10)])]
    return edm.Edm(10, [mat], nodes, {"RENDER_NODES": meshes})


def test_scale_keys_scale_on_top_of_the_base_scale():
    """Scale keys work on top of the node's base scale (as position keys from its base position): taken for the scale
    itself they blew a part with a base scale of 0.015 and keys of 1 up 66 times (0.11.0: a 253 m Otokar Cobra, a 77 m
    Snakeye bomb)."""
    e = _scaled_edm()
    n = e.nodes[1]
    assert np.allclose(np.diag(models.local_matrix(n, {})[:3, :3]), (0.015, 0.015, 0.015))
    assert np.allclose(np.diag(models.local_matrix(n, {21: 1.0})[:3, :3]), (0.015, 0.015 * 0.888, 0.015))
    got = models.assemble(e, "ground", "apc")
    v = np.concatenate([p[0] for p in got["parts"].values()])
    assert v[:, 0].max() - v[:, 0].min() == pytest.approx(5.0, abs=0.01)  # the hull; the part is 1.5 m long


def _skinned_edm() -> edm.Edm:
    """A hull, and two skinned meshes: a drag chute 10 m behind the tail whose bones hang under a visibility switch
    that shows only from 0.1 of argument 35 (hidden at rest), and a strut whose bone always shows."""
    nodes = [edm.Node("model::Node", "root"),
             edm.Node("model::ArgVisibilityNode", "chute out", parent=0, vis=[(35, [(0.1, 1.0)])]),
             edm.Node("model::Bone", "chute bone", parent=1, matrix=np.eye(4)),
             edm.Node("model::Bone", "strut bone", parent=0, matrix=np.eye(4))]
    mat = edm.Material(name="m", material="def_material")
    quad = np.array([0, 1, 2, 0, 2, 3], np.int64)

    def skin(name, bone, pts):
        return edm.Mesh("model::SkinNode", name, mat, np.asarray(pts, np.float32), quad, [(-1, -1, 0)], bones=[bone])

    meshes = [edm.Mesh("model::RenderNode", "hull", mat,
                       np.asarray([(-5, 0, -1), (5, 0, -1), (5, 1, 1), (-5, 1, 1)], np.float32), quad, [(0, -1, 0)]),
              skin("brake", 2, [(-16, -1, -1), (-10, -1, -1), (-10, 1, 1), (-16, 1, 1)]),
              skin("strut", 3, [(0, -1, -0.1), (0.2, -1, -0.1), (0.2, 0, 0.1), (0, 0, 0.1)])]
    return edm.Edm(10, [mat], nodes, {"RENDER_NODES": meshes})


def test_a_skinned_mesh_whose_bones_are_hidden_at_rest_is_left_out():
    """A skinned mesh shows only where its bones do: the F-100D's drag chute and wheel chocks hang from bones under
    visibility switches that are off at rest, and drew the aircraft 26 m long (it is 16.5 m)."""
    got = models.assemble(_skinned_edm(), "air", "fighter")
    v = np.concatenate([p[0] for p in got["parts"].values()])
    assert v[:, 0].min() == pytest.approx(-5.0)  # no chute behind the tail
    assert v[:, 1].min() == pytest.approx(-1.0)  # the strut, whose bone shows, stays
    shown = models.assemble(_skinned_edm(), "air", "fighter", pose={35: 0.5})
    v = np.concatenate([p[0] for p in shown["parts"].values()])
    assert v[:, 0].min() == pytest.approx(-16.0)  # the chute out at argument 35 = 0.5


def _heli_edm() -> edm.Edm:
    """A helicopter: a main rotor (argument 40, a full turn about y) whose blades show stopped only below 0 (a blur
    disc from 0 up), a tail rotor (argument 41, about z), and a hull."""
    def spinner(name, parent, at, arg, axis):
        n = edm.Node("model::ArgRotationNode", name, parent=parent)
        n.base = {"matrix": np.eye(4), "position": at, "quat1": (0.0, 0.0, 0.0, 1.0),
                  "quat2": (0.0, 0.0, 0.0, 1.0), "scale": (1.0, 1.0, 1.0)}
        half = tuple(float(x) for x in axis) + (0.0,)
        n.rot = [(arg, [(0.0, (0.0, 0.0, 0.0, 1.0)), (0.5, half), (1.0, (0.0, 0.0, 0.0, -1.0))])]
        return n

    nodes = [edm.Node("model::Node", "root"),
             spinner("main", 0, (0.0, 2.0, 0.0), 40, (0, 1, 0)),
             edm.Node("model::ArgVisibilityNode", "blades", parent=1, vis=[(40, [(-1.0, 0.0)])]),
             edm.Node("model::ArgVisibilityNode", "disc", parent=1, vis=[(40, [(0.0, 1.01)])]),
             spinner("tail", 0, (-6.0, 1.0, 0.3), 41, (0, 0, 1))]
    mat = edm.Material(name="m", material="def_material")

    def mesh(name, parent, pts):
        p = np.asarray(pts, np.float32)
        return edm.Mesh("model::RenderNode", name, mat, p, np.array([0, 1, 2, 0, 2, 3], np.int64), [(parent, -1, 0)])

    meshes = [mesh("hull", 0, [(-5, 0, -1), (2, 0, -1), (2, 1, 1), (-5, 1, 1)]),
              mesh("blade", 2, [(-5, 0, -0.2), (5, 0, -0.2), (5, 0, 0.2), (-5, 0, 0.2)]),
              mesh("blur disc", 3, [(-5, 0.1, -5), (5, 0.1, -5), (5, 0.1, 5), (-5, 0.1, 5)]),
              mesh("tail blade", 4, [(-0.6, -0.1, 0), (0.6, -0.1, 0), (0.6, 0.1, 0), (-0.6, 0.1, 0)])]
    return edm.Edm(10, [mat], nodes, {"RENDER_NODES": meshes})


def test_a_helicopters_rotors_each_spin_on_their_own_axis():
    """Every rotor a full-turn track of arguments 40, 41 or 37 turns is a part of its own with its pivot, axis and
    size (the widest `rotor`, the next `rotor.20`); stopped blades a model shows only below 0 are drawn."""
    got = models.assemble(_heli_edm(), "air", "heli")
    assert set(got["parts"]) == {"hull", "rotor", "rotor.20"}
    assert got["pivots"]["rotor"] == [0.0, 2.0, 0.0] and got["pivots"]["rotor.20"] == [-6.0, 1.0, 0.3]
    spin = got["pivots"]["spin"]
    assert spin["rotor"]["axis"] == [0.0, 1.0, 0.0] and spin["rotor"]["diameter"] == pytest.approx(10.0, abs=0.1)
    assert spin["rotor.20"]["axis"] == [0.0, 0.0, 1.0] and spin["rotor.20"]["diameter"] == pytest.approx(1.2, abs=0.1)
    v = got["parts"]["rotor"][0]
    assert v[:, 2].max() < 0.5  # the blade, not the blur disc


def test_rotor_chunks_and_extras_in_the_pack(tmp_path):
    """A second rotor's extras carry its own pivot and axis; chunks of a numbered part count on from its number."""
    from heat3d_ext_dcs import modelpack

    pivots = {"rotor": [0, 2, 0], "rotor.20": [-6, 1, 0], "spin": {"rotor": {"axis": [0, 1, 0]}, "rotor.20": {"axis": [0, 0, 1]}}}
    assert modelpack.rotor_of("rotor", pivots) == "rotor"
    assert modelpack.rotor_of("rotor.3", pivots) == "rotor"
    assert modelpack.rotor_of("rotor.21", pivots) == "rotor.20"
    v = np.random.default_rng(1).random((30, 3))
    f = np.c_[np.arange(30).reshape(-1, 3), np.zeros(10, np.int64)]
    out = modelpack.split_parts({"rotor.20": (v, f), "hull": (v, f)}, cap=10)
    k = sum(1 for n in out if n.startswith("hull"))
    assert k > 1
    assert set(out) == {"hull", *(f"hull.{i}" for i in range(2, k + 1)), *(f"rotor.{19 + i}" for i in range(1, k + 1))}
