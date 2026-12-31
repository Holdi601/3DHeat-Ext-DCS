"""Normal and roughness/metal maps of the model pack, and the ground colour kept in clipmaps - on synthetic data."""

import io
import json
import struct
import zlib

import numpy as np
from PIL import Image

from heat3d_ext_dcs import clipmap, edm, glb, landcolour, models, textures
from heat3d_ext_dcs.level import Level, Primitive
from heat3d_ext_dcs.modelpack import Pack

from test_models import tank_edm


# ------------------------------------------------------------------------------------------------ maps

def _png(im) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class _Index:
    def __init__(self, files: dict):
        self.files = files

    def find(self, name, module=None):
        data = self.files.get(textures._stem(name))
        return None if data is None else _Src(data)


class _Src:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data


def _mat(name, slots):
    m = edm.Material(name=name, material="def_material")
    m.slots.update(slots)
    return m


def test_normal_map_green_flipped_and_z_rebuilt():
    # two-channel (BC5-like: B = 0) map tilted along +x and "down" in DirectX terms (G > 128)
    a = np.zeros((8, 8, 4), np.uint8)
    a[..., 0], a[..., 1], a[..., 2], a[..., 3] = 200, 180, 0, 255
    out = np.asarray(textures.normal_map(Image.fromarray(a, "RGBA")), np.float32) / 127.5 - 1
    n = out[0, 0]
    assert n[0] > 0.5 and n[1] < -0.3  # x kept, y flipped
    assert abs(float(np.linalg.norm(n)) - 1) < 0.03
    # DXT5 "nm": R blank, X in alpha
    a[..., 0], a[..., 3] = 255, np.arange(8, dtype=np.uint8)[None, :] * 4 + 20
    n = np.asarray(textures.normal_map(Image.fromarray(a, "RGBA")), np.float32)[0, 0] / 127.5 - 1
    assert n[0] < -0.7


def test_roughmet_kept_in_gltf_order():
    a = np.zeros((4, 4, 3), np.uint8)
    a[..., 0], a[..., 1], a[..., 2] = 120, 200, 30
    im, occl = textures.roughmet_map(Image.fromarray(a, "RGB"))
    assert occl and np.asarray(im)[0, 0].tolist() == [120, 200, 30]
    a[..., 0] = 255
    im, occl = textures.roughmet_map(Image.fromarray(a, "RGB"))
    assert not occl
    assert textures.is_roughmet("Body_RoughMet") and not textures.is_roughmet("m1043_spec")


def test_livery_slots_for_maps():
    text = '''livery = {
        {"Body", 0, "body_paint", false};
        {"Body", 1, "body_normal", true};
        {"Body", ROUGHNESS_METALLIC, "body_paint_roughmet", false};
        {"Wing", NORMAL_MAP, "wing_nm", false};
    }'''
    assert textures.parse_description(text) == {"body": ("body_paint", True)}
    assert textures.parse_description(text, 1) == {"body": ("body_normal", False), "wing": ("wing_nm", True)}
    assert textures.parse_description(text, 2) == {"body": ("body_paint_roughmet", True)}


def _maps_index():
    rm = np.zeros((16, 16, 3), np.uint8)
    rm[..., 0], rm[..., 1], rm[..., 2] = 200, 128, 255
    nm = np.zeros((16, 16, 4), np.uint8)
    nm[..., 0], nm[..., 1], nm[..., 3] = 128, 128, 255
    return _Index({"body": _png(Image.new("RGBA", (16, 16), (90, 100, 60, 255))),
                   "body_normal": _png(Image.fromarray(nm, "RGBA")),
                   "body_roughmet": _png(Image.fromarray(rm, "RGB")),
                   "old_spec": _png(Image.new("RGB", (16, 16), (50, 50, 50)))})


def test_looks_with_maps_near_and_far():
    lk = textures.Looks(_maps_index(), None)
    body = lk.look(_mat("Body", {0: "body", 1: "body_normal", 2: "body_roughmet"}))
    old = lk.look(_mat("Old", {0: "body", 2: "old_spec"}))  # a specular map: not read
    assert lk.looks[body].normal and lk.looks[body].mr and not lk.looks[old].mr
    mats, images, near, far = lk.gltf({body: 10, old: 5}, near={body, old})
    m, f = mats[near[body]], mats[far[body]]
    assert m["normalTexture"]["texCoord"] == 0 and m["normalTexture"]["scale"] == 1
    pbr = m["pbrMetallicRoughness"]
    assert pbr["metallicFactor"] == 1.0 and pbr["roughnessFactor"] == 1.0
    assert m["occlusionTexture"]["index"] == pbr["metallicRoughnessTexture"]["index"]
    assert "normalTexture" not in f and "metallicRoughnessTexture" not in f["pbrMetallicRoughness"]
    assert near[old] == far[old]
    assert len(images) == 3 and all(mime == "image/jpeg" for _, mime in images)
    assert textures.decode(images[pbr["metallicRoughnessTexture"]["index"]][0]).size == (16, 16)


