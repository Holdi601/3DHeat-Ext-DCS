"""The theatre's own models (`.ref`, `.ref.m5`) as instanced kinds, on synthetic files only."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

import synth
import synth_ref as sr
from heat3d_ext_dcs import cli, glb, projection, terrainkinds as tk, terrainmodels as tm
from heat3d_ext_dcs.projection import Projection
from heat3d_ext_dcs.scene5 import Instances
from test_scene5 import write_scene


def _house_recs(name="home2_b"):
    v0, f0 = sr.box(8, 8, 22)
    # A finer level: the same box with each face split in two once more (more triangles).
    f_fine = np.concatenate([f0, f0[:, [0, 2, 1]][:0], f0])  # 24 triangles
    v1, f1 = sr.box(8, 7.5, 22)
    sv, sf = sr.card(10, 24)
    return [
        # File order is not the levels' order: the coarse one first, the shadow between.
        sr.Rec(name, v1, f1, props={"diffuseTexture": "set.lod.tif"}, uv=np.full((8, 2), 0.5)),
        sr.Rec(name, sv, sf, shadow=True, shader="VaryHouse4.1"),
        sr.Rec(name, v0, f_fine, shader="VaryHouse4.1"),
    ]


def _tree_recs(name="european_beech"):
    leaves0, lf0 = sr.box(20, 28, 20)
    bark0, bf0 = sr.card(1, 22)
    leaves1, lf1 = sr.card(20, 28)
    cross, cf = sr.card(21, 28)
    flat = np.array([[-11, 14.6, -11], [11, 14.6, -11], [11, 14.6, 11], [-11, 14.6, 11]], np.float32)
    props = lambda t: {"diffuseTexture": t}  # noqa: E731
    return [
        sr.Rec(name, leaves0, lf0, "Speedtree4.1", "Trees", props("Atlas_Beech.tif")),
        sr.Rec(name, bark0, bf0, "Speedtree4.1", "Trees", props("BeechBark.tif")),
        sr.Rec(name, leaves1, lf1, "Speedtree4.1", "Trees", props("Atlas_Beech.tif")),
        sr.Rec(name, bark0, bf0[:1], "Speedtree4.1", "Trees", props("BeechBark.tif")),
        sr.Rec(name, cross, cf, "Speedtree4.1", "Trees", props("Atlas_Billboards_Beech.tif")),
        sr.Rec(name, flat, np.array([[0, 2, 1], [0, 3, 2]]), "Speedtree4.1", "Trees",
               props("Atlas_Billboards_Beech.tif")),
    ]


def test_reads_records_levels_and_shadows(tmp_path):
    path = sr.write_ref(tmp_path / "Set.ref", _house_recs() + [sr.Rec("blk_light_pole", *sr.box(0.3, 9.7, 0.3))])
    recs = tm.read_ref(path)
    assert [r.name for r in recs] == ["home2_b"] * 3 + ["blk_light_pole"]
    coarse, shadow, fine, pole = recs
    assert shadow.shadow and shadow.piece is None
    assert coarse.shader == "VaryHouseLod4.1" and coarse.material == "Building"
    assert coarse.properties == {"diffuseTexture": "set.lod.tif"}
    assert coarse.triangles == 12 and fine.triangles == 24
    # The unindexed copy of each set is not read: the positions are the indexed set's.
    np.testing.assert_allclose(coarse.piece.positions, sr.box(8, 7.5, 22)[0])
    np.testing.assert_allclose(coarse.piece.uv, 0.5)
    assert pole.bounds[4] == pytest.approx(9.7)
    only = tm.read_ref(path, names={"blk_light_pole"})
    assert [r.name for r in only] == ["blk_light_pole"]
    index = tm.read_ref(path, geometry=False)
    assert [r.triangles for r in index] == [12, 0, 24, 12]


def test_an_index_read_reads_the_index_alone(tmp_path):
    import struct

    path = sr.write_ref(tmp_path / "Set.ref", _house_recs())
    raw = path.read_bytes()
    (index,) = struct.unpack_from("<Q", raw, 8)
    cut = tmp_path / "Cut.ref"
    cut.write_bytes(raw[:index])  # the data past the index gone: an index read does not need it
    assert [r.triangles for r in tm.read_ref(cut, geometry=False)] == [12, 0, 24]


def test_a_candidate_record_does_not_swallow_a_real_one(tmp_path):
    # Eleven records: the header's count (u32 11) sits right before the first record's own tag (u32 11).
    recs = [sr.Rec(f"m{i}", *sr.box(3, 3, 3)) for i in range(11)]
    assert len(tm.read_ref(sr.write_ref(tmp_path / "Set.ref", recs))) == 11


def test_m5_distances_and_level_order(tmp_path):
    ref = sr.write_ref(tmp_path / "Set.ref", _house_recs())
    m5 = sr.write_m5(tmp_path / "Set.ref.m5", {
        "home2_b": {0: [(0, 0, 700, 700), (0, 0, 650, 650)], 1: [(600, 700, 9300, 7500)]},
    })
    d = tm.read_m5(m5)
    assert d == {"home2_b": {0: 700.0, 1: 9300.0}}
    m = tm.models_of(tm.read_ref(ref), d)["home2_b"]
    assert m.triangles == [24, 12]  # finest first, the shadow left out
    assert m.distances == [700.0, 9300.0]
    assert not m.tree
    dists, source = tk.lod_distances(m)
    assert dists == [700.0] and source == "game"


def test_m5_rejects_garbage_distances(tmp_path):
    m5 = sr.write_m5(tmp_path / "Set.ref.m5", {"a": {0: [(5, 1, 700, 700)]}, "b": {0: [(0, 0, float("nan"), 1)]}})
    assert tm.read_m5(m5) == {}


def test_tree_levels_are_leaves_and_bark_then_cards(tmp_path):
    path = sr.write_ref(tmp_path / "European_Beech.ref", _tree_recs())
    m = tm.models_of(tm.read_ref(path))["european_beech"]
    assert m.tree
    # Level one: leaves (12) + bark (2); level two: leaves (2) + bark (1); the cards (2 + 2) together, last.
    assert m.triangles == [14, 4, 3]
    fine = m.levels[0]
    assert len(fine.colours) == len(fine.positions)
    np.testing.assert_allclose(fine.colours[0], tm.LEAVES)
    np.testing.assert_allclose(fine.colours[-1], tm.BARK)
    assert int(fine.triangles.max()) == len(fine.positions) - 1
    dists, source = tk.lod_distances(m)
    assert dists == list(tk.TREE_DISTANCES[:2]) and source == "default"


def test_missing_and_falling_distances_are_filled():
    piece = tm.Piece(np.zeros((3, 3), np.float32), np.array([[0, 1, 2]], np.uint32))
    m = tm.Model("x", [piece] * 4, [500.0, 300.0, None], ["s"] * 4, (-5, 0, -5, 5, 10, 5))
    dists, source = tk.lod_distances(m)
    assert dists[0] == 500.0 and dists[1] == 1000.0 and dists[2] == 2000.0 and source == "mixed"
    m = tm.Model("y", [piece] * 2, [None, None], ["s"] * 2, (-1, 0, -1, 1, 1, 1))
    dists, source = tk.lod_distances(m)
    assert source == "default" and dists[0] == pytest.approx(tk.RADII * math.sqrt(2 * 2 + 1 + 2 * 2) / 2, rel=1e-3)


def _png(rgba) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(np.asarray(rgba, np.uint8), "RGBA").save(buf, "PNG")
    return buf.getvalue()


def test_colours_from_the_models_own_textures(tmp_path):
    import zipfile

    theatre = tmp_path / "T"
    (theatre / "Models" / "Set").mkdir(parents=True)
    (theatre / "SurfaceDetails").mkdir()
    (theatre / "vfstextures").mkdir()
    ref = sr.write_ref(theatre / "Models" / "Set" / "Set.ref", _house_recs())
    # The coarse level's texture: left half red, right half blue; its vertices sit at u 0.25 and 0.75.
    img = np.zeros((8, 8, 4), np.uint8)
    img[:, :4] = (200, 40, 40, 255)
    img[:, 4:] = (40, 40, 200, 255)
    with zipfile.ZipFile(theatre / "Models" / "Set" / "Set.texture.zip", "w") as z:
        z.writestr("set.lod.tif.dds", _png(img))
    recs = _house_recs()
    recs[0].uv = np.array([[0.25, 0.5]] * 4 + [[0.75, 0.5]] * 4)
    sr.write_ref(ref, recs)
    tree = sr.write_ref(theatre / "SurfaceDetails" / "European_Beech.ref", _tree_recs())
    leaf = np.zeros((4, 4, 4), np.uint8)
    leaf[:2] = (30, 120, 30, 255)  # the rest see-through: not counted
    with zipfile.ZipFile(theatre / "vfstextures" / "TreesSummer.zip", "w") as z:
        z.writestr("atlas_beech.tif.dds", _png(leaf))
    with zipfile.ZipFile(theatre / "vfstextures" / "TreesWinter.zip", "w") as z:  # another season: not read
        z.writestr("beechbark.tif.dds", _png(np.full((2, 2, 4), 255, np.uint8)))
    lib = tm.Library(theatre)
    models = lib.load(["home2_b", "european_beech"])
    house, beech = models["home2_b"], models["european_beech"]
    coarse = house.levels[1].colours
    np.testing.assert_allclose(coarse[:4], [[200 / 255, 40 / 255, 40 / 255]] * 4, atol=1e-6)
    np.testing.assert_allclose(coarse[4:], [[40 / 255, 40 / 255, 200 / 255]] * 4, atol=1e-6)
    # The finest level has no texture of its own: each vertex takes the nearest coarse one's colour.
    fine = house.levels[0]
    assert fine.colours is not None and len(fine.colours) == len(fine.positions)
    assert {tuple(np.round(c, 3)) for c in fine.colours} <= {tuple(np.round(c, 3)) for c in coarse}
    # A tree's leaves: the opaque texels' mean; its bark (only a winter texture): the default bark colour.
    leaves = beech.levels[0].colours
    np.testing.assert_allclose(leaves[0], [30 / 255, 120 / 255, 30 / 255], atol=1e-6)
    np.testing.assert_allclose(leaves[-1], tm.BARK, atol=1e-6)
    assert lib.painted >= 2
    # Without textures, the kind colours stay.
    plain = tm.Library(theatre, colours=False).load(["home2_b"])["home2_b"]
    assert plain.levels[0].colours is None


def test_models_laid_with_their_own_pictures(tmp_path):
    import zipfile

    theatre = tmp_path / "T"
    (theatre / "Models" / "Set").mkdir(parents=True)
    (theatre / "SurfaceDetails").mkdir()
    (theatre / "vfstextures").mkdir()
    recs = _house_recs()
    recs[0].uv = np.array([[0.25, 0.5]] * 4 + [[0.75, 0.5]] * 4)
    sr.write_ref(theatre / "Models" / "Set" / "Set.ref", recs)
    img = np.zeros((8, 8, 4), np.uint8)
    img[:, :4] = (200, 40, 40, 30)  # alpha means something else on a building: it stays opaque
    img[:, 4:] = (40, 40, 200, 30)
    with zipfile.ZipFile(theatre / "Models" / "Set" / "Set.texture.zip", "w") as z:
        z.writestr("set.lod.tif.dds", _png(img))
    trees = _tree_recs()
    for r in trees:
        r.uv = np.full((len(r.positions), 2), 0.25)
    sr.write_ref(theatre / "SurfaceDetails" / "European_Beech.ref", trees)
    leaf = np.zeros((4, 4, 4), np.uint8)
    leaf[:2] = (30, 120, 30, 255)  # the rest see-through: cut out
    with zipfile.ZipFile(theatre / "vfstextures" / "TreesSummer.zip", "w") as z:
        z.writestr("atlas_beech.tif.dds", _png(leaf))
    lib = tm.Library(theatre)
    models = lib.load(["home2_b", "european_beech"])
    house, beech = models["home2_b"], models["european_beech"]
    # The coarse level its own texture; the finest (tiled detail textures in the game) laid with that picture,
    # every triangle on its own corners, each corner where it falls on the coarse level's nearest wall.
    assert house.levels[1].prims == [(0, 12, "set.lod.tif")]
    fine = house.levels[0]
    assert fine.prims == [(0, 24, "set.lod.tif")]
    assert len(fine.positions) == 3 * len(fine.triangles) and len(fine.uv) == len(fine.positions)
    assert set(np.round(fine.uv[:, 0], 3)) <= {0.25, 0.75} and np.allclose(fine.uv[:, 1], 0.5)
    # A tree level: the leaves their atlas, the bark (no summer texture) its colour.
    lv0 = beech.levels[0]
    keys = [k for _a, _n, k in lv0.prims]
    assert "atlas_beech.tif" in keys and None in keys
    assert sum(n for _a, n, _k in lv0.prims) == len(lv0.triangles)
    assert lib.pictures["set.lod.tif"].shape[2] == 3 and lib.pictures["atlas_beech.tif"].shape[2] == 4
    # Written: one primitive per run, the leaves a PNG cut out from both sides, the house a JPEG.
    kh = tk.make_kind(house, np.zeros((1, 3)), np.array([[1.0, 0, 0]]), np.array([[0, 0, 1.0]]))
    kb = tk.make_kind(beech, np.zeros((1, 3)), np.array([[1.0, 0, 0]]), np.array([[0, 0, 1.0]]))
    path = tmp_path / "k.glb"
    glb.write(path, [], images=[(b"ground", "image/png")], kinds=[kh, kb], level="L", pictures=lib.pictures)
    doc, _ = glb.read(path)
    nodes = {n["name"]: n for n in doc["nodes"]}
    mats = doc["materials"]
    assert mats[0]["name"] == "ground colour 0" and mats[0]["pbrMetallicRoughness"]["baseColorTexture"]["index"] == 0
    leaves = [p for p in doc["meshes"][nodes["plants:L european_beech"]["mesh"]]["primitives"] if "material" in p]
    assert leaves and all("TEXCOORD_0" in p["attributes"] for p in leaves)
    m = mats[leaves[0]["material"]]
    assert m["alphaMode"] == "MASK" and m["doubleSided"]
    src = doc["textures"][m["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
    assert doc["images"][src]["mimeType"] == "image/png"
    house_prim = doc["meshes"][nodes["props:L home2_b"]["mesh"]]["primitives"][0]
    hm = mats[house_prim["material"]]
    assert "alphaMode" not in hm
    src = doc["textures"][hm["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]
    assert doc["images"][src]["mimeType"] == "image/jpeg" and len(doc["images"]) == 3


def _newer_theatre(tmp_path, signs="sign.png"):
    """A theatre of the newer layout: a hotel (walls in tiled textures, a sign with a picture of its own, a coarser
    level with a baked picture), materials in the table at the index's end."""
    import zipfile

    theatre = tmp_path / "N"
    (theatre / "Models" / "Set").mkdir(parents=True)
    walls, wf = sr.box(10, 20, 10)
    sign, sf = sr.card(4, 2, 20)
    far, ff = sr.box(10, 19, 10)
    uv = np.array([[0.25, 0.5]] * 4 + [[0.75, 0.5]] * 4)
    near, away = (0.0, 0.0, 700.0, 600.0), (600.0, 700.0, 9000.0, 8000.0)
    fine = "VaryHouse5.1"
    recs = [  # the file's order: the coarser level first
        sr.Rec("hotel", far, ff, "VaryHouseLod5.1", "Building", uv=uv, number=0, fade=away),
        sr.Rec("hotel", sign, sf, fine, "Building", uv=np.full((4, 2), 0.5), number=2, fade=near),
        sr.Rec("hotel", np.concatenate([walls, walls]), np.concatenate([wf, wf + 8]), fine, "Building",
               uv=np.zeros((16, 2)), number=1, fade=near),
        # A number that leads to another shader's entry: no properties rather than wrong ones.
        sr.Rec("shed", walls, wf, "VaryHouseLod5.1", "Building", uv=uv, number=1, fade=near),
    ]
    materials = [("VaryHouseLod5.1", "Building", {"diffuseTexture": "hotel.lod1.tif"}),
                 (fine, "Building", {"fabric.diffuse": "tiles.tif", "shaderDefine": "USE_FABRIC"}),
                 (fine, "Building", {"surfaceColorTexture": signs, "shaderDefine": "USE_COLOR|USE_AO"})]
    ref = sr.write_ref(theatre / "Models" / "Set" / "Set.ref", recs, materials)
    img = np.zeros((8, 8, 4), np.uint8)
    img[:, :4] = (200, 40, 40, 255)
    img[:, 4:] = (40, 40, 200, 255)
    pattern = np.zeros((8, 8, 4), np.uint8)
    pattern[::2] = (250, 250, 20, 255)
    with zipfile.ZipFile(theatre / "Models" / "Set" / "Set.texture.zip", "w") as z:
        z.writestr("hotel.lod1.tif.dds", _png(img))
        z.writestr("sign.png.dds", _png(pattern))
        z.writestr("white.png.dds", _png(np.full((8, 8, 4), 255, np.uint8)))
    return theatre, ref


