"""Soldiers' joints and the figure that walks for one without any, on small skeletons made here."""

import numpy as np

from heat3d_ext_dcs import edm, models, people

BONES = {"soldier Pelvis": (0, 0.95, 0), "soldier Spine0": (0, 1.05, 0), "soldier Neck": (0, 1.5, 0),
         "soldier Head": (0.02, 1.6, 0), "soldier L Thigh": (0, 0.9, -0.1), "soldier L Calf": (0.02, 0.5, -0.1),
         "soldier L Foot": (0, 0.1, -0.1), "soldier R Thigh": (0, 0.9, 0.1), "soldier R Calf": (0.02, 0.5, 0.1),
         "soldier R Foot": (0, 0.1, 0.1), "soldier L UpperArm": (0, 1.4, -0.2), "soldier L Forearm": (0, 1.15, -0.25),
         "soldier L Hand": (0.2, 1.1, -0.15), "soldier R UpperArm": (0, 1.4, 0.2),
         "soldier R Forearm": (0, 1.15, 0.25), "soldier R Hand": (0.2, 1.1, 0.1)}
QUAD = np.array([0, 1, 2, 0, 2, 3], np.int64)


def at(p):
    m = np.eye(4)
    m[:3, 3] = p
    return m


def soldier(bones=BONES, heads=False) -> edm.Edm:
    nodes = [edm.Node("model::Node", "root")]
    for name, p in bones.items():
        nodes.append(edm.Node("model::Bone", name, parent=0, matrix=at(p)))
    mat = edm.Material(name="m", material="def_material")

    def skin(name, y, ids):
        v = np.array([(0, y, -0.1), (0.1, y, -0.1), (0.1, y + 0.1, 0.1), (0, y + 0.1, 0.1)], np.float32)
        return edm.Mesh("model::SkinNode", name, mat, v, QUAD, [(-1, -1, 0)], bones=ids)

    every = list(range(1, len(nodes)))
    meshes = [skin("body", 0.0, every)]
    if heads:  # two heads, each on a node of its own name under a switch: only the second shows at rest
        for name, on, y in (("head_a", (0.5, 1.0), 3.0), ("head_b", (0.0, 0.5), 1.6)):
            nodes.append(edm.Node("model::ArgVisibilityNode", name, parent=0, vis=[(17, [on])]))
            nodes.append(edm.Node("model::Bone", name, parent=len(nodes) - 1, matrix=np.eye(4)))
            meshes.append(skin(name, y, [len(nodes) - 1, *every]))
    return edm.Edm(10, [mat], nodes, {"RENDER_NODES": meshes})


def test_joints_are_the_skeletons():
    r = people.rig_of(soldier(), "soldier_ru_00.edm", "infantry")
    assert r["format"] == 1 and r["armed"] and r["pose"] == "idle" and len(r["points"]) == 16
    assert r["points"]["knee_l"] == [0.02, 0.5, -0.1] and r["points"]["wrist_r"] == [0.2, 1.1, 0.1]
    assert r["bones"]["hip_l"] == "soldier L Thigh"


def test_no_joints_without_a_person():
    assert people.rig_of(soldier({"soldier Pelvis": (0, 1, 0)}), "soldier_ru_00.edm", "infantry") is None
    assert people.rig_of(soldier(), "pilot_f86.edm", "aircrew") is None  # he hangs under his canopy
    assert people.rig_of(edm.Edm(10, [], [], {"RENDER_NODES": [None]}), "soldier_ak.edm", "infantry") is None


def test_measured_joints_stand_like_a_person():
    empty = edm.Edm(10, [], [], {"RENDER_NODES": []})
    for shape in people.STANDING:
        r = people.rig_of(empty, shape + ".edm", "infantry")
        assert r and len(r["points"]) == 16, shape


def test_only_the_head_that_shows_is_drawn():
    """The Stinger gunner carries five heads on shared bones: the hidden ones were drawn inside each other."""
    got = models.assemble(soldier(heads=True), "person", "manpads")
    v = got["parts"]["hull"][0]
    assert v[:, 1].max() < 2.0 and v[:, 1].max() > 1.6


def test_a_pilots_own_meshes_are_drawn():
    e = soldier()
    e.meshes["RENDER_NODES"][0].name = "pilot_body"
    assert "hull" in models.assemble(e, "person", "aircrew")["parts"]


