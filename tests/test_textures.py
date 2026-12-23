"""Base-colour textures and material colours: DDS levels, liveries, looks, the textured unit file and the ground's
own colour - all on synthetic data."""

import io
import json
import struct
import zipfile

import numpy as np
from PIL import Image

from heat3d_ext_dcs import edm, glb, landcolour, models, textures
from heat3d_ext_dcs.level import Level, Primitive
from heat3d_ext_dcs.modelpack import Pack

from test_models import tank_edm


def _dds_bc1(w: int, h: int, colours: list[int]) -> bytes:
    """A DXT1 DDS of `len(colours)` mip levels, each level one flat RGB565 colour."""
    hdr = bytearray(128)
    hdr[:4] = b"DDS "
    struct.pack_into("<IIIIIII", hdr, 4, 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000, h, w, 0, 0, len(colours))
    struct.pack_into("<II4s", hdr, 76, 32, 0x4, b"DXT1")
    struct.pack_into("<I", hdr, 108, 0x1000 | 0x400000 | 0x8)
    body = b""
    for k, c in enumerate(colours):
        bw, bh = max(1, (w >> k) + 3) // 4, max(1, (h >> k) + 3) // 4
        body += struct.pack("<HHI", c, 0, 0) * (bw * bh)
    return bytes(hdr) + body


def test_dds_is_read_from_the_level_it_needs():
    red, green, blue = 0xF800, 0x07E0, 0x001F
    data = _dds_bc1(16, 16, [red, green, blue])
    cut = textures.dds_mip(data, 8)
    assert struct.unpack_from("<II", cut, 12) == (8, 8) and struct.unpack_from("<I", cut, 28)[0] == 1
    im = textures.decode(data, 8)
    assert im.size == (8, 8)
    r, g, b, _a = im.getpixel((3, 3))
    assert g > 200 and r < 30 and b < 30  # the second level, green
    assert textures.dds_mip(data, 16) == data  # already small enough: the file itself
    assert textures.decode(b"not an image") is None


def test_livery_description_gives_slot_0_textures():
    text = '''livery = {
        {"f18c1", 0 ,"F18C_1_DIFF_default",false};
        {"f18c1", ROUGHNESS_METALLIC ,"F18C_1_DIF_RoughMet",true};
        {"T72B3_1", DIFFUSE, "T72B3 AUTUMN_1", true};
        {"f18c1_number_nose_right", DECAL ,"empty",true};
    }'''
    got = textures.parse_description(text)
    assert got == {"f18c1": ("F18C_1_DIFF_default", True), "t72b3_1": ("T72B3 AUTUMN_1", False)}


def test_default_livery_from_a_zip(tmp_path):
    module = tmp_path / "Mod"
    (module / "Liveries" / "Unit_A").mkdir(parents=True)
    (module / "Liveries" / "Unit_A" / "Blue Squadron").mkdir()
    with zipfile.ZipFile(module / "Liveries" / "Unit_A" / "default livery.zip", "w") as z:
        z.writestr("description.lua", 'livery = { {"body", 0 ,"body_default",false}; }')
        z.writestr("body_default.png", _png((10, 20, 30, 255)))
    lv = textures.default_livery(tmp_path, module, "unit_a")
    assert lv is not None and lv.diffuse == {"body": ("body_default", True)} and "body_default" in lv.files


def _png(rgba, size=(8, 8)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, rgba).save(buf, "PNG")
    return buf.getvalue()


class _Index:
    """A texture index over a dict of name -> image bytes."""

    def __init__(self, images: dict):
        self.images = images

    def find(self, name, module=None):
        data = self.images.get(name.lower())
        if data is None:
            return None
        return _Mem(data)

    def all_modules(self):
        """A texture not found is looked for once more in every module's (here: ones only they have)."""
        self.images.update(getattr(self, "elsewhere", {}))


class _Mem:
    def __init__(self, data: bytes):
        self.data = data

    def read(self) -> bytes:
        return self.data


def _mat(name, kind="def_material", blending=0, diffuse=None, **uniforms):
    m = edm.Material(name=name, material=kind, blending=blending)
    if diffuse:
        m.slots[0] = diffuse
        m.textures.append(diffuse)
    m.uniforms.update(uniforms)
    return m


