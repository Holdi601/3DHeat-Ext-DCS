"""
The base colours of DCS World's models, as the model pack writes them: each EDM material's diffuse texture (slot 0)
found where the game finds it, decoded, scaled down and stored once per unit file, with the material's colour (the
texture's average) for far or untextured draws.

- Textures: every `Textures` folder (loose files and `.zip` archives) under a module of `CoreMods` and `Mods`
  (a `Shapes/Textures` folder too), and
  `Bazar/World/textures`, `Bazar/Textures`; a model's own module is searched first. Formats: DDS (BC1-BC7 and
  uncompressed), TGA, PNG, BMP, JPEG, as Pillow reads them. A DDS is read from its first mip level no larger than
  needed, not decoded whole.
- Liveries: a unit's default livery (`Liveries/<unit>/default...`, a folder or a `.zip`) replaces the textures its
  `description.lua` names for slot 0; otherwise the model's own textures show (what the game draws with no livery).
- Materials: glass is drawn blended, alpha-tested and blended surfaces (nets, grilles, foliage) as masks, lights and
  effects are not drawn (the model reader leaves them out). A texture not found or not readable leaves the material
  its colour alone (never a missing reference), and is counted.

Images are JPEG (quality 85), PNG where the alpha is used; the longest side at most `MAX_SIDE`, all of a unit's
images together within `BUDGET` bytes (the least used scaled down first).
"""

from __future__ import annotations

import io
import os
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

#: Bump when what the pack writes for materials changes (part of every unit's fingerprint).
TEXTURES_VERSION = 2
MAX_SIDE = 1024
MIN_SIDE = 128
BUDGET = 3_000_000
#: Normal and roughness/metal maps: longest side, and all of a unit's together (lod0 only).
MAP_SIDE = 512
MAP_BUDGET = 2_000_000
IMAGE_EXT = (".dds", ".tga", ".png", ".bmp", ".jpg", ".jpeg")
#: Colour of a material with no readable texture (sRGB, 0-255).
FALLBACK = (150, 150, 145, 255)

_LIVERY_RX = re.compile(r'\{\s*"([^"]+)"\s*,\s*([A-Za-z_0-9]+)\s*,\s*"([^"]*)"\s*,\s*(true|false)\s*\}', re.I)