def test_pack_lod0_alone_has_maps(tmp_path):
    e = edm.read(tank_edm())
    got = models.assemble(e, "ground", "mbt")
    e.materials[0].slots.update({0: "body", 1: "body_normal", 2: "body_roughmet"})
    looks = textures.Looks(_maps_index(), None)
    corners = {"uv": got["corners"]["uv"], "look": looks.map(e.materials)[got["corners"]["mat"]]}
    entry = Pack(tmp_path, "dcs", "1", "test").add(
        "Tank", {}, "ground", "mbt", pivots=got["pivots"], looks=looks,
        levels=[("a", got["parts"], None, corners), ("a", got["parts"], 30, corners)])
    b = (tmp_path / entry["file"]).read_bytes()
    g = json.loads(b[20:20 + struct.unpack_from("<I", b, 12)[0]])
    assert g["asset"]["extras"]["textures"] == textures.TEXTURES_VERSION == 2
    seen = {}
    for name in ("lod0", "lod1", "lod2"):
        lod = next(n for n in g["nodes"] if n["name"] == name)
        mats = {p["material"] for i in lod["children"] for p in g["meshes"][g["nodes"][i]["mesh"]]["primitives"]}
        seen[name] = any("normalTexture" in g["materials"][m] for m in mats)
    assert seen == {"lod0": True, "lod1": False, "lod2": False}


# ------------------------------------------------------------------------------------------------ clipmaps

def _bc1(rgb) -> bytes:
    r, g, b = rgb
    c = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
    return struct.pack("<HHI", c, c, 0)