def test_newer_theatres_name_their_textures_in_a_table(tmp_path):
    _, ref = _newer_theatre(tmp_path)
    far, sign, walls, shed = tm.read_ref(ref)
    assert far.properties == {"diffuseTexture": "hotel.lod1.tif"}
    assert tm.own_picture(far) == "hotel.lod1.tif" and tm.own_picture(sign) == "sign.png"
    assert tm.own_picture(walls) == ""  # tiled detail textures only
    assert shed.properties == {}
    assert walls.fade == (0.0, 0.0, 700.0, 600.0) and far.fade == (600.0, 700.0, 9000.0, 8000.0)
    # The parts that fade in together are one level, nearest first, each drawn as far as the game does.
    m = tm.models_of([far, sign, walls])["hotel"]
    assert m.triangles == [26, 12]
    assert m.distances == [700.0, 9000.0]
    assert tk.lod_distances(m) == ([700.0], "game")


def test_newer_theatres_models_wear_their_own_pictures(tmp_path):
    theatre, _ = _newer_theatre(tmp_path)
    lib = tm.Library(theatre)
    hotel = lib.load(["hotel"])["hotel"]
    fine, far = hotel.levels
    assert far.prims == [(0, 12, "hotel.lod1.tif")]
    # The walls take the coarser level's baked picture, the sign keeps its own.
    count = {}
    for _a, n, k in fine.prims:
        count[k] = count.get(k, 0) + n
    assert count == {"hotel.lod1.tif": 24, "sign.png": 2}
    assert len(fine.colours) == len(fine.positions) == len(fine.uv)
    kind = tk.make_kind(hotel, np.zeros((1, 3)), np.array([[1.0, 0, 0]]), np.array([[0, 0, 1.0]]))
    path = tmp_path / "n.glb"
    glb.write(path, [], kinds=[kind], level="L", pictures=lib.pictures)
    doc, _ = glb.read(path)
    assert len(doc["images"]) == 2
    assert all("material" in p for m in doc["meshes"] for p in m["primitives"])