def test_looks_from_materials():
    half = Image.new("RGBA", (8, 8), (200, 100, 50, 255))
    half.paste((0, 0, 0, 0), (0, 0, 8, 4))
    buf = io.BytesIO()
    half.save(buf, "PNG")
    index = _Index({"body": _png((120, 130, 140, 255)), "net": buf.getvalue(), "canopy": _png((40, 60, 80, 90))})
    lk = textures.Looks(index, None)
    body = lk.look(_mat("Body", diffuse="body"))
    again = lk.look(_mat("Body", diffuse="body"))
    net = lk.look(_mat("Net", blending=2, diffuse="net"))
    solid = lk.look(_mat("Plate", blending=2, diffuse="body"))  # alpha-tested but no alpha: opaque
    glass = lk.look(_mat("Glass", kind="glass_material", blending=1, diffuse="canopy"))
    gone = lk.look(_mat("Gone", diffuse="nowhere"))
    assert body == again
    looks = lk.looks
    assert looks[body].alpha == "OPAQUE" and looks[body].colour[:3] == (120, 130, 140)
    assert looks[net].alpha == "MASK" and looks[net].double and looks[net].colour[:3] == (200, 100, 50)
    assert looks[solid].alpha == "OPAQUE"
    assert looks[glass].alpha == "BLEND" and looks[glass].kind == "glass"
    assert looks[gone].texture == "" and looks[gone].colour == textures.FALLBACK and lk.missing == {"nowhere"}
    mats, images, mat_of, far_of = lk.gltf({body: 100, net: 10, glass: 5, gone: 1})
    assert mat_of == far_of  # no normal or roughness/metal maps: one material a look
    assert len(images) == 3  # body, net, canopy
    assert {m for _, m in images} == {"image/jpeg", "image/png"}
    assert mats[mat_of[net]]["alphaMode"] == "MASK" and mats[mat_of[glass]]["alphaMode"] == "BLEND"
    assert "baseColorTexture" not in mats[mat_of[gone]]["pbrMetallicRoughness"]
    assert mats[mat_of[glass]]["extras"] == {"kind": "glass"}


def test_a_texture_of_another_module_is_found():
    """The WWII soldiers' uniforms lie in the weapon pack's textures, not in their own module's."""
    index = _Index({})
    index.elsewhere = {"soldier_wwii_us": _png((110, 100, 80, 255))}
    lk = textures.Looks(index, None)
    k = lk.look(_mat("Uniform", diffuse="soldier_wwii_us"))
    assert lk.looks[k].colour[:3] == (110, 100, 80) and not lk.missing


def test_assemble_gives_each_face_its_corners():
    got = models.assemble(edm.read(tank_edm()), "ground", "mbt")
    c = got["corners"]
    n = len(c["mat"])
    assert c["uv"].shape == (n, 3, 2) and n > 0
    for v, f in got["parts"].values():
        assert f.shape[1] == 4 and int(f[:, :3].max()) < len(v) and int(f[:, 3].max()) < n


def _read(path):
    b = path.read_bytes()
    n = struct.unpack_from("<I", b, 12)[0]
    g = json.loads(b[20:20 + n])
    return g, b[20 + n + 8:]


def test_pack_writes_textured_levels(tmp_path):
    e = edm.read(tank_edm())
    got = models.assemble(e, "ground", "mbt")
    index = _Index({"tank": _png((90, 100, 60, 255))})
    e.materials[0].slots[0] = "tank"
    looks = textures.Looks(index, None)
    corners = {"uv": got["corners"]["uv"], "look": looks.map(e.materials)[got["corners"]["mat"]]}
    pack = Pack(tmp_path, "dcs", "1", "test")
    entry = pack.add("Tank", {}, "ground", "mbt", pivots=got["pivots"],
                     levels=[("a", got["parts"], None, corners), ("a", got["parts"], 30, corners)], looks=looks)
    g, binary = _read(tmp_path / entry["file"])
    assert g["asset"]["extras"]["textures"] == textures.TEXTURES_VERSION
    assert len(g["images"]) == 1 and g["images"][0]["mimeType"] == "image/jpeg"
    assert g["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] == {"index": 0}
    for name in ("lod0", "lod1"):
        lod = next(n for n in g["nodes"] if n["name"] == name)
        for i in lod["children"]:
            for p in g["meshes"][g["nodes"][i]["mesh"]]["primitives"]:
                a = p["attributes"]
                assert {"POSITION", "TEXCOORD_0", "COLOR_0"} <= set(a) and p["material"] == 0
                count = g["accessors"][a["POSITION"]]["count"]
                assert g["accessors"][a["TEXCOORD_0"]]["count"] == count
                col = g["accessors"][a["COLOR_0"]]
                assert col["componentType"] == 5121 and col["normalized"] and col["type"] == "VEC4"
    assert entry["box"]  # the box is taken from positions alone


def _tile(rgb):
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), rgb).save(buf, "PNG")
    return buf.getvalue()