def _tile(side: int, fmt: str, left, right) -> bytes:
    """A tile whose pixel columns (along x) below side/2 are `left`, the rest `right`; rows are along z."""
    out = bytearray()
    for _row in range(side // 4):
        for col in range(side // 4):
            blk = _bc1(left if col * 4 < side // 2 else right)
            out += (b"\xff\xff" + b"\0" * 6 + blk) if fmt == "bc3" else blk
    return bytes(out)


def write_clipmap(path, metres, b, c, n, colour, version=3, side=256, fmt="bc3", levels=2):
    """A clipmap of `n` x `n` tiles at the finest level starting at tile (b, c), every tile (i, j) coloured
    `colour(level, i, j)` -> (left, right)."""
    head = struct.pack("<IfII", version, metres, side, len(fmt)) + fmt.encode() + b"\x01" + struct.pack("<I", levels)
    sizes = [(b >> k, c >> k, max(1, n >> k)) for k in range(levels)]
    table_len = sum(20 + m * (4 + 12 * m) for _, _, m in sizes)
    name = path.stem.encode()
    tail = struct.pack("<I", len(name)) + name + b"\0" * 8 + b"\x11" * 16 + (b"\0\0\x80?" if version == 4 else b"")
    at = len(head) + table_len + len(tail)
    blobs, tables = [], b""
    for k, (bb, cc, m) in enumerate(sizes):
        tables += struct.pack("<IiiII", 1, bb, cc, side, m)
        for i in range(m):
            tables += struct.pack("<I", m)
            for j in range(m):
                z = zlib.compress(_tile(side, fmt, *colour(k, i, j)))
                tables += struct.pack("<IQ", 1, at)
                blobs.append(struct.pack("<I", len(z)) + z)
                at += 4 + len(z)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(head + tables + tail + b"".join(blobs))


def _theatre(tmp_path, version=3, side=256, fmt="bc3"):
    t = tmp_path / "Theatre"
    col = t / "clipmaps" / "colortexture"
    # coarse set: everything grey-green; fine set: tile (0, 0) red | blue split along x, others green
    write_clipmap(col / "64m" / "c.tif.clipmap", 64.0, -2, -2, 4, lambda k, i, j: ((90, 110, 70), (90, 110, 70)),
                  version, side, fmt)
    write_clipmap(col / "4m" / "f.tif.clipmap", 4.0, 0, 0, 2,
                  lambda k, i, j: ((200, 0, 0), (0, 0, 200)) if (k, i, j) == (0, 0, 0) else ((0, 160, 0),) * 2,
                  version, side, fmt)
    write_clipmap(col / "4m(winter)" / "f.tif.clipmap", 4.0, 0, 0, 2, lambda k, i, j: ((250, 245, 200),) * 2,
                  version, side, fmt)
    return t


def test_clipmap_header_and_placement(tmp_path):
    for version, side, fmt in ((3, 256, "bc3"), (4, 512, "bc1")):
        t = _theatre(tmp_path / f"v{version}", version, side, fmt)
        lc = landcolour.find(t)
        assert isinstance(lc, clipmap.ClipmapColour) and len(lc.files) == 2  # the summer sets only
        fine = next(f for f in lc.files if f.metres == 4.0)
        assert fine.version == version and fine.side == side and fine.format == fmt
        assert fine.bounds() == (0.0, 0.0, 2 * side * 4.0, 2 * side * 4.0)
        tile = side * 4.0
        x = np.array([tile * 0.25, tile * 0.75, tile * 1.5, -1000.0, 3 * tile])
        z = np.array([tile * 0.5, tile * 0.5, tile * 0.5, -1000.0, 3 * tile])
        rgb, got = lc.sample(x, z, 4.0)
        assert got.all()
        assert rgb[0].tolist() == [206, 0, 0] and rgb[1].tolist() == [0, 0, 206]  # columns run along x
        assert rgb[2].tolist() == [0, 162, 0]  # the next tile along x
        assert rgb[3].tolist() == rgb[4].tolist() == [90, 109, 66]  # outside the fine set: the coarse one
        winter = landcolour.find(t, "Winter")
        assert min(winter.sample(x[:1], z[:1], 4.0)[0][0].tolist()) > 190
        assert lc.finest() == 4.0


def test_clipmap_ground_written_like_land_tiles(tmp_path):
    lc = landcolour.find(_theatre(tmp_path))
    pos = np.array([[100, 0, 100], [400, 5, 100], [100, 3, 400]], np.float32)
    tri = np.array([[0, 1, 2]], np.uint32)
    lv = Level("T", ground=[Primitive(pos, tri, (0.6, 0.6, 0.5), "land"), Primitive(pos, tri, (0.1, 0.1, 0.1), "road")])
    img = landcolour.colour_ground(lv, lc, max_side=64)
    assert img is not None and img["image"][1] == "image/jpeg"
    land, road = lv.ground
    assert land.colours.tolist() == [[206, 0, 0]] * 3 and road.colours is None
    path = tmp_path / "t.glb"
    glb.write(path, lv.parts(), images=[img["image"]])
    doc, _blob = glb.read(path)
    assert doc["meshes"][0]["primitives"][0]["material"] == 0


def test_land_without_a_picture_takes_the_colour_of_the_land_beside_it(tmp_path):
    """Kola's western strip is plain black tiles, Iraq's southern one has no tiles at all (and was painted as sea)."""
    t = tmp_path / "Theatre"
    write_clipmap(t / "clipmaps" / "colortexture" / "4m" / "f.tif.clipmap", 4.0, 0, 0, 2,
                  lambda k, i, j: ((40, 43, 51),) * 2 if i == 1 else ((150, 120, 60), (156, 126, 66)))
    lc = landcolour.find(t)
    x = np.array([500.0, 1500.0, 5000.0])  # a picture, a black tile, no tile
    rgb, got = lc.sample(x, x * 0 + 500.0, 4.0)
    assert got.tolist() == [True, False, False]
    pos = np.stack([x, x * 0, np.array([500.0, 900.0, 500.0])], 1).astype(np.float32)
    lv = Level("T", ground=[Primitive(pos, np.array([[0, 1, 2]], np.uint32), (0.1, 0.1, 0.9), "land")])
    data = landcolour.colour_ground(lv, lc, max_side=64)["image"][0]
    assert np.abs(lv.ground[0].colours.astype(int) - rgb[0]).max() <= 12
    from PIL import Image

    picture = np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(int)
    assert np.abs(picture - rgb[0].astype(int)).max() <= 20


def test_filler_beside_picture_in_one_tile_is_a_hole(tmp_path):
    """A coarser level lays a filler tile and the land beside it into one tile."""
    t = tmp_path / "Theatre"
    write_clipmap(t / "clipmaps" / "colortexture" / "4m" / "f.tif.clipmap", 4.0, 0, 0, 2,
                  lambda k, i, j: ((40, 43, 51), (150, 120, 60)))
    rgb, got = landcolour.find(t).sample(np.array([100.0, 900.0]), np.full(2, 500.0), 4.0)
    assert got.tolist() == [False, True] and rgb[1, 0] > 120


def test_dark_grain_of_a_picture_is_not_filler():
    im = np.random.default_rng(1).integers(20, 60, (64, 64, 3)).astype(np.uint8)
    im[20:24, 20:24] = 40
    assert clipmap._filler_part(im) is None
    im[32:48, 32:48] = 40
    part = clipmap._filler_part(im)
    assert part[32:48, 32:48].all() and part.sum() == 16 * 16 + 4 * 4


def test_bad_clipmap_is_skipped(tmp_path):
    t = tmp_path / "Theatre"
    bad = t / "clipmaps" / "colortexture" / "4m" / "x.tif.clipmap"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"\x09\0\0\0" + b"\0" * 60)
    said = []
    assert landcolour.find(t, log=said.append) is None and said