def test_a_one_colour_picture_gives_way_to_the_coarser_levels(tmp_path):
    theatre, _ = _newer_theatre(tmp_path, signs="white.png")
    fine = tm.Library(theatre).load(["hotel"])["hotel"].levels[0]
    assert {k for _a, _n, k in fine.prims} == {"hotel.lod1.tif"}


def test_rotations_are_exact_and_upright():
    h = np.radians([0.0, 90.0, 30.0])
    x = np.stack([np.cos(h), np.zeros(3), np.sin(h)], 1)
    z = np.stack([-np.sin(h), np.zeros(3), np.cos(h)], 1) * 1.0001  # 16-bit axes are never quite unit
    r = tk.rotations(x, z)
    np.testing.assert_allclose(np.linalg.det(r), 1.0, atol=1e-9)
    np.testing.assert_allclose(r[:, :, 1], [[0, 1, 0]] * 3, atol=1e-9)
    np.testing.assert_allclose(r[1, :, 0], [0, 0, 1], atol=1e-9)  # heading 90: the model's x points east
    q = tk.quaternions(r)
    for qi, ri in zip(q, r):
        x_, y_, z_, w = qi
        m = np.array([[1 - 2 * (y_ * y_ + z_ * z_), 2 * (x_ * y_ - z_ * w), 2 * (x_ * z_ + y_ * w)],
                      [2 * (x_ * y_ + z_ * w), 1 - 2 * (x_ * x_ + z_ * z_), 2 * (y_ * z_ - x_ * w)],
                      [2 * (x_ * z_ - y_ * w), 2 * (y_ * z_ + x_ * w), 1 - 2 * (x_ * x_ + y_ * y_)]])
        np.testing.assert_allclose(m, ri, atol=1e-6)
    # A broken pair (z along x) still gives an upright rotation.
    r = tk.rotations(np.array([[1.0, 0, 0]]), np.array([[1.0, 0, 0]]))
    np.testing.assert_allclose(np.linalg.det(r), 1.0, atol=1e-9)


