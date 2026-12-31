"""`level --max-gb`: a whole theatre made to fit, on synthetic files only."""

from __future__ import annotations

import numpy as np
import pytest

from heat3d_ext_dcs import budget, placed
from heat3d_ext_dcs.scene5 import Scene5
from test_scene5 import write_scene
from test_terrainmodels import _level, dcs  # noqa: F401 - the made-up theatre

HOUSE, TREE, FENCE, WIRE, GLOW = range(5)
NAMES = ["house", "oak", "fence", "wire", "light_source"]
BOXES = np.array([[-6, 0, -6, 6, 10, 6], [-5, 0, -5, 5, 12, 5], [-5, 0, 0, 5, 2, 0.1], [-25, 0, 0, 25, 30, 0.1],
                  [-10, 0, -10, 10, 10, 10]], float)


def _scene(tmp_path, n=400):
    rng = np.random.default_rng(1)
    rows = [(m, (float(x), 0.0, float(z)), 0) for m in range(5) for x, z in rng.uniform(0, 90_000, (n, 2))]
    path = tmp_path / "s.scn5"
    write_scene(path, list(zip(NAMES, BOXES.tolist())), [((0.0, 0.0, 0.0), rows)])
    return path


def test_the_heaviest_placements_are_kept(tmp_path):
    with Scene5(_scene(tmp_path)) as sc:
        w = placed.weights(NAMES, BOXES, np.array([True, False, False, False, False]))
        choice = placed.Choice(sc, w, np.arange(5) == TREE, [(0.0, 0.0, 1000.0, 1000.0)])
        choice.measure(700)
        inst = sc.instances(pick=choice)
        again = sc.instances(pick=choice)
    assert 600 <= len(inst) <= 700
    kept = np.bincount(inst.model, minlength=5)
    assert choice.placed.tolist() == [400] * 5
    assert kept[HOUSE] == 400  # every building before anything else
    assert 0 < kept[TREE] < 400
    # A fence, a wire or a lamp's glow only near the airfield.
    far = np.hypot(np.maximum(inst.position[:, 0] - 1000, 0), np.maximum(inst.position[:, 2] - 1000, 0))
    assert np.all(far[np.isin(inst.model, [FENCE, WIRE, GLOW])] <= placed.NEAR[-1][0])
    np.testing.assert_array_equal(inst.position, again.position)


def test_a_forest_gets_thinner_everywhere(tmp_path):
    with Scene5(_scene(tmp_path, 2000)) as sc:
        w = np.where(np.arange(5) == TREE, 10.0, 0.0)
        choice = placed.Choice(sc, w, np.arange(5) == TREE)
        choice.measure(1000)
        p = sc.instances(pick=choice).position
    assert 900 <= len(p) <= 1000
    quarter = np.bincount((p[:, 0] > 45_000) * 2 + (p[:, 2] > 45_000), minlength=4)
    assert quarter.min() > 180


def test_everything_stays_when_it_fits(tmp_path):
    with Scene5(_scene(tmp_path, 20)) as sc:
        choice = placed.Choice(sc, np.array([1.0, 1, 1, 1, 0]), np.zeros(5, bool))
        choice.measure(1000)
        assert choice.floor == 0
        assert len(sc.instances(pick=choice)) == 80  # one model weighs nothing: never drawn


def test_pictures_are_halved_largest_first():
    pics = {"a": np.full((256, 256, 3), 200, np.uint8), "b": np.full((64, 128, 4), 10, np.uint8), "c": np.zeros((64, 64, 3), np.uint8)}
    side = budget.shrink(pics, 64 * 64 * 4 + 64 * 128 + 64 * 64)
    assert side == 128
    assert pics["a"].shape == (128, 128, 3) and pics["b"].shape == (64, 128, 4) and pics["c"].shape == (64, 64, 3)
    assert np.all(pics["a"] == 200)


def test_level_max_gb(dcs, tmp_path, capsys):  # noqa: F811
    meta, nodes = _level(dcs, tmp_path / "out", "--max-gb", "1", "--max-placed", "4")
    # The heaviest: the building without a file as a plain box, the two houses, a tree.
    assert "props:TestTheatre lap-house" in nodes and "props:TestTheatre home2_b" in nodes
    b = meta["objects"]["budget"]
    assert meta["objects"]["placements_drawn"] <= 4 and meta["objects"]["placements_in_region"] == 6
    assert b["buildings_drawn"] == b["buildings_placed"] == 3 and b["buildings_as_boxes"] == 1
    assert meta["thinned"]["max_gb"] == 1 and meta["buildings"] is None
    assert any(n.startswith("ground:") for n in nodes) and any(n.startswith("water:") for n in nodes)


def test_a_box_model_faces_outward():
    m = budget.box_model("x", BOXES[HOUSE])
    v, f = m.levels[0].positions, m.levels[0].triangles
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    out = (a + b + c) / 3 - v.mean(0)
    assert np.all(np.einsum("ij,ij->i", np.cross(b - a, c - a), out) > 0)
    np.testing.assert_allclose([*v.min(0), *v.max(0)], BOXES[HOUSE])
