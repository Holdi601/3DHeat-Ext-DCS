"""
The ground's own colour where a theatre ships it as square tiles: `vfstextures/LandTextures<Season>.zip`, images
`land_<m>_<i>_<j>.png.dds` of 256 x 256 pixels, `m` the metres a pixel covers (39 and 156), the tile `i` along DCS
x (north) and `j` along z (east), its pixel columns along x and rows along z. Neighbouring tiles share a border of
`BORDER` pixels on each side: tile `i` starts at x = `i * step`, `step` = 252 pixels (9,828 m for the 39 m level),
and its pixel column 2 is there (fitted against the coast at five places from Anapa to Batumi; taking the tiles as
10 km without borders puts the colour 5-10 km off by Batumi).
The finest level found wins; where it has no tile (open sea) the coarser one is used.

Only some theatres ship their colour this way; the others keep it in clipmaps (`clipmap.ClipmapColour`, the same
`sample` / `image`). `find` gives whichever the theatre has, or None (the ground keeps its class colours).
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import numpy as np

_NAME = re.compile(r"land_(\d+)_(-?\d+)_(-?\d+)\.(?:png|tif|dds)(?:\.dds)?$", re.I)
SEASONS = ("Summer", "Spring", "Autumn", "Winter")
BORDER = 2
CHUNK = 4_000_000
#: Ground classes drawn in the land's own colour (the rest - runways, roads, rails, water - keep the class
#: colour, as the game draws them over the land).
NATURAL = ("land", "field", "forest", "rock", "beach", "town", "seabed")


def colour_ground(level, lc: "ColourSource", max_side: int = 4096, quality: int = 85) -> dict | None:
    """Gives the level's natural ground its colour from `lc`: per vertex (COLOR_0) and as one image over the ground's
    box (at most `max_side` pixels a side, JPEG) with texture coordinates. Returns the image as {"image": (bytes,
    mime), "metres_per_pixel", "size": [w, h]} for `glb.write`, or None when no ground is natural."""
    from PIL import Image

    prims = [p for p in level.ground if p.label in NATURAL and len(p.triangles)]
    if not prims:
        return None
    lo = np.min([p.positions.min(0) for p in prims], axis=0)
    hi = np.max([p.positions.max(0) for p in prims], axis=0)
    rgb, step = lc.image(float(lo[0]), float(lo[2]), float(hi[0]) + 1e-3, float(hi[2]) + 1e-3, max_side, holes=True)
    nx, nz = rgb.shape[:2]
    near = _Near(lo, hi)
    empty = []
    for p in prims:
        x = p.positions[:, 0].astype(np.float64)
        z = p.positions[:, 2].astype(np.float64)
        col, got = lc.sample(x, z, step)
        near.add(x[got], z[got], col[got])
        base = np.array([round(c * 255) for c in (p.colour or (0.5, 0.5, 0.5))], np.uint8)
        col[~got] = base
        if not got.all():
            empty.append((col, np.flatnonzero(~got), x[~got], z[~got]))
        p.colours = col
        p.uv = np.stack([(z - lo[2]) / (nz * step), (x - lo[0]) / (nx * step)], 1).astype(np.float32)
        p.image = 0
    # Land the theatre has no picture of (a strip along an edge of Kola and Iraq) takes the colour of the land beside
    # it, not the sea's.
    around = near.filled()
    if around is None:
        rgb = rgb.filled(0)
        rgb[:] = 128
    else:
        for col, k, x, z in empty:
            col[k] = near.at(around, x, z)
        rgb = near.fill(rgb, around)
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgb)).save(buf, "JPEG", quality=quality, optimize=True)
    return {"image": (buf.getvalue(), "image/jpeg"), "metres_per_pixel": step, "size": [int(nz), int(nx)]}


class _Near:
    """The land's mean colour in a coarse grid over the ground's box, its empty cells filled from those beside them."""

    N = 96

    def __init__(self, lo: np.ndarray, hi: np.ndarray):
        self.lo = np.array([lo[0], lo[2]], np.float64)
        self.size = np.maximum(np.array([hi[0] - lo[0], hi[2] - lo[2]], np.float64), 1e-3)
        self.sum = np.zeros((self.N * self.N, 4))

    def cell(self, x: np.ndarray, z: np.ndarray) -> np.ndarray:
        i = np.clip(((x - self.lo[0]) / self.size[0] * self.N).astype(np.int64), 0, self.N - 1)
        j = np.clip(((z - self.lo[1]) / self.size[1] * self.N).astype(np.int64), 0, self.N - 1)
        return i * self.N + j

    def add(self, x: np.ndarray, z: np.ndarray, colour: np.ndarray) -> None:
        cell = self.cell(x, z)
        for c in range(3):
            self.sum[:, c] += np.bincount(cell, colour[:, c], self.N * self.N)
        self.sum[:, 3] += np.bincount(cell, minlength=self.N * self.N)

    def filled(self) -> np.ndarray | None:
        """The grid (N, N, 3), or None where there is no colour at all."""
        s = self.sum.reshape(self.N, self.N, 4)
        have = s[..., 3] > 0
        if not have.any():
            return None
        out = np.where(have[..., None], s[..., :3] / np.maximum(s[..., 3:], 1), 0.0)
        while not have.all():
            total = np.zeros_like(out)
            n = np.zeros((self.N, self.N))
            c, h = np.pad(out, ((1, 1), (1, 1), (0, 0))), np.pad(have, 1).astype(np.float64)
            for di in (0, 1, 2):
                for dj in (0, 1, 2):
                    w = h[di:di + self.N, dj:dj + self.N]
                    total += c[di:di + self.N, dj:dj + self.N] * w[..., None]
                    n += w
            new = ~have & (n > 0)
            out[new] = total[new] / n[new][:, None]
            have = have | new
        return out

    def at(self, grid: np.ndarray, x: np.ndarray, z: np.ndarray) -> np.ndarray:
        return np.rint(grid.reshape(-1, 3)[self.cell(x, z)]).astype(np.uint8)

    @staticmethod
    def fill(rgb: np.ma.MaskedArray, grid: np.ndarray) -> np.ndarray:
        """The picture with its holes in the grid's colours, blended from cell to cell."""
        from PIL import Image

        out, hole = np.asarray(rgb.data), np.ma.getmaskarray(rgb)[..., 0]
        if hole.any():
            soft = Image.fromarray(np.rint(grid).astype(np.uint8)).resize((out.shape[1], out.shape[0]), Image.BILINEAR)
            out[hole] = np.asarray(soft)[hole]
        return out