def _models(tmp_path):
    ref = sr.write_ref(tmp_path / "Set.ref", _house_recs() + [sr.Rec("blk_light_pole", *sr.box(0.3, 9.7, 0.3))])
    tree = sr.write_ref(tmp_path / "European_Beech.ref", _tree_recs())
    return {**tm.models_of(tm.read_ref(ref)), **tm.models_of(tm.read_ref(tree))}


def test_kinds_by_family_and_glb(tmp_path):
    models = _models(tmp_path)
    names = ["european_beech", "home2_b", "lap-house", "blk_light_pole"]
    inst = Instances(np.array([1, 0, 1, 2, 3, 0], np.uint16),
                     np.array([[10, 5, 20], [0, 0, 0], [-30, 7, 40], [5, 5, 5], [1, 2, 3], [9, 9, 9]], float),
                     np.tile(np.array([[0, 0, 1]], np.float32), (6, 1)), np.tile(np.array([[-1, 0, 0]], np.float32), (6, 1)))
    kinds, drawn = tk.kinds(inst, names, models)
    assert drawn.tolist() == [True, True, True, False, True, True]  # lap-house has no model here
    by = {k.name: k for k in kinds}
    assert (by["home2_b"].prefix, by["home2_b"].family) == ("props", "buildings")
    assert (by["blk_light_pole"].prefix, by["blk_light_pole"].family) == ("props", "objects")
    assert (by["european_beech"].prefix, by["european_beech"].family) == ("plants", "trees")
    np.testing.assert_allclose(by["home2_b"].translation, [[10, 5, 20], [-30, 7, 40]])
    assert by["home2_b"].height == pytest.approx(8.0)
    kinds_nt, drawn_nt = tk.kinds(inst, names, models, trees=False)
    assert "european_beech" not in {k.name for k in kinds_nt} and not drawn_nt[1]

    path = tmp_path / "L.glb"
    size = glb.write(path, [], kinds=kinds, level="Lvl")
    assert size == path.stat().st_size <= glb.size([], kinds)
    doc, blob = glb.read(path)
    assert doc["extensionsUsed"] == ["EXT_mesh_gpu_instancing"]
    nodes = {n["name"]: n for n in doc["nodes"]}
    house = nodes["props:Lvl home2_b"]
    assert set(nodes) == {"props:Lvl home2_b", "props:Lvl blk_light_pole", "plants:Lvl european_beech"}
    attrs = house["extensions"]["EXT_mesh_gpu_instancing"]["attributes"]
    assert set(attrs) == {"TRANSLATION", "ROTATION"}
    np.testing.assert_allclose(glb.accessor(doc, blob, attrs["TRANSLATION"]), [[10, 5, 20], [-30, 7, 40]])
    q = glb.accessor(doc, blob, attrs["ROTATION"])
    np.testing.assert_allclose(np.linalg.norm(q, axis=1), 1.0, atol=1e-6)
    ex = house["extras"]
    assert ex["family"] == "buildings" and ex["count"] == 2 and ex["triangles"] == [24, 12]
    assert len(ex["lods"]) == 1 and len(ex["lodDistances"]) == 1
    assert "lodDistances" not in nodes["props:Lvl blk_light_pole"]["extras"]  # one level: nothing to switch
    tree = nodes["plants:Lvl european_beech"]["extras"]
    assert tree["triangles"] == [14, 4, 3] and tree["lodSource"] == "default"
    # Buildings ask for the structures' look; trees are plants.
    assert house["extras"]["drawAs"] == "structure" and "drawAs" not in tree
    prim = doc["meshes"][house["mesh"]]["primitives"]
    assert len(prim) == 1
    col = doc["accessors"][prim[0]["attributes"]["COLOR_0"]]
    assert col["componentType"] == 5121 and col["normalized"] and col["type"] == "VEC4"
    assert doc["accessors"][prim[0]["indices"]]["componentType"] == 5123
    # The shape is the finest level, in the model's frame.
    pos = glb.accessor(doc, blob, prim[0]["attributes"]["POSITION"])
    assert pos[:, 1].max() == pytest.approx(8.0)
    # The view holding instance data has no target (the extension's rule).
    assert "target" not in doc["bufferViews"][doc["accessors"][attrs["ROTATION"]]["bufferView"]]