def test_a_kneeling_soldier_walks_as_another():
    units = {"Soldier RPG": {"file": "a.glb"}, "SA-18 Igla manpad": {"file": "b.glb", "rig": {"format": 1}},
             "JTAC": {"file": "c.glb", "movingAs": "gone"}, "Infantry AK": {"file": "d.glb", "rig": {"format": 1}}}
    people.moving_as(units)
    assert units["Soldier RPG"]["movingAs"] == "SA-18 Igla manpad"
    assert "movingAs" not in units["JTAC"]  # its walker is not in the pack
    assert "movingAs" not in units["Infantry AK"]


def test_a_posed_person_is_moved_by_his_bones():
    """At an argument other than rest a skinned mesh follows its bones; the bone numbers count from the skin's second
    node (the first is the mesh's own), which once pulled legs and arms to the wrong bones."""
    def turn(name, parent, pos, keys):
        base = {"matrix": np.eye(4), "position": np.array(pos, float), "quat1": (0, 0, 0, 1.0), "quat2": (0, 0, 0, 1.0),
                "scale": (1.0, 1.0, 1.0)}
        n = edm.Node("model::ArgAnimatedBone", name, parent=parent, base=base, rot=[(3, keys)])
        n.bind = np.linalg.inv(at(pos))
        return n

    h = float(np.sqrt(0.5))
    still, bent = (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, h, h)  # a quarter turn about z: up becomes back
    nodes = [edm.Node("model::Node", "root"), edm.Node("model::Bone", "body", parent=0, matrix=np.eye(4)),
             turn("hip", 0, (0, 1, 0), [(0.0, still), (1.0, still)]), turn("arm", 0, (0, 1, 0), [(0.0, still), (1.0, bent)])]
    fmt = [4] + [0] * 20 + [4]
    mat = edm.Material(name="m", material="def_material", vertex_format=fmt)
    ids = np.array([[0, 0, 0, 0], [0, 0, 0, 0], [1, 0, 0, 0], [1, 0, 0, 0]], np.uint8).view("<f4").reshape(-1)
    v = np.zeros((4, 8), np.float32)
    v[:, :3] = [(0, 0, 0), (0.1, 0, 0.1), (0, 2, 0), (0.1, 2, 0.1)]
    v[:, 3], v[:, 4] = ids, 1.0
    e = edm.Edm(10, [mat], nodes, {"RENDER_NODES": [
        edm.Mesh("model::SkinNode", "body", mat, v, QUAD, [(-1, -1, 0)], bones=[1, 2, 3])]})
    rest = models.skinned(e, e.meshes["RENDER_NODES"][0], models.world_matrices(e, {}))
    assert np.allclose(rest, v[:, :3], atol=1e-6)
    got = models.assemble(e, "person", "aircrew", 0.0, {3: 1.0})["parts"]["hull"][0]
    assert np.allclose(sorted(got.tolist()), sorted([[0, 0, 0], [0.1, 0, 0.1], [-1, 1, 0], [-1, 1.1, 0.1]]), atol=1e-5)


def test_a_parachutes_lines_stay_when_the_man_is_simplified():
    from heat3d_ext_dcs import modelpack

    n = 60  # a dense body 1.8 m high, and four thin lines from his shoulders to 12 m
    a, y = np.meshgrid(np.linspace(0, 2 * np.pi, n), np.linspace(0, 1.8, n))
    body = np.c_[0.2 * np.cos(a).ravel(), y.ravel(), 0.2 * np.sin(a).ravel()]
    k = np.arange((n - 1) * n).reshape(n - 1, n)[:, :-1].ravel()
    faces = np.concatenate([np.c_[k, k + 1, k + n], np.c_[k + 1, k + n + 1, k + n]])
    lines = np.array([[(x, 1.5, z), (x + 0.01, 1.5, z), (3 * x, 12, 3 * z)] for x in (-.2, .2) for z in (-.2, .2)])
    v = np.concatenate([body, lines.reshape(-1, 3)])
    f = np.concatenate([faces, np.arange(12).reshape(-1, 3) + len(body)])
    got_v, got_f = modelpack.simplify({"hull": (v, f)}, 800, "person")["hull"]
    assert len(got_f) <= 1000
    assert int((got_v[got_f[:, :3], 1] > 10).any(1).sum()) == 4