def test_land_colour_tiles_and_their_borders(tmp_path):
    vfs = tmp_path / "Theatre" / "vfstextures"
    vfs.mkdir(parents=True)
    with zipfile.ZipFile(vfs / "LandTexturesSummer.zip", "w") as z:
        z.writestr("land_39_0_0.png.dds", _tile((10, 200, 10)))
        z.writestr("land_39_1_0.png.dds", _tile((200, 10, 10)))
        z.writestr("land_156_0_0.png.dds", _tile((10, 10, 200)))
    lc = landcolour.LandColour.find(tmp_path / "Theatre")
    assert lc is not None and sorted(lc.levels) == [39, 156]
    step = 252 * 39.0
    x = np.array([100.0, step - 50, step + 50, 2 * step + 100, 3 * step + 100])
    z = np.array([100.0, 100.0, 100.0, 100.0, 100.0])
    rgb, got = lc.sample(x, z)
    assert got.all()
    assert rgb[0].tolist() == [10, 200, 10] and rgb[1].tolist() == [10, 200, 10]
    assert rgb[2].tolist() == [200, 10, 10]
    assert rgb[3].tolist() == [10, 10, 200] and rgb[4].tolist() == [10, 10, 200]  # no fine tile: the coarse one


def test_level_ground_written_with_its_colour(tmp_path):
    vfs = tmp_path / "Theatre" / "vfstextures"
    vfs.mkdir(parents=True)
    with zipfile.ZipFile(vfs / "LandTexturesSummer.zip", "w") as z:
        z.writestr("land_39_0_0.png.dds", _tile((30, 140, 40)))
    lc = landcolour.LandColour.find(tmp_path / "Theatre")
    pos = np.array([[100, 0, 100], [2000, 5, 100], [100, 3, 2000]], np.float32)
    tri = np.array([[0, 1, 2]], np.uint32)
    lv = Level("T", ground=[Primitive(pos, tri, (0.6, 0.6, 0.5), "land"), Primitive(pos, tri, (0.1, 0.1, 0.1), "runway")])
    img = landcolour.colour_ground(lv, lc, max_side=64)
    assert img is not None and img["image"][1] == "image/jpeg"
    land, runway = lv.ground
    assert land.colours.tolist() == [[30, 140, 40]] * 3 and land.uv.min() >= 0 and land.uv.max() <= 1
    assert runway.colours is None and runway.uv is None
    path = tmp_path / "t.glb"
    glb.write(path, lv.parts(), images=[img["image"]])
    doc, blob = glb.read(path)
    prims = doc["meshes"][0]["primitives"]
    assert prims[0]["material"] == 0 and "TEXCOORD_0" in prims[0]["attributes"]
    assert glb.accessor(doc, blob, prims[0]["attributes"]["COLOR_0"]).tolist()[0] == [30, 140, 40, 255]
    assert "material" not in prims[1] and doc["images"][0]["mimeType"] == "image/jpeg"


def test_textures_beside_the_models_in_shapes_are_found(tmp_path):
    """A module may keep a model's textures in Shapes/Textures (a zip) rather than in its own Textures folder."""
    mod = tmp_path / "CoreMods" / "aircraft" / "Plane"
    (mod / "Shapes" / "Textures").mkdir(parents=True)
    (mod / "Shapes" / "plane_pilot.edm").write_bytes(b"")
    with zipfile.ZipFile(mod / "Shapes" / "Textures" / "Plane_Pilot.zip", "w") as z:
        z.writestr("Plane_Pilot_01.dds", _dds_bc1(4, 4, [0x1234]))
    index = textures.TextureIndex(tmp_path)
    got = index.find("plane_pilot_01", textures.module_of(mod / "Shapes" / "plane_pilot.edm"))
    assert got is not None and got.member == "Plane_Pilot_01.dds"


def test_shrinking_keeps_colour_where_alpha_is_zero():
    # Alpha here is data (spec or a mask), not opacity: Pillow alone would weight the colour by it and turn it black.
    rgba = np.zeros((64, 64, 4), np.uint8)
    rgba[..., 0], rgba[..., 1], rgba[..., 2] = 200, 120, 40
    dds = io.BytesIO()
    Image.fromarray(rgba).save(dds, format="DDS")
    small = np.asarray(textures.decode(dds.getvalue(), 16))
    assert small.shape == (16, 16, 4) and small[..., 3].max() == 0
    assert np.abs(small[..., :3].astype(int) - [200, 120, 40]).max() <= 1