TOWNS = 'towns = {\n["Inland"] = { latitude = 0.0108, longitude = 0.0181, display_name = _("Inland")},\n}\n'


@pytest.fixture
def dcs(tmp_path, monkeypatch):
    root = synth.theatre(tmp_path / "DCS", towns=TOWNS)
    folder = root / "Mods" / "terrains" / "TestTheatre"
    (folder / "Scenes").mkdir()
    write_scene(folder / "Scenes" / "TestTheatre.scn5",
                [("european_beech", (-10, 0, -10, 10, 29, 10)), ("home2_b", (-4, -11.6, -11, 4, 7.9, 11)),
                 ("lap-house", (-32, -10, -10, 4, 13, 10)), ("blk_light_pole", (-1.5, -3, 0, 1.5, 9.7, 0.1)),
                 ("trees_1_new", (-5, 0, -5, 5, 14, 5))],
                [((1100.0, 0.0, 2100.0), [(0, (5, 30, 5), 0), (1, (100, 31, 50), 90), (2, (0, 30, 0), 0),
                                          (3, (20, 30, 0), 0), (1, (150, 31, 60), 45), (4, (40, 30, 9), 10)])])
    (folder / "Models" / "Set").mkdir(parents=True)
    sr.write_ref(folder / "Models" / "Set" / "Set.ref",
                 _house_recs() + [sr.Rec("blk_light_pole", *sr.box(0.3, 9.7, 0.3))])
    sr.write_m5(folder / "Models" / "Set" / "Set.ref.m5", {"home2_b": {0: [(0, 0, 700, 700)], 1: [(600, 700, 9300, 7500)]}})
    (folder / "SurfaceDetails").mkdir()
    sr.write_ref(folder / "SurfaceDetails" / "European_Beech.ref", _tree_recs())
    monkeypatch.setitem(projection.THEATRES, "TestTheatre", Projection(0, 0.0, 0.0))
    monkeypatch.setattr("heat3d_ext_dcs.update.startup", lambda *a, **k: None)
    return root