def _stem(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for ext in IMAGE_EXT:
        if base.endswith(ext):
            return base[: -len(ext)]
    return base


@dataclass(frozen=True)
class Source:
    path: str
    member: str = ""  # inside a zip

    def read(self) -> bytes:
        if self.member:
            with zipfile.ZipFile(self.path) as z:
                return z.read(self.member)
        return Path(self.path).read_bytes()


def _index_dir(folder: Path, out: dict, tag: str) -> None:
    for dirpath, _dirs, files in os.walk(folder):
        for f in files:
            low = f.lower()
            p = os.path.join(dirpath, f)
            if low.endswith(IMAGE_EXT):
                out.setdefault(_stem(low), []).append((tag, Source(p)))
            elif low.endswith(".zip"):
                try:
                    with zipfile.ZipFile(p) as z:
                        names = z.namelist()
                except (OSError, zipfile.BadZipFile):
                    continue
                for n in names:
                    if n.lower().endswith(IMAGE_EXT):
                        out.setdefault(_stem(n), []).append((tag, Source(p, n)))


#: Folders under a module that hold no model textures (walked past while looking for `Textures`).
_SKIP = {"cockpit", "sounds", "doc", "docs", "missions", "campaigns", "input", "l10n", "shapes", "liveries",
         "bin", "scripts", "fm", "imagesgui", "skins", "options", "voip_radios", "unitpayloads"}


def module_of(path: Path) -> Path:
    """The module folder of a model file: the folder above its `Shapes` folder."""
    for p in Path(path).parents:
        if p.name.lower() == "shapes":
            return p.parent
    return Path(path).parent


class TextureIndex:
    """Where each texture name is found, by module."""

    def __init__(self, dcs: Path, extra: list[Path] | None = None):
        self.dcs = Path(dcs)
        self.by_name: dict[str, list] = {}
        self._modules: set[str] = set()
        self._all = False
        for b in (self.dcs / "Bazar" / "World" / "textures", self.dcs / "Bazar" / "Textures"):
            if b.is_dir():
                _index_dir(b, self.by_name, "")
        self._bases = [self.dcs / "CoreMods", self.dcs / "Mods"] + [Path(x) / "Mods" for x in (extra or [])]

    def _module(self, mod: Path) -> None:
        key = str(mod).lower()
        if key in self._modules:
            return
        self._modules.add(key)
        for dirpath, dirs, _files in os.walk(mod):
            keep = []
            for d in dirs:
                low = d.lower()
                if low == "textures":
                    _index_dir(Path(dirpath) / d, self.by_name, key)
                elif low == "shapes":
                    # Some modules keep a model's textures beside it, in Shapes/Textures.
                    for sub in os.scandir(Path(dirpath) / d):
                        if sub.is_dir() and sub.name.lower() == "textures":
                            _index_dir(Path(sub.path), self.by_name, key)
                elif low not in _SKIP:
                    keep.append(d)
            dirs[:] = keep

    def find(self, name: str, module: Path | None = None) -> Source | None:
        if module is not None:
            self._module(module)
        got = self.by_name.get(_stem(name))
        if not got:
            return None
        mk = str(module).lower() if module is not None else None
        for tag, src in got:
            if tag == mk:
                return src
        for tag, src in got:
            if tag == "":
                return src
        return got[0][1]

    def all_modules(self) -> None:
        """Indexes the textures of every module, once (for a texture found neither in the model's own nor the game's)."""
        if self._all:
            return
        self._all = True
        for base in self._bases:
            if not base.is_dir():
                continue
            for group in base.iterdir():
                if group.is_dir():
                    for mod in group.iterdir():
                        if mod.is_dir():
                            self._module(mod)


# ------------------------------------------------------------------------------------------------ liveries

@dataclass
class Livery:
    name: str
    #: material name (lower) -> (texture name, found in the livery itself)
    diffuse: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)  # stem -> Source
    #: slot (1 normals, 2 roughness/metal) -> {material name (lower) -> (texture name, found in the livery itself)}
    maps: dict = field(default_factory=dict)


#: A livery's slot names, as its description.lua writes them, by EDM texture slot.
_SLOT_NAMES = {"0": 0, "DIFFUSE": 0, "1": 1, "NORMAL_MAP": 1, "2": 2, "SPECULAR": 2, "ROUGHNESS_METALLIC": 2}


def parse_description(text: str, slot: int = 0) -> dict:
    """{material name (lower): (texture, found in the livery itself)} for one texture slot (0 the base colour)."""
    out = {}
    for mat, name, tex, glob in _LIVERY_RX.findall(text):
        if _SLOT_NAMES.get(name.strip().upper()) == slot:
            out.setdefault(mat.lower(), (tex, glob.lower() == "false"))
    return out


def _livery_from(entry: Path) -> Livery | None:
    lv = Livery(entry.name.rsplit(".", 1)[0] if entry.is_file() else entry.name)
    text = ""
    try:
        if entry.is_file():
            with zipfile.ZipFile(entry) as z:
                for n in z.namelist():
                    low = n.lower().rsplit("/", 1)[-1]
                    if low == "description.lua":
                        text = z.read(n).decode("utf-8", "replace")
                    elif low.endswith(IMAGE_EXT):
                        lv.files[_stem(low)] = Source(str(entry), n)
        else:
            for f in entry.iterdir():
                low = f.name.lower()
                if low == "description.lua":
                    text = f.read_text(encoding="utf-8", errors="replace")
                elif low.endswith(IMAGE_EXT):
                    lv.files[_stem(low)] = Source(str(f))
    except (OSError, zipfile.BadZipFile):
        return None
    lv.diffuse = parse_description(text)
    lv.maps = {k: parse_description(text, k) for k in (1, 2)}
    return lv if lv.diffuse else None