def find(terrain: Path, season: str = "Summer", log=None) -> "ColourSource | None":
    """The theatre's ground colour: its land tiles, else its clipmaps, else None."""
    lc = LandColour.find(terrain, season)
    if lc is not None:
        return lc
    from .clipmap import ClipmapColour

    return ClipmapColour.find(terrain, season, log=log)


class ColourSource:
    """What `colour_ground` reads: `sample` (per point) and `image` (a box as one picture)."""

    CHUNK = CHUNK

    def finest(self) -> float:
        """The metres a pixel covers at the finest level there is."""
        raise NotImplementedError

    def sample(self, x: np.ndarray, z: np.ndarray, step: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def image(self, x0: float, z0: float, x1: float, z1: float, max_side: int = 4096,
              holes: bool = False) -> tuple[np.ndarray, float]:
        """The colour of the box as an image (rows along x from x0, columns along z from z0: u = (z - z0) / width,
        v = (x - x0) / height), its longest side at most `max_side`; returns (RGB array, metres per pixel). Where there is no colour the sea's
        stands, or with `holes` the array is masked there."""
        step = max(self.finest(), max(x1 - x0, z1 - z0) / max_side)
        nx = max(1, int(np.ceil((x1 - x0) / step)))
        nz = max(1, int(np.ceil((z1 - z0) / step)))
        xs = x0 + (np.arange(nx) + 0.5) * step
        zs = z0 + (np.arange(nz) + 0.5) * step
        gx, gz = np.meshgrid(xs, zs, indexing="ij")
        rgb, got = self.sample(gx.reshape(-1), gz.reshape(-1), step)
        if holes:
            return np.ma.MaskedArray(rgb.reshape(nx, nz, 3), np.repeat(~got, 3).reshape(nx, nz, 3)), step
        rgb[~got] = (40, 70, 95)  # no colour there: open sea
        return rgb.reshape(nx, nz, 3), step


class LandColour(ColourSource):
    def __init__(self, archive: Path):
        self.archive = Path(archive)
        self._zip = zipfile.ZipFile(self.archive)
        #: level (metres per pixel, as named) -> {(i, j): member}
        self.levels: dict[int, dict] = {}
        for n in self._zip.namelist():
            m = _NAME.search(n.rsplit("/", 1)[-1])
            if m:
                self.levels.setdefault(int(m.group(1)), {})[(int(m.group(2)), int(m.group(3)))] = n
        self._cache: dict = {}

    @classmethod
    def find(cls, terrain: Path, season: str = "Summer") -> LandColour | None:
        folder = next((d for d in Path(terrain).iterdir() if d.is_dir() and d.name.lower() == "vfstextures"), None) \
            if Path(terrain).is_dir() else None
        if folder is None:
            return None
        order = [season] + [s for s in SEASONS if s != season]
        files = {f.name.lower(): f for f in folder.iterdir() if f.is_file()}
        for s in order:
            f = files.get(f"landtextures{s.lower()}.zip")
            if f is not None:
                try:
                    lc = cls(f)
                except (OSError, zipfile.BadZipFile):
                    continue
                if lc.levels:
                    return lc
        return None

    @staticmethod
    def pixel(level: int) -> float:
        """The metres a pixel covers: the number the tiles are named with."""
        return float(level)

    @classmethod
    def step(cls, level: int) -> float:
        """How far apart neighbouring tiles start (m)."""
        return cls.pixel(level) * (256 - 2 * BORDER)

    def _tile(self, level: int, key) -> np.ndarray | None:
        ck = (level, key)
        if ck not in self._cache:
            from PIL import Image

            member = self.levels[level].get(key)
            im = None
            if member is not None:
                try:
                    im = np.asarray(Image.open(io.BytesIO(self._zip.read(member))).convert("RGB"))
                except Exception:  # noqa: BLE001 - a tile not read is a tile not there
                    im = None
            if len(self._cache) > 4096:
                self._cache.clear()
            self._cache[ck] = im
        return self._cache[ck]

    def order(self, step: float = 0.0) -> list[int]:
        """Levels to sample from for a pixel of `step` metres: the coarsest no coarser than it, then the finer ones
        (finest first), then the coarser."""
        lv = sorted(self.levels)
        fit = [k for k in lv if self.pixel(k) <= step * 1.01]
        first = fit[-1] if fit else lv[0]
        return [first] + [k for k in lv if k < first] + [k for k in lv if k > first]

    def sample(self, x: np.ndarray, z: np.ndarray, step: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """sRGB colour (n, 3) uint8 at DCS x, z, and whether a tile held each point; `step`: the metres a sample
        stands for (a coarser level is read for a coarse one)."""
        x = np.asarray(x, np.float64)
        z = np.asarray(z, np.float64)
        if len(x) > CHUNK:  # a whole theatre's ground: a piece at a time
            parts = [self.sample(x[k:k + CHUNK], z[k:k + CHUNK], step) for k in range(0, len(x), CHUNK)]
            return np.concatenate([a for a, _ in parts]), np.concatenate([b for _, b in parts])
        out = np.zeros((len(x), 3), np.uint8)
        got = np.zeros(len(x), bool)
        for level in self.order(step):
            size = self.step(level)
            px = self.pixel(level)
            todo = np.flatnonzero(~got)
            if not len(todo):
                break
            ti = np.floor(x[todo] / size).astype(np.int64)
            tj = np.floor(z[todo] / size).astype(np.int64)
            keys = np.stack([ti, tj], 1)
            uniq, inv = np.unique(keys, axis=0, return_inverse=True)
            inv = inv.reshape(-1)
            for k, (i, j) in enumerate(uniq.tolist()):
                im = self._tile(level, (i, j))
                if im is None:
                    continue
                sel = todo[inv == k]
                h, w = im.shape[:2]
                col = np.clip((BORDER + (x[sel] - i * size) / px).astype(np.int64), 0, w - 1)
                row = np.clip((BORDER + (z[sel] - j * size) / px).astype(np.int64), 0, h - 1)
                out[sel] = im[row, col]
                got[sel] = True
        return out, got

    def finest(self) -> float:
        return self.pixel(min(self.levels))