def _level(dcs, out, *extra):
    assert cli.main(["level", "TestTheatre", "--dcs", str(dcs), "-o", str(out), *extra]) == 0
    meta = json.loads((out / "TestTheatre.json").read_text(encoding="utf-8"))
    doc, _ = glb.read(out / "TestTheatre.glb")
    return meta, {n["name"]: n for n in doc["nodes"]}


def test_level_draws_the_theatre_models(dcs, tmp_path, capsys):
    meta, nodes = _level(dcs, tmp_path / "out")
    assert nodes["props:TestTheatre home2_b"]["extras"]["count"] == 2
    assert nodes["props:TestTheatre home2_b"]["extras"]["lodDistances"] == [700.0]
    assert nodes["plants:TestTheatre european_beech"]["extras"]["count"] == 1
    assert "props:TestTheatre blk_light_pole" in nodes
    # lap-house has no model in the theatre's files: it stays a box; home2_b is no box any more.
    assert "structure:TestTheatre" in nodes
    assert meta["buildings"]["count"] == 3  # the backdrop rows still list every building
    o = meta["objects"]
    assert o["in_glb"] and o["trees"] and o["kinds"] == 4 and o["placements_drawn"] == 5
    assert o["without_a_model"] == {"lap-house": 1}
    assert o["per_family"]["trees"] == {"kinds": 2, "placements": 2}
    # A tree no file holds: the region's most placed tree stands in, sized to the scene's box (14 m, not 28).
    assert o["stand_ins"] == {"trees_1_new": "european_beech"}
    lost = nodes["plants:TestTheatre trees_1_new"]["extras"]
    assert lost["standIn"] == "european_beech" and lost["height"] == pytest.approx(14.0, abs=0.01)
    out = capsys.readouterr().out
    assert "1 as boxes" in out and "5 placements of 4 models" in out


