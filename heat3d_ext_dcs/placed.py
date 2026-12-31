"""
Which of a theatre's placements a level draws when it cannot hold them all (Sinai places 134 million things, 14
million pieces of city fence among them).

Every placement has a weight: how big it looks (`face`: the root of its box's largest face, m, times its own size),
more near an airfield, where a flight is seen from close by (`NEAR`). The heaviest are kept, up to the number asked
for. A tree's weight is also shaken by its place, so a forest too much for the level gets thinner everywhere instead
of ending at a line. The same scene gives the same choice every time.

The scene is gone through node by node (`Scene5`), never held as a whole.
"""

from __future__ import annotations

import re

import numpy as np

from .scene5 import Scene5, placement_scale

#: Metres from an airfield's box, and how much more a placement within them weighs.
NEAR = ((3_000.0, 6.0), (10_000.0, 3.0), (25_000.0, 1.5))
#: Weights are counted in this many steps a doubling, from 2**LOW to 2**HIGH.
_FINE, _LOW, _HIGH = 64, -12, 20
#: A building says more about a place than a tree of its size; a wire or a lamp's glow is all box and no body.
BUILDING, THIN = 2.5, 0.1
_THIN = re.compile(r"(^|_)wires?($|_|\d)|light_source|@light|light_?spot")


def weights(names: list[str], boxes: np.ndarray, building: np.ndarray) -> np.ndarray:
    """Per model, how much one placement of it weighs."""
    w = face(boxes) * np.where(building, BUILDING, 1.0)
    return w * np.where([bool(_THIN.search(n.lower())) for n in names], THIN, 1.0)


def face(boxes: np.ndarray) -> np.ndarray:
    """How big a thing with the box (min x, y, z, max x, y, z) looks (m): the root of its largest face."""
    d = np.sort(np.clip(np.nan_to_num(boxes[:, 3:] - boxes[:, :3], posinf=0, neginf=0), 0, 1e4), axis=1)
    return np.sqrt(d[:, 2] * d[:, 1])


def _shake(p: np.ndarray) -> np.ndarray:
    """A number in (0, 1] from each place, without a pattern on the map."""
    x, z = (np.round(p[:, a] * 8).astype(np.int64).astype(np.uint64) for a in (0, 2))
    with np.errstate(over="ignore"):
        h = x * np.uint64(0x9E3779B97F4A7C15) + z * np.uint64(0xC2B2AE3D27D4EB4F)
        h ^= h >> np.uint64(29)
        h *= np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(32)
    return ((h & np.uint64(0xFFFFFF)).astype(np.float32) + 1) / np.float32(1 << 24)


class Choice:
    """The placements of a scene that weigh the most: `measure`, then `Scene5.instances(pick=choice)`."""

    def __init__(self, scene: Scene5, weight: np.ndarray, tree: np.ndarray,
                 airfields: list[tuple[float, float, float, float]] = (), region=None):
        self.scene = scene
        self.weight = np.asarray(weight, np.float32)  # per model; 0: never drawn
        self.tree = np.asarray(tree, bool)
        self.airfields = list(airfields)
        self.region = region
        self.floor = 0.0
        self.placed = np.zeros(len(self.weight), np.int64)  # per model, over the whole region

    def weights(self, model: np.ndarray, p: np.ndarray, size: np.ndarray) -> np.ndarray:
        w = self.weight[model] * size
        if len(p):
            lo, hi = p.min(0), p.max(0)
            boost = np.ones(len(p), np.float32)
            for x0, z0, x1, z1 in self.airfields:
                far = NEAR[-1][0]
                if hi[0] < x0 - far or lo[0] > x1 + far or hi[2] < z0 - far or lo[2] > z1 + far:
                    continue
                dx = np.maximum(np.maximum(x0 - p[:, 0], p[:, 0] - x1), 0)
                dz = np.maximum(np.maximum(z0 - p[:, 2], p[:, 2] - z1), 0)
                d = np.hypot(dx, dz)
                for r, more in NEAR:
                    np.maximum(boost, np.float32(more), out=boost, where=d <= r)
            w = w * boost
            t = self.tree[model]
            if t.any():
                w[t] *= _shake(p[t])
        if self.region is not None:
            w = np.where(self.region.holds(p[:, 0], p[:, 2]), w, 0)
        return w

    def measure(self, most: int) -> None:
        """Set the least weight that keeps at most `most` placements."""
        count = np.zeros((_HIGH - _LOW) * _FINE + 1, np.int64)
        for model, p, size in self.scene.placements(None if self.region is None else self.region.touches):
            w = self.weights(model, p, size)
            inside = np.ones(len(p), bool) if self.region is None else self.region.holds(p[:, 0], p[:, 2])
            self.placed += np.bincount(model[inside], minlength=len(self.placed))
            w = w[w > 0]
            at = np.floor((np.log2(w) - _LOW) * _FINE)
            count += np.bincount(np.clip(at, 0, len(count) - 1).astype(np.int64), minlength=len(count))
        above = np.cumsum(count[::-1])[::-1]  # placements of a step or a heavier one
        fits = np.flatnonzero(above <= most)
        self.floor = 0.0 if above[0] <= most else float(2.0 ** (_LOW + (fits[0] if len(fits) else len(count)) / _FINE))

    def __call__(self, model: np.ndarray, p: np.ndarray, seed: np.ndarray | None) -> np.ndarray:
        size = np.ones(len(model), np.float32) if seed is None else placement_scale(seed)
        w = self.weights(model, p, size)
        if self.floor <= 0:
            return w > 0
        at = np.floor((np.log2(np.maximum(w, 1e-30)) - _LOW) * _FINE)
        return (w > 0) & (at >= round((np.log2(self.floor) - _LOW) * _FINE))