def default_livery(dcs: Path, module: Path, unit: str) -> Livery | None:
    """The unit's livery named "default" (a folder or a .zip), from its module or Bazar/Liveries; None for none."""
    want = unit.lower()
    for base in (module / "Liveries", Path(dcs) / "Bazar" / "Liveries"):
        if not base.is_dir():
            continue
        for d in base.iterdir():
            if d.is_dir() and d.name.lower() == want:
                for e in sorted(d.iterdir(), key=lambda p: p.name.lower()):
                    stem = e.name.lower().rsplit(".zip", 1)[0]
                    if stem.startswith("default") and (e.is_dir() or e.name.lower().endswith(".zip")):
                        lv = _livery_from(e)
                        if lv:
                            return lv
    return None


# ------------------------------------------------------------------------------------------------ decoding

_BLOCK = {b"DXT1": 8, b"DXT2": 16, b"DXT3": 16, b"DXT4": 16, b"DXT5": 16, b"ATI1": 8, b"BC4U": 8, b"BC4S": 8,
          b"ATI2": 16, b"BC5U": 16, b"BC5S": 16}
_DXGI_BLOCK = {70: 8, 71: 8, 72: 8, 79: 8, 80: 8, 81: 8, 73: 16, 74: 16, 75: 16, 76: 16, 77: 16, 78: 16, 82: 16,
               83: 16, 84: 16, 94: 16, 95: 16, 96: 16, 97: 16, 98: 16, 99: 16}


def dds_mip(data: bytes, max_side: int) -> bytes:
    """A DDS cut to its first mip level no larger than `max_side` (block-compressed or uncompressed), as a DDS of
    that one level; the file itself when it has no smaller level or is not one this understands."""
    if len(data) < 128 or data[:4] != b"DDS ":
        return data
    h, w, = struct.unpack_from("<II", data, 12)
    mips = max(1, struct.unpack_from("<I", data, 28)[0])
    pf_flags, fourcc, bits = struct.unpack_from("<I4sI", data, 80)
    head = 128
    block = 0
    bpp = 0
    if pf_flags & 0x4:
        if fourcc == b"DX10":
            dxgi = struct.unpack_from("<I", data, 128)[0]
            head = 148
            block = _DXGI_BLOCK.get(dxgi, 0)
            if not block and dxgi in (28, 29, 87, 88, 90, 91):
                bpp = 4
            if struct.unpack_from("<I", data, 136)[0] > 1:  # an array or cube: leave it
                return data
        else:
            block = _BLOCK.get(fourcc, 0)
    elif pf_flags & 0x40 and bits in (24, 32):
        bpp = bits // 8
    if not block and not bpp:
        return data
    if mips < 2 or max(w, h) <= max_side:
        return data

    def size(ww, hh):
        if block:
            return max(1, (ww + 3) // 4) * max(1, (hh + 3) // 4) * block
        return ww * hh * bpp

    off, ww, hh = head, w, h
    for _ in range(mips - 1):
        if max(ww, hh) <= max_side:
            break
        off += size(ww, hh)
        ww, hh = max(1, ww // 2), max(1, hh // 2)
    if (ww, hh) == (w, h) or off + size(ww, hh) > len(data):
        return data
    hdr = bytearray(data[:head])
    struct.pack_into("<II", hdr, 12, hh, ww)
    struct.pack_into("<I", hdr, 20, size(ww, hh) if block else ww * bpp)
    struct.pack_into("<I", hdr, 28, 1)
    return bytes(hdr) + data[off:off + size(ww, hh)]


def resize_bands(im, size: tuple[int, int], resample):
    """An image resized channel by channel. Pillow weights an RGBA image's colour by its alpha when it resizes,
    so where alpha is 0 the colour came out black: wrong where alpha is data (masks, gloss, spec)."""
    from PIL import Image

    if im.mode != "RGBA":
        return im.resize(size, resample)
    return Image.merge("RGBA", [band.resize(size, resample) for band in im.split()])


def decode(data: bytes, max_side: int = MAX_SIDE):
    """The image as RGBA (a PIL image), its longest side at most `max_side`; None when it cannot be read."""
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(dds_mip(data, max_side)))
        im.load()
    except Exception:  # noqa: BLE001 - any undecodable texture is counted, not fatal
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception:  # noqa: BLE001
            return None
    im = im.convert("RGBA")
    if max(im.size) > max_side:
        k = max_side / max(im.size)
        im = resize_bands(im, (max(1, round(im.size[0] * k)), max(1, round(im.size[1] * k))), Image.LANCZOS)
    return im


def encode(im, alpha: bool, quality: int = 85) -> tuple[bytes, str]:
    buf = io.BytesIO()
    if alpha:
        im.save(buf, "PNG", optimize=True)
        return buf.getvalue(), "image/png"
    im.convert("RGB").save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue(), "image/jpeg"


def normal_map(im):
    """A DCS normal map (a PIL image as `decode` gives it) as a glTF one: RGB, +Y up (DCS's maps are DirectX-style,
    green down: checked on its own maps, whose slopes add up without curl only so), Z rebuilt from X and Y. Two
    channel maps (BC5: R, G and B = 0; DXT5 "nm": X in alpha, R blank) are read as such."""
    from PIL import Image

    a = np.asarray(im.convert("RGBA"), np.float32)
    r, g, al = a[..., 0], a[..., 1], a[..., 3]
    x = al if (r.std() < 2 and r.mean() > 250 and al.std() > 2) else r
    nx = x / 127.5 - 1
    ny = 1 - g / 127.5  # green flipped
    nz = np.sqrt(np.clip(1 - nx * nx - ny * ny, 0, 1))
    out = np.stack([nx, ny, nz], -1) * 127.5 + 127.5
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), "RGB")