def test_level_past_the_limit_drops_trees_first(dcs, tmp_path, monkeypatch, capsys):
    real = glb.size
    monkeypatch.setattr(glb, "size", lambda parts, kinds=None: glb.LIMIT + 1
                        if any(k.prefix == "plants" for k in kinds or []) else real(parts, kinds))
    meta, nodes = _level(dcs, tmp_path / "out")
    assert not any(n.startswith("plants:") for n in nodes) and "props:TestTheatre home2_b" in nodes
    assert meta["objects"]["trees"] is False and meta["objects"]["in_glb"] is True
    assert "trees left out" in capsys.readouterr().err
    # Past it with the buildings' models too: every model goes, the buildings are boxes again.
    monkeypatch.setattr(glb, "size", lambda parts, kinds=None: glb.LIMIT + 1 if kinds else real(parts, kinds))
    meta, nodes = _level(dcs, tmp_path / "again")
    assert not any(n.startswith(("plants:", "props:")) for n in nodes) and "structure:TestTheatre" in nodes
    assert meta["objects"]["in_glb"] is False and meta["buildings_in_glb"] is True


def test_level_no_trees_and_boxes(dcs, tmp_path):
    meta, nodes = _level(dcs, tmp_path / "a", "--no-trees")
    assert not any(n.startswith("plants:") for n in nodes) and "props:TestTheatre home2_b" in nodes
    assert meta["objects"]["trees"] is False and meta["objects"]["per_family"].get("trees") is None
    meta, nodes = _level(dcs, tmp_path / "b", "--objects", "boxes")
    assert not any(n.startswith(("plants:", "props:")) for n in nodes) and "structure:TestTheatre" in nodes
    assert meta["objects"] is None and meta["buildings"]["count"] == 3
    meta, nodes = _level(dcs, tmp_path / "c", "--no-buildings")
    assert set(nodes) <= {"ground:TestTheatre", "water:TestTheatre"} | {n for n in nodes if n.startswith("ground")}
    assert meta["objects"] is None and meta["buildings"] is None


