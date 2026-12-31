"""
Builds `.ref` and `.ref.m5` files to the layout real ones have (see heat3d_ext_dcs/terrainmodels.py), so the tests
need no game data: none is kept in this repository. Shapes are made up here (boxes, cards).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

REF_TYPE = "landscape4::lReferenceFile"
M5_TYPE = "lModels5File"


def _s(text: str) -> bytes:
    raw = text.encode()
    return struct.pack("<I", len(raw)) + raw


def _entry(name: str, kind: int, size: int, flags: int, at: int, count: int) -> bytes:
    return struct.pack("<I", 1) + _s(name) + struct.pack("<HHIQIH", kind, size, flags, count, at & 0xFFFFFFFF, at >> 32)


@dataclass
class Rec:
    name: str
    positions: np.ndarray
    triangles: np.ndarray
    shader: str = "VaryHouseLod4.1"
    material: str = "Building"
    props: dict = field(default_factory=dict)
    shadow: bool = False  # a ground shadow quad (occlusion coordinates, no normals)
    uv: np.ndarray | None = None
    #: A newer theatre's record: its number in the materials table (`write_ref`'s `materials`), its four distances
    #: (fades in from, to; has faded out by, begins to).
    number: int | None = None
    fade: tuple[float, float, float, float] = (0.0, 0.0, 1000.0, 900.0)


def box(sx: float, sy: float, sz: float) -> tuple[np.ndarray, np.ndarray]:
    """A box from y 0 up, centred on x and z, wound counter-clockwise seen from outside."""
    x, y, z = sx / 2, sy, sz / 2
    v = np.array([[-x, 0, -z], [x, 0, -z], [x, 0, z], [-x, 0, z], [-x, y, -z], [x, y, -z], [x, y, z], [-x, y, z]],
                 np.float32)
    f = np.array([[0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6], [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2],
                  [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0]], np.uint32)
    return v, f


def card(w: float, h: float, y0: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    v = np.array([[-w / 2, y0, 0], [w / 2, y0, 0], [w / 2, y0 + h, 0], [-w / 2, y0 + h, 0]], np.float32)
    return v, np.array([[0, 1, 2], [0, 2, 3]], np.uint32)


def _props(props: dict) -> bytes:
    return struct.pack("<I", len(props)) + b"".join(_s(k) + struct.pack("<II", 0, 1) + _s(v) for k, v in props.items())


def _fades(d: tuple[float, float, float, float]) -> bytes:
    return struct.pack("<II", 2, 1) + _s("shaderDefine") + _s("") + b"\0" * 12 + struct.pack("<B4d", 1, *d)


def write_ref(path: Path, recs: list[Rec], materials: list[tuple[str, str, dict]] | None = None) -> Path:
    data = bytearray()

    def add(a: np.ndarray) -> tuple[int, int]:
        raw = np.ascontiguousarray(a).tobytes()
        at = len(data)
        data.extend(raw + b"\0" * (16 + (-len(raw) % 16)))
        return at, len(raw)

    body = bytearray()
    for r in recs:
        p = np.asarray(r.positions, "<f4")
        t = np.asarray(r.triangles, "<u4")
        lo, hi = p.min(0), p.max(0)
        body += struct.pack("<I", 11) + _s(r.name) + b"\0" * 16 + struct.pack("<6f", *lo, *hi)
        body += struct.pack("<I", 2) + _s(r.shader) + _s(r.material)
        if r.number is not None:
            body += struct.pack("<II", 0, r.number)
        else:
            body += _props(r.props)
        body += b"\xff\xff\xff\xff"
        if r.shadow:
            streams = [("P", 2, 12, p), ("occlusionTexCoord", 1, 8, np.zeros((len(p), 2), "<f4"))]
        else:
            n = np.tile(np.asarray([0, 1, 0], "<f4"), (len(p), 1))
            uv = np.asarray(r.uv if r.uv is not None else np.zeros((len(p), 2)), "<f4")
            streams = [("P", 2, 12, p), ("N", 2, 12, n), ("UV0", 1, 8, uv)]
        # The indexed set, then the same triangles unindexed (corner by corner), as real files hold them.
        entries = [_entry(name, k, s, 0, *add(a)) for name, k, s, a in streams]
        entries.append(_entry("TRI", 6, 12, 1, *add(t)))
        body += struct.pack("<III", 2, len(p), len(entries)) + b"".join(entries)
        flat = p[t.reshape(-1)]
        body += struct.pack("<III", 2, len(flat), 1) + _entry("P", 2, 12, 0, *add(flat))
        if r.number is not None:
            body += _fades(r.fade)
        body += struct.pack("<I", 0)
    if materials is not None:
        body += struct.pack("<I", len(materials))
        for shader, material, props in materials:
            body += struct.pack("<I", 2) + _s(shader) + _s(material) + _props(props) + b"\xff\xff\xff\xff"
    head = bytearray(struct.pack("<IIQ", 2, 0x30, 0) + b"\0" * 16 + _s(REF_TYPE) + struct.pack("<II", 4, len(recs)))
    head += body
    struct.pack_into("<Q", head, 8, len(head))
    Path(path).write_bytes(bytes(head) + bytes(data))
    return Path(path)


def write_m5(path: Path, models: dict[str, dict[int, list[tuple[float, float, float, float]]]]) -> Path:
    """models: name -> {level: [(fade-in start, fade-in end, fade-out end, fade-out start) per vertex set]}."""
    out = bytearray(struct.pack("<IIQ", 2, 0x30, 0) + b"\0" * 16 + _s(M5_TYPE) + struct.pack("<II", 1, len(models)))
    for name, lods in models.items():
        out += struct.pack("<I", 1) + _s(name) + b"\xff\xff\x7f\x7f" * 6 + struct.pack("<I", len(lods))
        for k, sets in lods.items():
            entry = bytearray(struct.pack("<I", 4) + b"lod%d" % k)
            entry += b"\0" * (45 - len(entry))
            for i, d in enumerate(sets):
                if i:
                    entry += b"\0" * (148 - 32)
                entry += struct.pack("<4d", *d)
            out += entry + b"\0" * 12
    struct.pack_into("<Q", out, 8, len(out))
    Path(path).write_bytes(bytes(out))
    return Path(path)
