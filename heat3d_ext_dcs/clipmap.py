"""
The ground's own colour where a theatre keeps it in clipmaps: `clipmaps/colortexture/<set>/<name>.tif.clipmap`.
Eagle Dynamics documents none of this; what follows was read from the files themselves (the data, never the
program) and holds for every theatre installed at the time of writing (format versions 3 and 4).

A file is one square piece of the theatre, kept as a mip pyramid of square tiles, each compressed on its own:

    u32 version (3 or 4), float32 metres a pixel at the finest level, u32 tile side in pixels (256 or 512),
    u32 n + n bytes the block format ("bc1", "bc3"), u8 1, u32 level count
    per level (finest first): u32 1, i32 b, i32 c, u32 tile side, u32 rows,
                              per row: u32 count, per tile: u32 1, u64 byte offset in the file
    then u32 n + the file's name, 8 bytes, a 16-byte hash (version 4: and a float32), then the tiles:
    per tile: u32 length + a zlib stream holding the tile's BC blocks (tile side x tile side pixels).

At level L a pixel covers `m = metres * 2^L` and a tile `side * m`; `b`, `c` are where the piece starts in tiles
of that level, `b` along DCS x (north) and `c` along z (east), both from DCS's origin. Tile row `i` of the table
lies along x, its column `j` along z; inside a tile pixel rows go along z and columns along x (the same layout as
the land tiles some theatres ship, see `landcolour`). Placed so, the coast of the imagery lies on the coast of the
theatre's surface (checked against the surface's sea triangles).

A set (`4m`, `16m`, `a2_64m`, ...) covers part or all of the theatre; finer sets lie over coarser ones. Folders
named with a season in brackets (`16m(winter)`) are that season's colour; the plain ones are the summer look.
"""

from __future__ import annotations

import re
import struct
import zlib
from pathlib import Path

import numpy as np

from .landcolour import ColourSource

_SEASON = re.compile(r"\(([^)]*)\)\s*$")
_BC = {"bc1": 1, "dxt1": 1, "bc2": 2, "dxt3": 2, "bc3": 3, "dxt5": 3, "bc7": 7}
#: Decoded tiles kept in memory, in bytes.
CACHE_BYTES = 384 * 2**20


def _filler(im: np.ndarray) -> bool:
    """A tile of one black or grey: Kola's clipmaps hold such where there is no picture (a tile of land, snow or sea
    has some grain or some colour)."""
    first = im[0, 0].astype(int)
    return int(first.max() - first.min()) <= 14 and int(np.ptp(im.reshape(-1, 3), axis=0).max()) <= 3