def test_trees_are_drawn_at_their_placements_size(tmp_path):
    """A tree's placement is its model times the scene's size (`SEED_SCALE`), on every axis; a house stays its
    model's own size whatever the scene gives it."""
    models = _models(tmp_path)
    names = ["european_beech", "home2_b"]
    inst = Instances(np.array([0, 0, 1], np.uint16), np.array([[0, 0, 0], [30, 0, 0], [60, 0, 0]], float),
                     np.tile(np.array([[1, 0, 0]], np.float32), (3, 1)), np.tile(np.array([[0, 0, 1]], np.float32), (3, 1)),
                     np.array([0.5, 0.25, 0.8], np.float32))
    kinds, _ = tk.kinds(inst, names, models)
    by = {k.name: k for k in kinds}
    beech, house = by["european_beech"], by["home2_b"]
    np.testing.assert_allclose(beech.scale, [0.5, 0.25])
    assert house.scale is None and house.height == pytest.approx(8.0)
    top = float(models["european_beech"].bounds[4])
    assert beech.height == pytest.approx(top * 0.5, rel=1e-4)  # the tallest placement, not the model
    path = tmp_path / "S.glb"
    size = glb.write(path, [], kinds=kinds, level="Lvl")
    assert size <= glb.size([], kinds)
    doc, blob = glb.read(path)
    nodes = {n["name"]: n for n in doc["nodes"]}
    attrs = nodes["plants:Lvl european_beech"]["extensions"]["EXT_mesh_gpu_instancing"]["attributes"]
    np.testing.assert_allclose(glb.accessor(doc, blob, attrs["SCALE"]), [[0.5] * 3, [0.25] * 3])
    assert "SCALE" not in nodes["props:Lvl home2_b"]["extensions"]["EXT_mesh_gpu_instancing"]["attributes"]
    # All at the model's size: no SCALE written at all.
    same = Instances(inst.model, inst.position, inst.x_axis, inst.z_axis, np.ones(3, np.float32))
    assert all(k.scale is None for k in tk.kinds(same, names, models)[0])


def test_the_nearest_wall_is_the_one_a_full_search_finds():
    rng = np.random.default_rng(5)
    unit = lambda v: v / np.linalg.norm(v, axis=1, keepdims=True)  # noqa: E731
    axes = np.array([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, -1]], float)
    cc, cf = rng.uniform(-20, 20, (300, 3)), rng.uniform(-22, 22, (2000, 3))
    nc = unit(axes[rng.integers(5, size=300)] + rng.normal(0, 0.2, (300, 3)))
    nf = unit(np.concatenate([axes[rng.integers(5, size=1000)], rng.normal(size=(1000, 3))]))
    use, size = np.arange(5, 300), 45.0
    got = tm._nearest_wall(cf, nf, cc, nc, use, size)

    def cost(k):
        rel = cf[:, None] - cc[k][:, :] if k.ndim == 2 else cf - cc[k]
        n = nc[k]
        return np.abs((rel * n).sum(-1)) + 0.25 * np.linalg.norm(rel, axis=-1) + size * (1 - (nf[:, None] * n if k.ndim == 2 else nf * n).sum(-1))

    best = np.min([cost(np.full(len(cf), j)) for j in use], axis=0)
    np.testing.assert_allclose(cost(got), best, atol=1e-3)
