"""
A theatre's own object models: `Mods/terrains/<theatre>/Models/<set>/<set>.ref` (the meshes) and `<set>.ref.m5`
(each model's levels of detail and the distances the game draws them at). Houses, hangars, factories, towers,
bridges, walls, fences, lamps, trees: whatever the theatre's scene (`scene5`) places by name. Read in memory to
draw the level; nothing of these files is written anywhere but the level the user makes from their own install.

Eagle Dynamics documents none of this. The layout below was read from the files themselves (the data, never the
program). Neither file is compressed or enciphered; both start like `.surface5`:

    0x00  u32 2, u32 0x30
    0x08  u64 index length = where the data begins; every data offset counts from here
    0x20  u32 n, the type name (`landscape4::lReferenceFile` / `lModels5File`), ...

**`.ref`: records**, one per level of detail of a model (and one per ground shadow quad):

    u32 11, u32 n, name[n]       the model's name, as the scene and the `.m5` give it
    float32[4]                   (zero)
    float32[6]                   bounds in the model's frame (min x y z, max x y z)
    u32 g                        vertex sets (2: an indexed one and the same triangles unindexed)
    u32 n, shader[n]             `VaryHouse4.1`, `VaryHouseLod4.1`, ...
    u32 n, material[n]           `Building`, ...
    u32 k, then k properties     u32 n, name[n], u32 0, u32 m, then m strings (`diffuseTexture`: its file)
    u32 0xFFFFFFFF

and its vertex sets, each `u32 2, u32 vertex count, u32 stream count` and the streams, written as in `.surface5`
(`u32 1, u32 n, name[n], u16 element type, u16 element size, u32 flags, u64 byte count, u32 offset low,
u16 offset high`): `P` (float32 x y z), `N`, texture coordinates (`UV0`, `diffuseTexCoord`), ... and, in the
indexed set, `TRI` (three u32 a triangle). The unindexed set holds the same triangles once more, corner by corner
(its vertex count is three times the indexed set's triangles): it is not read. A record whose set carries
`occlusionTexCoord` and no normals is the model's ground shadow (a flat quad): not a level of detail.

**Newer theatres** (every one but Caucasus and Nevada; shaders `VaryHouse5.1`, `VaryHouseLod5.1`, `Speedtree5.1`)
write the same records without properties and without an `.m5`:

- in place of `k` properties `u32 0, u32 material`: a number into the **materials table** near the end of the index
  (after every record and the models' collision shapes), which is `u32 n` and n times `u32 2, shader, material,
  k properties, u32 0xFFFFFFFF`, written as in a record. A level of detail names its `diffuseTexture` there (a
  picture baked for that level); a finest level has none (tiled `fabric.*` textures picked per vertex), but parts of
  it may name a `surfaceColorTexture` (`UV0`): a sign, a mosaic, a pool.
- each vertex set is followed by `u32 2, u32 1`, the `shaderDefine` property and, 12 bytes past it, a byte 1 and four
  float64 distances as an `.m5` has them (fades in from, to; has faded out by, begins to), and once more for a
  second setting. Records of one model that fade in over the same range are one level together.

**`.ref.m5`**: per model its levels (`lod0`, `lod1`, ...), each with, per vertex set, four float64 distances: the
range it fades in over and the range it fades out over (`lod0` of a hangar: 0, 0, 700, 700; `lod1`: 600, 700,
9300, 7500). A level's distance here is where it has faded out (the largest of its sets' third values).

**Trees and bushes** are `.ref` files of the same layout in `Mods/terrains/<theatre>/SurfaceDetails` (shader
`Speedtree4.1`, material `Trees`), without an `.m5`. Their records come in file order a level at a time, each level
its leaves and its bark (two textures), the last level the far cards (billboards).

Triangles wind counter-clockwise seen from the side the stored normals point to (glTF's front faces); a tree's
leaf cards are drawn from both sides by the game, wound either way.

The model frame is DCS's: x forward, y up, z right; a scene's placement turns it into world metres (x north, y up,
z east), the frame of the level's ground and of the glTF, so no axis is mirrored anywhere.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

REF_TYPE = b"landscape4::lReferenceFile"
M5_TYPE = b"lModels5File"

#: Lookaheads, so a candidate that turns out not to be one does not swallow the start of a real one after it.
_RECORD = re.compile(rb"(?=\x0b\x00\x00\x00([\x01-\x40])\x00\x00\x00)", re.S)
_SET = re.compile(rb"\x02\x00\x00\x00(....)([\x01-\x40])\x00\x00\x00\x01\x00\x00\x00\x01\x00\x00\x00P", re.S)
_NAME = re.compile(rb"[A-Za-z0-9_\-\.\(\) ]+")
_LOD = re.compile(rb"\x04\x00\x00\x00lod([0-9])")
_MATERIAL = re.compile(rb"(?=\x02\x00\x00\x00([\x04-\x40])\x00\x00\x00[A-Za-z][A-Za-z0-9_]*[0-9]\.[0-9])")
_DEFINE = re.compile(rb"\x0c\x00\x00\x00shaderDefine")
_M5_MODEL = re.compile(rb"(?=\x01\x00\x00\x00([\x01-\x40])\x00\x00\x00)")


class RefError(ValueError):
    """The file is not laid out the way this reader knows."""


@dataclass
class Piece:
    """One level of detail of a model: its triangles in the model's frame."""

    positions: np.ndarray  # float32 n x 3
    triangles: np.ndarray  # uint32 m x 3
    uv: np.ndarray | None = None  # float32 n x 2, where the set has diffuse texture coordinates
    colours: np.ndarray | None = None  # float32 n x 3, where the level's parts have colours of their own (trees)
    #: Runs of triangles drawn with a picture: (first triangle, triangles, picture name in `Library.pictures`), with
    #: `uv` for every vertex; None when the level is drawn in its colours alone.
    prims: list | None = None