def _filler_part(im: np.ndarray, big: int = 16, small: int = 4) -> np.ndarray | None:
    """Where a tile that also holds picture is filler (H, W), or None: the coarser levels of a clipmap lay a filler
    tile and its neighbours into one. A filler colour is what a whole block of `big` pixels holds without any grain;
    what is that colour is taken in blocks of `small`, so that a dark pixel of the picture stays."""
    h, w = im.shape[:2]
    if h % big or w % big:
        return None

    def blocks(n: int) -> tuple[np.ndarray, np.ndarray]:
        q = im.reshape(h // n, n, w // n, n, 3)
        return q.min((1, 3)).astype(int), q.max((1, 3)).astype(int)

    lo, hi = blocks(big)
    flat = ((hi - lo).max(-1) <= 3) & (np.ptp(lo, axis=-1) <= 14)
    if not flat.any():
        return None
    lo4, hi4 = blocks(small)
    out = np.zeros(lo4.shape[:2], bool)
    for c in np.unique(lo[flat], axis=0):
        out |= (np.abs(lo4 - c).max(-1) <= 3) & (np.abs(hi4 - c).max(-1) <= 3)
    return out.repeat(small, 0).repeat(small, 1)


class ClipFile:
    """One `.clipmap`: its header and tile tables (the tiles are read when asked for)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            data = f.read(1 << 20)
            while True:
                try:
                    self._parse(data)
                    break
                except struct.error:
                    more = f.read(len(data))
                    if not more or len(data) > 256 * 2**20:
                        raise ValueError(f"{self.path.name}: tile table cut short") from None
                    data += more

    def _parse(self, data: bytes) -> None:
        self.version, self.metres, self.side, n = struct.unpack_from("<IfII", data, 0)
        if self.version not in (3, 4) or not 0 < n < 16 or not 16 <= self.side <= 4096 or not self.metres > 0:
            raise ValueError(f"{self.path.name}: not a clipmap this reader knows (version {self.version})")
        self.format = data[16:16 + n].decode("ascii", "replace").lower()
        if self.format not in _BC:
            raise ValueError(f"{self.path.name}: block format {self.format!r} not read")
        o = 16 + n + 1
        count = struct.unpack_from("<I", data, o)[0]
        if not 0 < count <= 16:
            raise ValueError(f"{self.path.name}: {count} levels")
        o += 4
        #: level -> (b, c, offsets (rows, cols) uint64)
        levels: list[tuple[int, int, np.ndarray]] = []
        for _ in range(count):
            _, b, c, side, rows = struct.unpack_from("<IiiII", data, o)
            o += 20
            if side != self.side or not 0 < rows <= 4096:
                raise ValueError(f"{self.path.name}: level table not understood")
            table = []
            for _ in range(rows):
                cols = struct.unpack_from("<I", data, o)[0]
                o += 4
                if o + 12 * cols > len(data):
                    raise struct.error("short")
                rec = np.frombuffer(data, np.dtype([("flag", "<u4"), ("at", "<u8")]), cols, o)
                o += 12 * cols
                table.append(np.where(rec["flag"] != 0, rec["at"], 0).astype(np.uint64))
            if len({len(r) for r in table}) != 1:
                raise ValueError(f"{self.path.name}: ragged tile table")
            levels.append((b, c, np.stack(table)))
        self.levels = levels
        b, c, t = levels[0]
        tile = self.side * self.metres
        self.box = (b * tile, c * tile, (b + t.shape[0]) * tile, (c + t.shape[1]) * tile)

    def metres_at(self, level: int) -> float:
        return self.metres * 2.0**level

    def bounds(self) -> tuple[float, float, float, float]:
        """x0, z0, x1, z1 in DCS metres."""
        return self.box

    def level_for(self, step: float) -> int:
        """The coarsest level whose pixel is no coarser than `step` metres."""
        k = 0
        while k + 1 < len(self.levels) and self.metres_at(k + 1) <= step * 1.001:
            k += 1
        return k

    def tile(self, level: int, i: int, j: int, f=None) -> np.ndarray | None:
        """Tile (i along x, j along z) of `level` as RGB (side, side, 3): array rows along z, columns along x."""
        from PIL import Image

        at = int(self.levels[level][2][i, j])
        if not at:
            return None
        own = f is None
        f = f or open(self.path, "rb")
        try:
            f.seek(at)
            n = struct.unpack("<I", f.read(4))[0]
            raw = zlib.decompress(f.read(n))
        finally:
            if own:
                f.close()
        im = Image.frombytes("RGBA", (self.side, self.side), raw, "bcn", _BC[self.format])
        return np.asarray(im)[..., :3]


def season_of(folder: str) -> str:
    m = _SEASON.search(folder)
    return m.group(1).strip().lower() if m else "summer"


class ClipmapColour(ColourSource):
    """The colour of a theatre's clipmaps: `sample` and `image` as `landcolour.LandColour`."""

    def __init__(self, files: list[ClipFile]):
        if not files:
            raise ValueError("no clipmaps")
        self.files = files
        self._cache: dict = {}
        self._cached = 0
        self._handles: dict = {}

    @classmethod
    def find(cls, terrain: Path, season: str = "Summer", log=None) -> ClipmapColour | None:
        terrain = Path(terrain)
        if not terrain.is_dir():
            return None
        clip = next((d for d in terrain.iterdir() if d.is_dir() and d.name.lower() == "clipmaps"), None)
        colour = next((d for d in clip.iterdir() if d.is_dir() and d.name.lower() == "colortexture"), None) \
            if clip else None
        if colour is None:
            return None
        sets: dict[str, list[Path]] = {}
        for p in sorted(colour.rglob("*.clipmap")):
            sets.setdefault(p.parent.name, []).append(p)
        want = season.lower()
        # a set's season: summer (plain) unless named in brackets; "128(winter)" is the winter of "128m"
        by_base: dict[str, dict[str, list[Path]]] = {}
        for name, paths in sets.items():
            base = re.sub(r"m$", "", _SEASON.sub("", name).strip().lower())
            by_base.setdefault(base, {})[season_of(name)] = paths
        picked = [p for _, seasons in sorted(by_base.items())
                  for p in (seasons.get(want) or seasons.get("summer") or [])]  # other seasons' sets: left out
        if not picked and sets:  # a theatre with no plain set at all: its first season
            picked = sets[sorted(sets)[0]]
        files = []
        for p in picked:
            try:
                files.append(ClipFile(p))
            except (OSError, ValueError, struct.error) as e:
                if log:
                    log(f"clipmap {p.name}: {e}")
        return cls(files) if files else None

    def finest(self) -> float:
        return min(f.metres for f in self.files)

    def close(self) -> None:
        for h in self._handles.values():
            h.close()
        self._handles.clear()
        self._cache.clear()
        self._cached = 0

    def _tile(self, k: int, level: int, i: int, j: int) -> np.ndarray | None:
        key = (k, level, i, j)
        if key not in self._cache:
            cf = self.files[k]
            h = self._handles.get(k)
            if h is None:
                if len(self._handles) > 64:
                    self.close_handles()
                h = self._handles[k] = open(cf.path, "rb")
            try:
                im = cf.tile(level, i, j, h)
            except Exception:  # noqa: BLE001 - a tile not read is a tile not there
                im = None
            if im is not None and _filler(im):
                im = None
            if self._cached > CACHE_BYTES:
                self._cache.clear()
                self._cached = 0
            if im is not None:
                hole = _filler_part(im)
                if hole is not None:
                    im = np.ma.masked_array(im, np.repeat(hole[..., None], 3, 2))
            self._cache[key] = im
            self._cached += 0 if im is None else im.nbytes
        return self._cache[key]

    def close_handles(self) -> None:
        for h in self._handles.values():
            h.close()
        self._handles.clear()

    def order(self, step: float) -> list[tuple[int, int]]:
        """(file, level) to sample from for a pixel of `step` metres: the sharpest first (a level no coarser than
        the step counts as sharp as the step); among equals the level closest to the step (less aliasing), then
        the finer set, which lies over the coarser."""
        out = []
        for k, f in enumerate(self.files):
            lv = f.level_for(step)
            m = f.metres_at(lv)
            out.append((max(m, step), -m, f.metres, k, lv))
        out.sort()
        return [(k, lv) for *_, k, lv in out]

    def sample(self, x: np.ndarray, z: np.ndarray, step: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        x = np.asarray(x, np.float64)
        z = np.asarray(z, np.float64)
        if len(x) > self.CHUNK:
            parts = [self.sample(x[k:k + self.CHUNK], z[k:k + self.CHUNK], step) for k in range(0, len(x), self.CHUNK)]
            return np.concatenate([a for a, _ in parts]), np.concatenate([b for _, b in parts])
        out = np.zeros((len(x), 3), np.uint8)
        got = np.zeros(len(x), bool)
        if not len(x):
            return out, got
        bx0, bx1, bz0, bz1 = x.min(), x.max(), z.min(), z.max()
        for k, lv in self.order(step):
            cf = self.files[k]
            x0, z0, x1, z1 = cf.bounds()
            if x0 > bx1 or x1 <= bx0 or z0 > bz1 or z1 <= bz0:
                continue
            todo = np.flatnonzero(~got)
            if not len(todo):
                break
            sel = todo[(x[todo] >= x0) & (x[todo] < x1) & (z[todo] >= z0) & (z[todo] < z1)]
            if not len(sel):
                continue
            b, c, table = cf.levels[lv]
            m = cf.metres_at(lv)
            u = np.floor(x[sel] / m - b * cf.side).astype(np.int64)
            w = np.floor(z[sel] / m - c * cf.side).astype(np.int64)
            ti = np.clip(u // cf.side, 0, table.shape[0] - 1)
            tj = np.clip(w // cf.side, 0, table.shape[1] - 1)
            keys = ti * table.shape[1] + tj
            uniq, inv = np.unique(keys, return_inverse=True)
            for q, key in enumerate(uniq.tolist()):
                im = self._tile(k, lv, key // table.shape[1], key % table.shape[1])
                if im is None:
                    continue
                s = inv == q
                pts = sel[s]
                px = im[np.clip(w[s] % cf.side, 0, cf.side - 1), np.clip(u[s] % cf.side, 0, cf.side - 1)]
                if isinstance(px, np.ma.MaskedArray):
                    there = ~np.ma.getmaskarray(px)[:, 0]
                    pts, px = pts[there], px.data[there]
                out[pts] = px
                got[pts] = True
        return out, got
