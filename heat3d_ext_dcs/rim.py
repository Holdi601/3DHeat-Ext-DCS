"""
The frame round a theatre's land, left out of a level.

Many theatres go on beyond their real ground with a ring of huge triangles (Afghanistan: squares of 19 km that fall from
90 m to 0; Kola and The Channel: slabs of up to 189 km at sea level). In the game haze hides them. In a level they are
bare stray triangles, some far away from the land.

A land triangle belongs to the frame when it is longer than `LONG` and lies where no finer land is, with open space
from there to the edge of the map. A long triangle with fine land all round it (a dry lake) stays.
"""

from __future__ import annotations

import numpy as np

#: A frame's triangles have an edge longer than this (m).
LONG = 10_000.0
#: The cells the land is noted in (m).
CELL = 5_000.0


def longest(p: np.ndarray, tri: np.ndarray) -> np.ndarray:
    """Each triangle's longest edge, seen from above."""
    q = p[tri][:, :, [0, 2]]
    return np.sqrt(((q - q[:, [1, 2, 0]]) ** 2).sum(2).max(1))


class Rim:
    """Says which triangles of a theatre are its frame. `land(tile)` gives a tile's vertices and land triangles. The
    theatre is read through only once a long triangle turns up."""

    def __init__(self, tiles, land):
        self._tiles, self._land = tiles, land
        self._open: np.ndarray | None = None
        self._lo = np.zeros(2)

    def _note(self) -> None:
        cells = [np.zeros((0, 2), np.int64)]
        for t in self._tiles:
            p, tri = self._land(t)
            if len(tri):
                fine = tri[longest(p, tri) <= LONG]
                cells.append(np.unique(np.floor(p[fine].mean(1)[:, [0, 2]] / CELL).astype(np.int64), axis=0))
        c = np.concatenate(cells)
        if not len(c):
            self._open = np.zeros((0, 0), bool)  # nothing but long triangles: they are the land
            return
        self._lo = c.min(0) - 1
        solid = np.zeros(c.max(0) - self._lo + 2, bool)
        solid[tuple((c - self._lo).T)] = True
        out = np.ones_like(solid)
        out[1:-1, 1:-1] = False
        n = 0
        while out.sum() != n:  # the open space grows inwards from the edge until the land stops it
            n = out.sum()
            for a in (out, out.T):
                s = solid if a is out else solid.T
                for b, g in ((a, s), (a[::-1], s[::-1])):
                    for i in range(1, len(b)):
                        b[i] |= b[i - 1] & ~g[i]
        self._open = out

    def _outside(self, xz: np.ndarray) -> np.ndarray:
        if self._open is None:
            self._note()
        if not self._open.size:
            return np.zeros(len(xz), bool)
        c = np.floor(xz / CELL).astype(np.int64) - self._lo
        inside = ((c >= 0) & (c < self._open.shape)).all(1)
        out = ~inside
        out[inside] = self._open[tuple(c[inside].T)]
        return out

    def of(self, p: np.ndarray, tri: np.ndarray, sea: np.ndarray) -> np.ndarray:
        """Which triangles are the frame's."""
        at = np.flatnonzero(~sea)
        at = at[longest(p, tri[at]) > LONG]
        frame = np.zeros(len(tri), bool)
        if len(at):
            q = p[tri[at]][:, :, [0, 2]]
            frame[at] = self._outside(q.mean(1))
        return frame


def of_surface(surface, sea_bit: int) -> Rim:
    def land(tile):
        tri, kinds = surface.ground(tile)
        return surface.positions(tile), tri[(kinds & sea_bit) == 0]
    return Rim(surface.ground_tiles, land)