def roughmet_map(im) -> tuple[object, bool]:
    """A DCS `_RoughMet` map (R ambient occlusion, G roughness, B metal - glTF's own order, so kept as is) as RGB,
    and whether its R holds occlusion (not blank)."""
    from PIL import Image

    a = np.asarray(im.convert("RGB"), np.uint8).copy()
    r = a[..., 0]
    occl = bool(r.min() < 245)
    if not occl:
        a[..., 0] = 255
    return Image.fromarray(a, "RGB"), occl


def is_roughmet(name: str) -> bool:
    """Whether a slot-2 texture is a roughness/metal map (older models keep a specular map there, not read)."""
    st = _stem(name)
    return "roughmet" in st or st.endswith(("_rm", "_rmo", "_orm"))


# ------------------------------------------------------------------------------------------------ looks

@dataclass
class Look:
    """One material as the pack writes it."""
    name: str
    kind: str = ""  # paint | glass | emissive | track | decal | ""
    texture: str = ""  # key into Looks.images ("" none)
    alpha: str = "OPAQUE"  # OPAQUE | MASK | BLEND
    cutoff: float = 0.5
    double: bool = False
    factor: tuple = (1.0, 1.0, 1.0, 1.0)
    colour: tuple = FALLBACK  # sRGB 0-255 RGBA, the COLOR_0 of its vertices
    normal: str = ""  # key into Looks._maps ("" none): the normal map (lod0 only)
    mr: str = ""  # key into Looks._maps: the roughness/metal map (lod0 only)


def json_copy(d):
    import json

    return json.loads(json.dumps(d))


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