@dataclass
class Record:
    name: str
    shader: str
    material: str
    bounds: tuple
    properties: dict = field(default_factory=dict)
    shadow: bool = False
    piece: Piece | None = None
    at: int = 0
    #: Newer theatres: the range (m) it fades in over and the range it fades out over (has gone by, begins to go).
    fade: tuple | None = None

    @property
    def triangles(self) -> int:
        return 0 if self.piece is None else int(len(self.piece.triangles))


def _text(b: bytes, o: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<I", b, o)
    if n > 4096 or o + 4 + n > len(b):
        raise RefError(f"string of {n} at {o}")
    return b[o + 4:o + 4 + n].decode("latin-1"), o + 4 + n


def _header(b: bytes, kind: bytes) -> int:
    if len(b) < 0x30 or struct.unpack_from("<II", b, 0) != (2, 0x30):
        raise RefError("not a DCS landscape file")
    (index,) = struct.unpack_from("<Q", b, 8)
    (n,) = struct.unpack_from("<I", b, 0x20)
    if b[0x24:0x24 + n] != kind or index > len(b):
        raise RefError(f"not a {kind.decode()} file")
    return int(index)


def _streams(b: bytes, o: int, count: int) -> dict:
    out = {}
    for _ in range(count):
        one, n = struct.unpack_from("<II", b, o)
        if one != 1 or n > 64:
            raise RefError(f"stream entry at {o}")
        name = b[o + 8:o + 8 + n].decode("latin-1")
        o += 8 + n
        typ, size, flags, nbytes, lo, hi = struct.unpack_from("<HHIQIH", b, o)
        o += 22
        out[name] = (typ, size, flags, int(nbytes), lo | (hi << 32))
    return out


def _array(data: memoryview, entry, dtype: str, width: int) -> np.ndarray | None:
    _typ, _size, _flags, nbytes, offset = entry
    item = np.dtype(dtype).itemsize * width
    if nbytes % item or offset + nbytes > len(data):
        return None
    return np.frombuffer(data, dtype, nbytes // np.dtype(dtype).itemsize, offset).reshape(-1, width)


def _properties(b: bytes, o: int) -> tuple[dict, int]:
    (k,) = struct.unpack_from("<I", b, o)
    if k > 256:
        raise RefError(f"{k} properties at {o}")
    o += 4
    out = {}
    for _ in range(k):
        name, o = _text(b, o)
        _zero, m = struct.unpack_from("<II", b, o)
        o += 8
        if m > 64:
            raise RefError(f"{m} values at {o}")
        vals = []
        for _ in range(m):
            v, o = _text(b, o)
            vals.append(v)
        out[name] = vals[0] if len(vals) == 1 else vals
    return out, o


def _materials(head: bytes, start: int) -> list[tuple[str, str, dict]]:
    """The materials table of a newer theatre's `.ref` (shader, material, properties), searched from `start` on;
    empty when the file has none."""
    for m in _MATERIAL.finditer(head, start):
        o = m.start()
        (n,) = struct.unpack_from("<I", head, o - 4)
        if not 1 <= n <= 100_000:
            continue
        out = []
        try:
            for _ in range(n):
                if struct.unpack_from("<I", head, o) != (2,):
                    raise RefError(f"material at {o}")
                shader, o = _text(head, o + 4)
                material, o = _text(head, o)
                props, o = _properties(head, o)
                if struct.unpack_from("<I", head, o) != (0xFFFFFFFF,):
                    raise RefError(f"material's end at {o}")
                o += 4
                out.append((shader, material, props))
        except (RefError, struct.error):
            continue
        return out
    return []


def _fade(head: bytes, start: int, end: int) -> tuple | None:
    """The distances after a newer record's vertex sets: the farthest-reaching four of a sane order, or None."""
    best = None
    for m in _DEFINE.finditer(head, start, end):
        try:
            _value, o = _text(head, m.end())
        except (RefError, struct.error, UnicodeDecodeError):
            continue
        if o + 45 > end:
            continue
        one, *v = struct.unpack_from("<B4d", head, o + 12)
        if one == 1 and all(np.isfinite(v)) and 0 <= v[0] <= v[1] <= 1e7 and v[2] > 0:
            if best is None or v[2] > best[2]:
                best = tuple(float(min(x, 1e7)) for x in v)
    return best


def read_ref(path: str | Path, names: set[str] | None = None, geometry: bool = True) -> list[Record]:
    """Every record of a `.ref` (those of `names` only, when given), with its level's triangles (`geometry`; without,
    only the file's index is read and each level's counts are given as zero arrays of their sizes)."""
    with open(path, "rb") as f:
        b = f.read(0x40)
        if len(b) >= 0x10 and not geometry:
            (index,) = struct.unpack_from("<Q", b, 8)
            b += f.read(max(0, int(index) - len(b)))
        else:
            b += f.read()
    index = _header(b, REF_TYPE)
    head = b[:index]
    data = memoryview(b)[index:]
    starts: list[tuple[int, str, int]] = []
    for m in _RECORD.finditer(head):
        n = m.group(1)[0]
        o = m.start() + 8
        raw = head[o:o + n]
        if len(raw) < n or not _NAME.fullmatch(raw):
            continue
        o += n
        if o + 48 > len(head):
            continue
        bounds = struct.unpack_from("<6f", head, o + 16)
        (g,) = struct.unpack_from("<I", head, o + 40)
        if not (1 <= g <= 16 and all(np.isfinite(bounds))):
            continue
        try:
            shader, p = _text(head, o + 44)
        except RefError:
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*[0-9]\.[0-9]", shader):
            continue
        starts.append((m.start(), raw.decode("latin-1"), o + 16))
    out: list[Record] = []
    table: list | None = None  # the materials, read once the first record asks for one
    for i, (at, name, bo) in enumerate(starts):
        if names is not None and name not in names:
            continue
        end = starts[i + 1][0] if i + 1 < len(starts) else len(head)
        bounds = struct.unpack_from("<6f", head, bo)
        shader, o = _text(head, bo + 28)
        material, o = _text(head, o)
        fade = None
        if head[o:o + 4] == b"\0\0\0\0" and shader.endswith("5.1") and o + 8 <= len(head):
            if table is None:
                table = _materials(head, starts[-1][0])
            (k,) = struct.unpack_from("<I", head, o + 4)
            hit = table[k] if k < len(table) else None
            # The table says the shader and material again: a number that does not lead back to them is not one.
            props = hit[2] if hit and hit[0] == shader and hit[1].lower() == material.lower() else {}
            o += 8
            fade = _fade(head, o, end)
        else:
            try:
                props, o = _properties(head, o)
            except (RefError, struct.error):
                props = {}
        rec = Record(name, shader, material, tuple(float(v) for v in bounds), dict(props), at=at, fade=fade)
        for sm in _SET.finditer(head, o, end):
            (nv,) = struct.unpack_from("<I", sm.group(1))
            try:
                st = _streams(head, sm.start() + 12, sm.group(2)[0])
            except (RefError, struct.error):
                continue
            if "occlusionTexCoord" in st and "N" not in st:
                rec.shadow = True
                continue
            if "TRI" not in st or "P" not in st:
                continue
            if geometry:
                pos = _array(data, st["P"], "<f4", 3)
                tri = _array(data, st["TRI"], "<u4", 3)
                if pos is None or tri is None or len(pos) != nv or (len(tri) and int(tri.max()) >= len(pos)):
                    continue
                uvs = st.get("diffuseTexCoord") or st.get("UV0")
                uv = _array(data, uvs, "<f4", 2) if uvs is not None and uvs[3] == nv * 8 else None
                rec.piece = Piece(np.array(pos, np.float32), np.array(tri, np.uint32),
                                  None if uv is None else np.array(uv, np.float32))
            else:
                rec.piece = Piece(np.zeros((nv, 3), np.float32), np.zeros((st["TRI"][3] // 12, 3), np.uint32))
            break
        out.append(rec)
    return out


def read_m5(path: str | Path) -> dict[str, dict[int, float]]:
    """Model name -> {level number: the distance (m) it has faded out by} from a `.ref.m5`."""
    b = Path(path).read_bytes()
    _header(b, M5_TYPE)
    models: list[tuple[int, str]] = []
    for m in _M5_MODEL.finditer(b):
        n = m.group(1)[0]
        o = m.start() + 8
        raw = b[o:o + n]
        if len(raw) == n and _NAME.fullmatch(raw) and not re.fullmatch(rb"lod[0-9]", raw):
            # A model's entry: its name, then its bounds (six floats, unset ones the largest float).
            nxt = b[o + n:o + n + 4]
            if len(nxt) == 4 and nxt in (b"\xff\xff\x7f\x7f",):
                models.append((m.start(), raw.decode("latin-1")))
    out: dict[str, dict[int, float]] = {}
    for i, (at, name) in enumerate(models):
        end = models[i + 1][0] if i + 1 < len(models) else len(b)
        lods: dict[int, float] = {}
        for lm in _LOD.finditer(b, at, end):
            k = int(lm.group(1))
            o = lm.start()
            far = 0.0
            # Each vertex set's four distances: 45 bytes past the level's name, then every 148 bytes.
            for s in range(8):
                p = o + 45 + 148 * s
                if p + 32 > end:
                    break
                vals = struct.unpack_from("<4d", b, p)
                if not all(np.isfinite(vals)) or not (0 <= vals[0] <= vals[1] <= 1e7 and 0 < vals[2] <= 1e7):
                    break
                far = max(far, vals[2])
            if far > 0:
                lods[k] = far
        if lods:
            out.setdefault(name, {}).update(lods)
    return out


@dataclass
class Model:
    """A model's levels of detail, finest first, and the distance up to which the game draws each."""

    name: str
    levels: list[Piece]
    distances: list[float | None]
    shaders: list[str]
    bounds: tuple
    tree: bool = False
    stand_in: str | None = None  # drawn with another model's shape (the one named), sized to this one's box
    sources: list | None = None  # per level, the records it is made of (in the order its piece joins them)

    @property
    def triangles(self) -> list[int]:
        return [int(len(p.triangles)) for p in self.levels]


#: Colours of a tree's parts (its own textures are not read): bark, and leaves (and the far cards).
BARK = (0.36, 0.29, 0.21)
LEAVES = (0.27, 0.37, 0.18)


def is_tree(r: Record) -> bool:
    """A tree or bush (`SurfaceDetails`): drawn as plants, its levels each made of several records."""
    return r.material.lower() == "trees" or r.shader.lower().startswith(("speedtree", "treeinstancer"))


def merge(pieces: list[Piece], colours: list[tuple] | None = None) -> Piece:
    """Pieces as one (one primitive a level), each piece's vertices in its colour when `colours` are given."""
    pos, tri, cols = [], [], []
    at = 0
    for i, p in enumerate(pieces):
        pos.append(np.asarray(p.positions, np.float32))
        tri.append(np.asarray(p.triangles, np.int64) + at)
        if colours is not None:
            cols.append(np.broadcast_to(np.asarray(colours[i], np.float32), (len(p.positions), 3)))
        at += len(p.positions)
    uv = None
    if any(p.uv is not None and len(p.uv) == len(p.positions) for p in pieces):
        uv = np.concatenate([np.asarray(p.uv, np.float32) if p.uv is not None and len(p.uv) == len(p.positions)
                             else np.zeros((len(p.positions), 2), np.float32) for p in pieces])
    return Piece(np.concatenate(pos), np.concatenate(tri).astype(np.uint32), uv,
                 colours=np.concatenate(cols).astype(np.float32) if cols else None)


def tree_levels(recs: list[Record]) -> list[list[Record]]:
    """A tree's records in file order grouped into its levels: a level is its leaves and its bark (each with a
    texture of its own); a record whose texture the level already has starts the next level. The far cards
    (records with a billboard texture: an upright cross and a flat one, one texture) are the last level, together."""
    out: list[list[Record]] = []
    cards: list[Record] = []
    seen: set = set()
    for r in sorted(recs, key=lambda r: r.at):
        tex = str(r.properties.get("diffuseTexture", "")).lower()
        if "billboard" in tex:
            cards.append(r)
            continue
        if not out or tex in seen:
            out.append([])
            seen = set()
        out[-1].append(r)
        seen.add(tex)
    return out + ([cards] if cards else [])


def _tree_model(name: str, recs: list[Record]) -> Model:
    levels = []
    for group in tree_levels(recs):
        cols = [BARK if "bark" in str(r.properties.get("diffuseTexture", "")).lower() else LEAVES for r in group]
        levels.append((group, merge([r.piece for r in group], cols)))
    levels.sort(key=lambda g: -len(g[1].triangles))
    fades = [max((r.fade[2] for r in g if r.fade), default=None) for g, _ in levels]
    lo = np.min([r.bounds[:3] for g, _ in levels for r in g], axis=0)
    hi = np.max([r.bounds[3:] for g, _ in levels for r in g], axis=0)
    return Model(name, [p for _g, p in levels], fades, [g[0].shader for g, _ in levels],
                 tuple(float(v) for v in (*lo, *hi)), tree=True, sources=[g for g, _ in levels])


def _faded_model(name: str, recs: list[Record]) -> Model:
    """A newer theatre's model: records that fade in over the same range are one level (its walls and, with a
    picture of their own, its signs), nearest first, each with the distance it has faded out by. A level with no
    fewer triangles than the one before is left out (the one before is drawn as far as it was)."""
    by: dict[tuple, list[Record]] = {}
    for r in sorted(recs, key=lambda r: r.at):
        by.setdefault(r.fade[:2], []).append(r)
    levels: list[list[Record]] = []
    dists: list[float | None] = []
    for key in sorted(by):
        group = sorted(by[key], key=lambda r: -r.triangles)
        far = max(r.fade[2] for r in group)
        n = sum(r.triangles for r in group)
        if levels and n >= sum(r.triangles for r in levels[-1]):
            dists[-1] = max(dists[-1], far)
            continue
        levels.append(group)
        dists.append(far)
    pieces = [g[0].piece if len(g) == 1 else merge([r.piece for r in g]) for g in levels]
    lo = np.min([r.bounds[:3] for g in levels for r in g], axis=0)
    hi = np.max([r.bounds[3:] for g in levels for r in g], axis=0)
    return Model(name, pieces, dists, [g[0].shader for g in levels], tuple(float(v) for v in (*lo, *hi)),
                 sources=levels)


def models_of(records: list[Record], distances: dict[str, dict[int, float]] | None = None) -> dict[str, Model]:
    """Each model's levels from its records: those with triangles, finest (most triangles) first, a level with as
    many triangles as the one before left out; distances from the `.m5` by level number where it has them. A
    tree's levels are its records grouped (`tree_levels`), each group one piece."""
    by: dict[str, list[Record]] = {}
    for r in records:
        if r.piece is not None and len(r.piece.triangles) and not r.shadow:
            by.setdefault(r.name, []).append(r)
    out = {}
    for name, recs in by.items():
        if all(is_tree(r) for r in recs):
            out[name] = _tree_model(name, recs)
            continue
        if all(r.fade is not None for r in recs):
            out[name] = _faded_model(name, recs)
            continue
        recs = sorted(recs, key=lambda r: -r.triangles)
        kept: list[Record] = []
        for r in recs:
            if kept and r.triangles == kept[-1].triangles:
                continue
            kept.append(r)
        known = sorted((distances or {}).get(name, {}).items())
        far = [d for _k, d in known]
        dists: list[float | None] = [far[i] if i < len(far) else None for i in range(len(kept))]
        lo = np.min([r.bounds[:3] for r in kept], axis=0)
        hi = np.max([r.bounds[3:] for r in kept], axis=0)
        out[name] = Model(name, [r.piece for r in kept], dists, [r.shader for r in kept],
                          tuple(float(v) for v in (*lo, *hi)), sources=[[r] for r in kept])
    return out


class Textures:
    """The theatre's textures by file name: a `.ref`'s own `<set>.texture.zip` first, then the summer and season-less
    archives of `vfstextures` (the trees' atlases). Read only as far as a colour needs: a small mip level."""

    SIDE = 256

    def __init__(self, theatre: Path):
        self.theatre = Path(theatre)
        self._index: dict[str, tuple[Path, str]] | None = None
        self._local: dict[Path, dict[str, str]] = {}
        self._images: dict[tuple, np.ndarray | None] = {}
        self.unreadable = 0

    @staticmethod
    def _names(z: Path) -> dict[str, str]:
        import zipfile

        try:
            with zipfile.ZipFile(z) as f:
                return {n.lower(): n for n in f.namelist()}
        except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
            return {}

    def index(self) -> dict[str, tuple[Path, str]]:
        if self._index is None:
            self._index = {}
            vfs = self.theatre / "vfstextures"
            zips = sorted(vfs.glob("*.zip")) if vfs.is_dir() else []
            for z in zips:
                if re.search(r"autumn|winter|spring|\.min\.", z.name, re.I):
                    continue
                for k, n in self._names(z).items():
                    self._index.setdefault(k, (z, n))
        return self._index

    def _find(self, name: str, near: Path | None) -> tuple[Path, str] | None:
        key = name.lower()
        keys = (key + ".dds", key) if not key.endswith(".dds") else (key,)
        if near is not None:
            z = near.with_name(near.stem + ".texture.zip")
            if z not in self._local:
                self._local[z] = self._names(z) if z.is_file() else {}
            for k in keys:
                if k in self._local[z]:
                    return z, self._local[z][k]
        for k in keys:
            if k in self.index():
                return self.index()[k]
        return None

    def image(self, name: str, near: Path | None = None) -> np.ndarray | None:
        """The texture as float32 RGBA (h, w, 4) in 0..1 (sRGB), at most `SIDE` pixels a side; None when not found
        or not readable."""
        if not name:
            return None
        hit = self._find(name, near)
        if hit is None:
            return None
        if hit not in self._images:
            import zipfile

            from . import textures

            im = None
            try:
                with zipfile.ZipFile(hit[0]) as f:
                    im = textures.decode(f.read(hit[1]), self.SIDE)
            except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
                im = None
            if im is None:
                self.unreadable += 1
            self._images[hit] = None if im is None else np.asarray(im, np.float32) / 255.0
        return self._images[hit]


#: The pictures a level draws its models with: at most this many pixels a side (a building set's facade atlas
#: holds hundreds of houses, so it keeps more than a tree's leaf atlas needs).
PICTURE_SIDE = 2048
TREE_PICTURE_SIDE = 512


def picture(textures: "Textures", name: str, near: Path | None, side: int) -> np.ndarray | None:
    """A texture as uint8 RGBA (h, w, 4), at most `side` pixels a side; None when not found or not readable."""
    if not name:
        return None
    hit = textures._find(name, near)
    if hit is None:
        return None
    key = ("picture", hit, side)
    if key not in textures._images:
        import zipfile

        from . import textures as tx

        im = None
        try:
            with zipfile.ZipFile(hit[0]) as f:
                im = tx.decode(f.read(hit[1]), side)
        except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError):
            im = None
        textures._images[key] = None if im is None else np.asarray(im.convert("RGBA"), np.uint8)
    return textures._images[key]


#: `_nearest_wall`'s shortcut: a coarse triangle turned less than this toward an axis is left out for the fine ones
#: facing along it (their normals are within 54.8 degrees of the axis), and what facing that far away costs at least.
_TOWARD = 0.2
_AWAY = 1 - float(np.cos(np.arccos(_TOWARD) - np.arccos(1 / np.sqrt(3))))


def _nearest_wall(cf: np.ndarray, nf: np.ndarray, cc: np.ndarray, nc: np.ndarray, use: np.ndarray, size: float) -> np.ndarray:
    """Per fine triangle (centre, unit normal) the coarse one of `use` that costs least: the distance to its plane, a
    quarter of the distance to its centre, and the model's `size` for facing another way. A landmark has 100,000 fine
    triangles and thousands of coarse ones, so each fine one is first compared only with those facing roughly its
    way; one whose best costs more than facing away would is compared with all."""
    pick = np.empty(len(cf), np.int64)
    if not len(cf):
        return pick
    mid = cc[use].mean(0)

    def search(rows: np.ndarray, among: np.ndarray) -> np.ndarray:
        n, c = nc[among].astype(np.float32), (cc[among] - mid).astype(np.float32)
        off, sq = (n * c).sum(1), (c * c).sum(1)
        cost = np.empty(len(rows), np.float32)
        # Small blocks: they stay in the processor's cache and the arrays are not asked of Windows anew every time
        # (20 times faster than blocks of 4 million).
        step = max(1, 60_000 // len(among))
        for i in range(0, len(rows), step):
            r = rows[i:i + step]
            q = (cf[r] - mid).astype(np.float32)
            d = np.abs(q @ n.T - off)
            far = (q * q).sum(1)[:, None] + sq - 2 * (q @ c.T)
            d += 0.25 * np.sqrt(np.maximum(far, 0, out=far), out=far)
            d += size * (1 - nf[r].astype(np.float32) @ n.T)
            at = d.argmin(1)
            pick[r] = among[at]
            cost[i:i + step] = d[np.arange(len(r)), at]
        return cost

    axis = np.abs(nf).argmax(1)
    side = np.where(nf[np.arange(len(nf)), axis] < 0, -1.0, 1.0)
    again = []
    for k in range(3):
        for s in (-1.0, 1.0):
            rows = np.flatnonzero((axis == k) & (side == s))
            if not len(rows):
                continue
            among = use[nc[use, k] * s >= _TOWARD]
            if not len(among):
                again.append(rows)
                continue
            again.append(rows[search(rows, among) > size * _AWAY])
    rest = np.concatenate(again)
    if len(rest):
        search(rest, use)
    return pick


def facade(fine: Piece, coarse: Piece, size: float) -> Piece:
    """`fine` (a level drawn in the game with tiled detail textures, which are not read) laid with the picture of
    `coarse` (its own baked look): each triangle takes the coarse triangle that faces the same way and lies
    nearest, and its corners that triangle's picture where they fall on its plane. Corners are not shared, so
    one wall does not drag the next one's picture round a corner. Returns the new piece (prims as `coarse`'s)."""
    pf = np.asarray(fine.positions, np.float64)
    ff = np.asarray(fine.triangles, np.int64)
    pc = np.asarray(coarse.positions, np.float64)
    fc = np.asarray(coarse.triangles, np.int64)
    a, b, c = pc[fc[:, 0]], pc[fc[:, 1]], pc[fc[:, 2]]
    nc = np.cross(b - a, c - a)
    area_c = np.linalg.norm(nc, axis=1)
    keep = area_c > 1e-9
    nc = np.where(keep[:, None], nc / np.maximum(area_c, 1e-12)[:, None], 0.0)
    cc = (a + b + c) / 3
    fa, fb, fcn = pf[ff[:, 0]], pf[ff[:, 1]], pf[ff[:, 2]]
    nf = np.cross(fb - fa, fcn - fa)
    nf /= np.maximum(np.linalg.norm(nf, axis=1, keepdims=True), 1e-12)
    cf = (fa + fb + fcn) / 3
    pick = _nearest_wall(cf, nf, cc, nc, np.flatnonzero(keep) if keep.any() else np.arange(len(fc)), size)
    # Each corner's barycentric place on the picked triangle's plane, clamped into it.
    corners = pf[ff].reshape(-1, 3)
    t = np.repeat(pick, 3)
    A, B, C = a[t], b[t], c[t]
    v0, v1, v2 = B - A, C - A, corners - A
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
    den = np.where(np.abs(d00 * d11 - d01 * d01) > 1e-18, d00 * d11 - d01 * d01, 1.0)
    w1 = np.clip((d11 * d20 - d01 * d21) / den, 0.0, 1.0)
    w2 = np.clip((d00 * d21 - d01 * d20) / den, 0.0, 1.0)
    tot = w1 + w2
    over = tot > 1
    tot = np.where(over, tot, 1.0)
    w1, w2 = np.where(over, w1 / tot, w1), np.where(over, w2 / tot, w2)
    w0 = 1 - w1 - w2
    uvc = np.asarray(coarse.uv, np.float64)
    uv = uvc[fc[t, 0]] * w0[:, None] + uvc[fc[t, 1]] * w1[:, None] + uvc[fc[t, 2]] * w2[:, None]
    cols = None
    if fine.colours is not None:
        cols = np.asarray(fine.colours, np.float32)[ff.reshape(-1)]
    out = Piece(corners.astype(np.float32), np.arange(len(corners), dtype=np.uint32).reshape(-1, 3),
                uv.astype(np.float32), cols)
    # The coarse level's runs, by the run each picked triangle is in.
    runs = coarse.prims or []
    of = np.full(len(fc), -1, np.int64)
    for k, (f0, n, _key) in enumerate(runs):
        of[f0:f0 + n] = k
    order = np.argsort(of[pick], kind="stable")
    out.triangles = out.triangles[order]
    prims, at = [], 0
    for k, (_f0, _n, key) in enumerate(runs):
        n = int((of[pick] == k).sum())
        if n:
            prims.append((at, n, key))
            at += n
    if at < len(ff):
        prims.append((at, len(ff) - at, None))
    out.prims = prims
    return out


def picture_levels(model: Model, textures: "Textures", near: Path | None, pictures: dict, side: int = PICTURE_SIDE) -> int:
    """Lay the model's levels with their own pictures (`Piece.prims`, `pictures` collects them by name): a tree's
    leaves and bark their atlases (cut out by their alpha), a level with a diffuse texture that texture, and a
    building's finest levels (tiled detail textures in the game) the picture of its nearest coarser level that has
    one (`facade`). Returns the levels that got a picture."""
    if not model.sources or model.stand_in:
        return 0
    got = 0
    side = min(side, TREE_PICTURE_SIDE) if model.tree else side
    for i, recs in enumerate(model.sources):
        piece = model.levels[i]
        runs, at = [], 0
        for r in recs if model.tree else recs[:1]:
            n = int(len(r.piece.triangles))
            name = str(r.properties.get("diffuseTexture", "")).lower()
            img = picture(textures, name, near, side) if r.piece.uv is not None else None
            if img is not None:
                # A tree's leaves cut out by their alpha; another model's alpha is something else (gloss, light).
                pictures.setdefault(name, img if model.tree else np.ascontiguousarray(img[:, :, :3]))
                runs.append((at, n, name))
            else:
                runs.append((at, n, None))
            at += n
        if any(k is not None for _a, _n, k in runs) and piece.uv is not None and len(piece.uv) == len(piece.positions):
            piece.prims = runs
            got += 1
    if not model.tree:
        lo, hi = np.asarray(model.bounds[:3]), np.asarray(model.bounds[3:])
        size = max(float(np.linalg.norm(hi - lo)), 1.0)
        for i in range(len(model.levels) - 2, -1, -1):
            if model.levels[i].prims is None and model.levels[i + 1].prims is not None:
                model.levels[i] = facade(model.levels[i], model.levels[i + 1], size)
                got += 1
    return got


def own_picture(r: Record) -> str:
    """The picture a newer theatre's record is laid with by its own coordinates: a level's baked look, or a finest
    level's part with a colour texture of its own (`USE_COLOR`: signs, mosaics, vehicles); "" for one drawn with
    tiled detail textures."""
    name = r.properties.get("diffuseTexture")
    if not name and "USE_COLOR" in str(r.properties.get("shaderDefine", "")).split("|"):
        name = r.properties.get("surfaceColorTexture")
    return str(name or "").lower()


def _weld(p: Piece) -> Piece:
    """The piece with vertices of the same place and picture coordinates (and colour) made one."""
    cols = [np.asarray(p.positions, np.float32), np.asarray(p.uv, np.float32)]
    if p.colours is not None:
        cols.append(np.asarray(p.colours, np.float32))
    rows = np.ascontiguousarray(np.concatenate(cols, axis=1))
    view = rows.view(np.dtype((np.void, rows.shape[1] * 4))).reshape(-1)
    _, first, back = np.unique(view, return_index=True, return_inverse=True)
    return Piece(np.asarray(p.positions, np.float32)[first], back.reshape(-1)[np.asarray(p.triangles, np.int64)].astype(np.uint32),
                 np.asarray(p.uv, np.float32)[first], None if p.colours is None else np.asarray(p.colours, np.float32)[first], p.prims)


def dress(model: Model, textures: "Textures", near: Path | None, pictures: dict, side: int = PICTURE_SIDE) -> int:
    """A newer theatre's model (`_faded_model`) in its pictures: each part of a level its own (`own_picture`), a part
    without one the picture of the next coarser level (`facade`). `pictures` collects them by name; the vertex colours
    are the texels under the vertices, for whoever draws without pictures. Returns the levels that got a picture."""
    if not model.sources or model.stand_in or model.tree:
        return 0
    size = max(float(np.linalg.norm(np.asarray(model.bounds[3:]) - np.asarray(model.bounds[:3]))), 1.0)
    got = 0
    for i in range(len(model.sources) - 1, -1, -1):
        coarse = next((p for p in model.levels[i + 1:] if p.prims), None)
        parts: list[Piece] = []
        for r in model.sources[i]:
            part = Piece(r.piece.positions, r.piece.triangles, r.piece.uv)
            name = own_picture(r)
            img = picture(textures, name, near, side) if part.uv is not None else None
            # A plain one-colour picture (`white.png`: a roof tinted by the game) says less than the coarser level's.
            plain = img is not None and coarse is not None and int(np.ptp(img[:, :, :3], axis=(0, 1)).max()) <= 4
            if img is not None and not plain:
                pictures.setdefault(name, np.ascontiguousarray(img[:, :, :3]))
                part.prims = [(0, len(part.triangles), name)]
            elif coarse is not None:
                part = facade(part, coarse, size)
            else:
                part.prims = [(0, len(part.triangles), None)]
            if part.uv is not None:
                part.colours = np.full((len(part.positions), 3), 0.6, np.float32)
                for a, n, key in part.prims:
                    if key in pictures:
                        v = np.unique(part.triangles[a:a + n])
                        part.colours[v] = sample(pictures[key], part.uv[v]).astype(np.float32) / 255.0
                part = _weld(part)
            parts.append(part)
        if not any(k for p in parts for _a, _n, k in p.prims):
            continue
        level = merge(parts)
        level.prims, at = [], 0
        for p in parts:
            level.prims += [(at + a, n, k) for a, n, k in p.prims]
            at += len(p.triangles)
        level.colours = np.concatenate([p.colours if p.colours is not None
                                        else np.full((len(p.positions), 3), 0.6, np.float32) for p in parts])
        model.levels[i] = level
        got += 1
    return got


def sample(img: np.ndarray, uv: np.ndarray) -> np.ndarray:
    """The texel under each texture coordinate (repeating), RGB (n, 3)."""
    h, w = img.shape[:2]
    uv = np.asarray(uv, np.float64)
    x = np.clip((np.mod(uv[:, 0], 1.0) * w).astype(np.int64), 0, w - 1)
    y = np.clip((np.mod(uv[:, 1], 1.0) * h).astype(np.int64), 0, h - 1)
    return img[y, x, :3]


def mean_colour(img: np.ndarray, uv: np.ndarray) -> np.ndarray | None:
    """The mean colour of the texels a piece's coordinates span (their box, inside 0..1), weighted by alpha (leaf
    cards are mostly see-through); None when nothing there is opaque."""
    h, w = img.shape[:2]
    uv = np.clip(np.asarray(uv, np.float64), 0.0, 1.0)
    x0, x1 = int(uv[:, 0].min() * w), int(np.ceil(uv[:, 0].max() * w))
    y0, y1 = int(uv[:, 1].min() * h), int(np.ceil(uv[:, 1].max() * h))
    part = img[y0:max(y1, y0 + 1), x0:max(x1, x0 + 1)]
    a = part[:, :, 3:4]
    if not part.size or float(a.sum()) < 1e-3:
        return None
    return (part[:, :, :3] * a).sum((0, 1)) / a.sum()


def _normals(p: Piece) -> np.ndarray:
    v = np.asarray(p.positions, np.float64)
    f = np.asarray(p.triangles, np.int64)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, f[:, k], fn)
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)


def transfer(fine: Piece, coarse: Piece, size: float) -> np.ndarray:
    """Colours for `fine`'s vertices from the nearest vertex of `coarse` (coloured) facing the same way: distance plus
    a penalty of `size` for opposite normals, so a wall does not take the roof's colour."""
    pf, pc = np.asarray(fine.positions, np.float64), np.asarray(coarse.positions, np.float64)
    nf, nc = _normals(fine), _normals(coarse)
    out = np.empty((len(pf), 3), np.float32)
    step = max(1, 4_000_000 // max(len(pc), 1))
    for a in range(0, len(pf), step):
        d = ((pf[a:a + step, None, :] - pc[None, :, :]) ** 2).sum(2)
        d += (size * 0.5) ** 2 * ((nf[a:a + step, None, :] - nc[None, :, :]) ** 2).sum(2)
        out[a:a + step] = coarse.colours[d.argmin(1)]
    return out


def paint(model: Model, textures: Textures, near: Path | None = None) -> int:
    """Colour the model's levels from its own textures where they can be read: a tree's leaves and bark each their
    texture's mean colour, a level with a diffuse texture by the texel under each vertex, a level without one
    (a building's finest, drawn with tiled detail textures) from the nearest coloured level. Returns the levels
    coloured from a texture."""
    if not model.sources:
        return 0
    got = 0
    for i, recs in enumerate(model.sources):
        piece = model.levels[i]
        if model.tree:
            cols = []
            hit = False
            for r in recs:
                img = textures.image(str(r.properties.get("diffuseTexture", "")), near)
                c = None if img is None or r.piece.uv is None else mean_colour(img, r.piece.uv)
                hit |= c is not None
                fallback = BARK if "bark" in str(r.properties.get("diffuseTexture", "")).lower() else LEAVES
                cols.append(np.broadcast_to(np.asarray(fallback if c is None else c, np.float32),
                                            (len(r.piece.positions), 3)))
            if hit:
                piece.colours = np.concatenate(cols).astype(np.float32)
                got += 1
            continue
        r = recs[0]
        img = textures.image(str(r.properties.get("diffuseTexture", "")), near)
        if img is not None and r.piece.uv is not None and len(r.piece.uv) == len(piece.positions):
            piece.colours = sample(img, r.piece.uv).astype(np.float32)
            got += 1
    if not model.tree:
        lo, hi = np.asarray(model.bounds[:3]), np.asarray(model.bounds[3:])
        size = max(float(np.linalg.norm(hi - lo)), 1.0)
        for i in range(len(model.levels) - 2, -1, -1):
            if model.levels[i].colours is None and model.levels[i + 1].colours is not None:
                model.levels[i].colours = transfer(model.levels[i], model.levels[i + 1], size)
    return got


def model_files(theatre: Path) -> list[Path]:
    """The theatre's `.ref` files (each with its `.m5` beside it where there is one): its objects (`Models`) and
    its trees and bushes (`SurfaceDetails`)."""
    out = []
    for sub, pattern in (("Models", "**/*.ref"), ("SurfaceDetails", "*.ref")):
        root = Path(theatre) / sub
        if root.is_dir():
            out += sorted(p for p in root.glob(pattern) if p.is_file())
    return out


class Library:
    """A theatre's models by name, read from its `.ref` files on first use (only the models asked for)."""

    def __init__(self, theatre: Path, files: list[Path] | None = None, colours: bool = True,
                 side: int = PICTURE_SIDE, lean: bool = False):
        self.lean = lean  # a whole theatre: keep only what is drawn (no records, no picture twice)
        self.side = side  # pixels a side a picture is read at, at most
        self.files = files if files is not None else model_files(theatre)
        self.textures = Textures(theatre) if colours else None
        self.painted = 0  # levels coloured from a texture
        self.pictures: dict[str, np.ndarray] = {}  # the pictures the models' levels are laid with, by name
        self.pictured = 0  # levels laid with a picture
        self._where: dict[str, Path] | None = None
        self._got: dict[str, Model | None] = {}
        self.errors: dict[str, str] = {}

    def where(self) -> dict[str, Path]:
        if self._where is None:
            self._where = {}
            for f in self.files:
                try:
                    for r in read_ref(f, geometry=False):
                        self._where.setdefault(r.name.lower(), f)
                except (RefError, OSError, struct.error) as e:
                    self.errors[f.name] = f"{type(e).__name__}: {e}"
        return self._where

    def load(self, names: list[str]) -> dict[str, Model]:
        """The models of `names` that the theatre has (lower-case keys)."""
        want: dict[Path, set[str]] = {}
        where = self.where()
        for n in names:
            k = n.lower()
            if k in self._got or k not in where:
                continue
            want.setdefault(where[k], set()).add(k)
        for f, keys in want.items():
            try:
                recs = read_ref(f)
                m5 = f.with_name(f.name + ".m5")
                dist = read_m5(m5) if m5.is_file() else {}
                dist = {k.lower(): v for k, v in dist.items()}
                for r in recs:
                    r.name = r.name.lower()
                got = models_of([r for r in recs if r.name in keys], dist)
                if self.textures is not None:
                    for m in got.values():
                        if not m.tree and all(r.fade is not None for g in m.sources for r in g):
                            n = dress(m, self.textures, f, self.pictures, self.side)
                            self.painted += n
                            self.pictured += n
                            if n:
                                continue
                        self.painted += paint(m, self.textures, f)
                        self.pictured += picture_levels(m, self.textures, f, self.pictures, self.side)
            except (RefError, OSError, struct.error) as e:
                self.errors[f.name] = f"{type(e).__name__}: {e}"
                got = {}
            for k in keys:
                self._got[k] = got.get(k)
                if self.lean and k in got:
                    got[k].sources = None
            if self.lean and self.textures is not None:
                self.textures._images.clear()
        return {n.lower(): self._got[n.lower()] for n in names if self._got.get(n.lower()) is not None}