class Looks:
    """A unit's materials: EDM materials in, glTF materials and images out (one image per texture)."""

    def __init__(self, index: TextureIndex | None, module: Path | None, livery: Livery | None = None, log=None):
        self.index, self.module, self.livery, self.log = index, module, livery, log
        self.looks: list[Look] = []
        self._by_key: dict = {}
        self._img: dict[str, object] = {}  # texture key -> decoded RGBA (MAX_SIDE) or None
        self._maps: dict[str, object] = {}  # "n:"/"r:" texture key -> glTF-ready RGB (MAP_SIDE) or None
        self._occl: dict[str, bool] = {}  # "r:" key -> its R holds occlusion
        self.missing: set[str] = set()
        self.bad: set[str] = set()

    def _source(self, name: str, from_livery: bool):
        src = None
        if from_livery and self.livery is not None:
            src = self.livery.files.get(_stem(name))
        if src is None and self.index is not None:
            src = self.index.find(name, self.module)
            if src is None:
                # The game mounts every module's textures in one place: a soldier of the WWII units finds his uniform
                # in the weapon pack's.
                self.index.all_modules()
                src = self.index.find(name, self.module)
        return src

    def _map(self, name: str, from_livery: bool, kind: str) -> str:
        """The key of a normal ("n") or roughness/metal ("r") map, "" when it cannot be read (not counted: the
        material is drawn all the same)."""
        key = f"{kind}:" + ("livery:" if from_livery else "") + _stem(name)
        if key not in self._maps:
            im = None
            src = self._source(name, from_livery)
            if src is not None:
                try:
                    im = decode(src.read(), MAP_SIDE)
                except (OSError, zipfile.BadZipFile):
                    im = None
            if im is not None:
                try:
                    if kind == "n":
                        im = normal_map(im)
                    else:
                        im, self._occl[key] = roughmet_map(im)
                except (ValueError, TypeError):
                    im = None
            self._maps[key] = im
        return key if self._maps[key] is not None else ""

    def _texture(self, name: str, from_livery: bool):
        """(key, decoded image or None)."""
        key = ("livery:" if from_livery else "") + _stem(name)
        if key in self._img:
            return key, self._img[key]
        src = self._source(name, from_livery)
        im = None
        if src is None:
            self.missing.add(_stem(name))
        else:
            try:
                im = decode(src.read())
            except (OSError, zipfile.BadZipFile):
                im = None
            if im is None:
                self.bad.add(_stem(name))
        self._img[key] = im
        return key, im

    def look(self, m) -> int:
        """The look index of an `edm.Material`."""
        diffuse = (m.slots.get(0) or "") if m is not None else ""
        lname = (m.name or "").lower() if m is not None else ""
        live = self.livery.diffuse.get(lname) if self.livery is not None and diffuse else None
        if live and live[0] and live[0].lower() != "empty":
            diffuse, from_livery = live[0], live[1]
        else:
            from_livery = False
        mtype = (m.material or "") if m is not None else ""
        blending = m.blending if m is not None else 0
        maps = {}
        for slot in (1, 2):
            name = (m.slots.get(slot) or "") if m is not None else ""
            own = False
            lv = self.livery.maps.get(slot, {}).get(lname) if self.livery is not None and name else None
            if lv and lv[0] and lv[0].lower() != "empty":
                name, own = lv[0], lv[1]
            if name and name.lower() != "empty" and (slot == 1 or is_roughmet(name)):
                maps[slot] = (name, own)
        key = (mtype, lname, _stem(diffuse), from_livery, blending, getattr(m, "decal", 0),
               tuple((k, _stem(n), o) for k, (n, o) in sorted(maps.items())))
        if key in self._by_key:
            return self._by_key[key]
        lk = Look(m.name if m is not None else "default")
        if "glass" in mtype or "glass" in lname:
            lk.kind, lk.alpha = "glass", "BLEND"
        elif "self_illum" in mtype:
            lk.kind = "emissive"
        elif live:
            lk.kind = "paint"
        elif re.search(r"track|gusen|traki", lname):
            lk.kind = "track"
        elif getattr(m, "decal", 0):
            lk.kind = "decal"
        if lk.alpha == "OPAQUE" and blending in (1, 2):
            lk.alpha = "MASK"
        lk.double = lk.alpha != "OPAQUE"
        uni = m.uniforms if m is not None else {}
        tint = 1.0
        dv = uni.get("diffuseValue")
        if isinstance(dv, (int, float)) and 0.05 < dv < 4:
            tint = float(dv)
        colour = None
        for k in ("color", "diffuseColor", "baseColor"):
            c = uni.get(k)
            if isinstance(c, tuple) and len(c) >= 3:
                colour = c
        im = None
        if diffuse:
            tkey, im = self._texture(diffuse, from_livery)
            if im is not None:
                lk.texture = tkey
        if im is not None:
            a = np.asarray(im, np.float32)
            rgb = a[..., :3].reshape(-1, 3)
            al = a[..., 3].reshape(-1)
            if lk.alpha == "MASK":
                if al.min() >= 250:  # alpha-tested, but the texture has no holes
                    lk.alpha, lk.double = "OPAQUE", False
                vis = al >= 128
                rgb = rgb[vis] if vis.any() else rgb
            elif lk.alpha == "BLEND" and al.min() >= 250:
                lk.factor = (1.0, 1.0, 1.0, 0.35)  # a glass texture without alpha: see-through all the same
            avg = rgb.mean(0) if len(rgb) else np.array(FALLBACK[:3], np.float32)
            avg = np.clip(avg * tint, 0, 255)
            alpha = 255 if lk.alpha != "BLEND" else int(round(float(al.mean()) * lk.factor[3]))
            lk.colour = (int(avg[0]), int(avg[1]), int(avg[2]), max(40, alpha))
        else:
            if colour is not None:
                base = [int(round(min(1.0, max(0.0, float(x))) * 255)) for x in colour[:3]]
            elif lk.kind == "glass":
                base = [60, 70, 80]
            else:
                base = list(FALLBACK[:3])
            alpha = 90 if lk.alpha == "BLEND" else 255
            lk.colour = (base[0], base[1], base[2], alpha)
            lk.alpha = "BLEND" if lk.kind == "glass" else "OPAQUE"
            lk.double = lk.alpha != "OPAQUE"
            lk.factor = tuple(_srgb_to_linear(c / 255) for c in lk.colour[:3]) + (lk.colour[3] / 255,)
        if tint != 1.0 and lk.texture:
            lk.factor = (min(1.0, tint),) * 3 + (lk.factor[3],)
        if lk.texture and lk.kind != "emissive":
            if 1 in maps:
                lk.normal = self._map(*maps[1], "n")
            if 2 in maps:
                lk.mr = self._map(*maps[2], "r")
        self.looks.append(lk)
        self._by_key[key] = len(self.looks) - 1
        return self._by_key[key]

    def map(self, materials: list) -> np.ndarray:
        """Look index per material of an EDM file (as its faces' material indices index it)."""
        return np.array([self.look(m) for m in materials] or [0], np.int64)

    def gltf(self, usage: dict, near: set | None = None) -> tuple[list[dict], list[tuple[bytes, str]], dict, dict]:
        """glTF materials and images for the looks used (`usage`: look index -> triangles drawn, finest level;
        `near`: the looks lod0 draws, which get their normal and roughness/metal maps - default all); returns
        (materials, images [(bytes, mime)], look index -> material index for lod0, the same for lod1/lod2: a look
        with maps has a second material without them there)."""
        used = sorted(usage, key=lambda k: -usage[k])
        tex_use: dict[str, int] = {}
        alpha_of: dict[str, bool] = {}
        for k in used:
            lk = self.looks[k]
            if lk.texture:
                tex_use[lk.texture] = tex_use.get(lk.texture, 0) + usage[k]
                alpha_of[lk.texture] = alpha_of.get(lk.texture, False) or lk.alpha != "OPAQUE"
        order = sorted(tex_use, key=lambda t: -tex_use[t])
        side = {t: MAX_SIDE if i < 4 else MAX_SIDE // 2 for i, t in enumerate(order)}
        enc: dict[str, tuple[bytes, str]] = {}

        def encode_all():
            for t in order:
                im = self._img[t]
                s = side[t]
                if max(im.size) > s:
                    from PIL import Image
                    k = s / max(im.size)
                    im = resize_bands(im, (max(1, round(im.size[0] * k)), max(1, round(im.size[1] * k))), Image.LANCZOS)
                if alpha_of[t] and np.asarray(im)[..., 3].min() < 250:
                    enc[t] = encode(im, True)
                else:
                    enc[t] = encode(im, False)

        encode_all()
        for _ in range(8):
            total = sum(len(b) for b, _ in enc.values())
            if total <= BUDGET:
                break
            # The least used of the largest images halve first.
            big = [t for t in reversed(order) if side[t] > MIN_SIDE]
            if not big:
                break
            top = max(side[t] for t in big)
            for t in big:
                if side[t] == top:
                    side[t] //= 2
                    break
            encode_all()
        images = [enc[t] for t in order]
        img_index = {t: i for i, t in enumerate(order)}
        maps = self._encode_maps(usage, near)
        for t, data in maps.items():
            img_index[t] = len(images)
            images.append(data)
        mats, mat_of, far_of = [], {}, {}
        for k in sorted(usage):
            lk = self.looks[k]
            m = self._material(k, lk, img_index, enc)
            mat_of[k] = far_of[k] = len(mats)
            mats.append(m)
            near_maps = (lk.normal in maps, lk.mr in maps)
            if any(near_maps) and (near is None or k in near):
                full = json_copy(m)
                pbr = full["pbrMetallicRoughness"]
                if near_maps[0]:
                    full["normalTexture"] = {"index": img_index[lk.normal], "texCoord": 0, "scale": 1}
                if near_maps[1]:
                    pbr["metallicRoughnessTexture"] = {"index": img_index[lk.mr]}
                    pbr["metallicFactor"] = 1.0
                    pbr["roughnessFactor"] = 1.0
                    if self._occl.get(lk.mr):
                        full["occlusionTexture"] = {"index": img_index[lk.mr]}
                mat_of[k] = len(mats)
                mats.append(full)
        return mats, images, mat_of, far_of

    def _encode_maps(self, usage: dict, near: set | None) -> dict:
        """Normal and roughness/metal maps of the looks lod0 draws, JPEG (q 90) at most `MAP_SIDE`, all within
        `MAP_BUDGET` (the least used halve first)."""
        use: dict[str, int] = {}
        for k, n in usage.items():
            if near is not None and k not in near:
                continue
            lk = self.looks[k]
            for t in (lk.normal, lk.mr):
                if t and self._maps.get(t) is not None:
                    use[t] = use.get(t, 0) + n
        order = sorted(use, key=lambda t: -use[t])
        side = {t: MAP_SIDE if i < 6 else MAP_SIDE // 2 for i, t in enumerate(order)}
        enc: dict[str, tuple[bytes, str]] = {}

        def encode_all():
            from PIL import Image

            for t in order:
                im = self._maps[t]
                if max(im.size) > side[t]:
                    k = side[t] / max(im.size)
                    im = im.resize((max(1, round(im.size[0] * k)), max(1, round(im.size[1] * k))), Image.LANCZOS)
                enc[t] = encode(im, False, 90)

        encode_all()
        for _ in range(8):
            if sum(len(b) for b, _ in enc.values()) <= MAP_BUDGET:
                break
            big = [t for t in reversed(order) if side[t] > MIN_SIDE // 2]
            if not big:
                break
            top = max(side[t] for t in big)
            for t in big:
                if side[t] == top:
                    side[t] //= 2
                    break
            encode_all()
        return {t: enc[t] for t in order}

    def _material(self, k: int, lk: Look, img_index: dict, enc: dict) -> dict:
        m: dict = {"name": lk.name[:64] or f"m{k}",
                   "pbrMetallicRoughness": {"baseColorFactor": [round(x, 4) for x in lk.factor],
                                            "metallicFactor": 0.0, "roughnessFactor": 0.8}}
        if lk.texture:
            m["pbrMetallicRoughness"]["baseColorTexture"] = {"index": img_index[lk.texture]}
        if lk.alpha != "OPAQUE":
            m["alphaMode"] = lk.alpha
            if lk.alpha == "MASK":
                m["alphaCutoff"] = lk.cutoff
            if lk.alpha == "BLEND" and lk.texture and enc[lk.texture][1] == "image/jpeg":
                m["pbrMetallicRoughness"]["baseColorFactor"][3] = round(lk.colour[3] / 255, 4)
        if lk.alpha == "MASK" and lk.texture and enc[lk.texture][1] == "image/jpeg":
            m.pop("alphaMode", None)
            m.pop("alphaCutoff", None)
        if lk.double:
            m["doubleSided"] = True
        if lk.kind:
            m["extras"] = {"kind": lk.kind}
        return m
