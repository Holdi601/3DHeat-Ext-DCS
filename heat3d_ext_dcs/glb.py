"""
Just enough binary glTF for a level: one node per part, named by the 3DHeat
contract (`ground:<Level>`, `water:<Level>`), each a mesh of indexed triangle
primitives with float32 POSITION and, where given, a COLOR_0 the viewer's
*Captured colour* shows. No normals: the viewer computes them.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

from .level import Primitive


#: The most a .glb holds: its header gives the file's length in 32 bits.
LIMIT = 2**32 - 1


class TooLarge(ValueError):
    """The parts make a .glb past `LIMIT`."""


def size(parts: list[tuple[str, list[Primitive]]], kinds: list | None = None) -> int:
    """About the size of the .glb `write` makes of `parts` (and instanced `kinds`), in bytes, without making it:
    the binary chunk exactly, the JSON generously (a few hundred bytes an accessor)."""
    blob = sum(k.nbytes() + 64 for k in kinds or [])
    accessors = sum(3 * len(k.shapes) + 2 + 4 for k in kinds or [])
    for _, prims in parts:
        for p in prims:
            if not len(p.triangles):
                continue
            n = len(p.positions)
            arrays = [n * 12, len(p.triangles) * 12]
            if p.colours is not None:
                arrays.append(n * 4)
            elif p.colour is not None:
                arrays.append(n * 12)
            if p.uv is not None:
                arrays.append(n * 8)
            for a in arrays:
                blob += -blob % 4 + a
            accessors += len(arrays)
    return 12 + 8 + 4096 + accessors * 300 + 8 + blob + -blob % 4


def write(path: str | Path, parts: list[tuple[str, list[Primitive]]], generator: str = "heat3d_ext_dcs",
          images: list[tuple[bytes, str]] | None = None, kinds: list | None = None, level: str = "",
          pictures: dict | None = None) -> int:
    """Write the .glb; returns its size in bytes. Raises `TooLarge` before writing anything when
    the parts do not fit one .glb. `images` [(bytes, mime)]: the textures primitives name by index (`image`,
    with `uv`); each becomes a material of its own (base colour texture, clamped at its edges).

    `kinds` (`terrainkinds.Kind`): each a node `<prefix>:<level> <name>` with `EXT_mesh_gpu_instancing` over its
    finest shape (one primitive: POSITION, COLOR_0), its coarser shapes' meshes in `extras.lods`, the distance up
    to which each but the last is drawn in `extras.lodDistances`, its placements as TRANSLATION and ROTATION (and SCALE where a kind has sizes).
    A shape laid with pictures (`pictures`: name -> RGBA uint8) is one primitive per run, each with its picture
    (one with see-through texels a PNG cut out at half alpha and drawn from both sides, others a JPEG)."""
    images = list(images or [])
    pictures = pictures or {}
    pic_bytes = {}
    for name in {key for k in kinds or [] for s in k.shapes if len(s) > 3 for _a, _n, key in s[3]["prims"] if key}:
        if name in pictures:
            pic_bytes[name] = encode_picture(pictures[name])
    images_ground = len(images)
    pic_index = {}
    for name in sorted(pic_bytes):
        pic_index[name] = len(images)
        images.append(pic_bytes[name][:2])
    need = size(parts, kinds) + sum(len(b) + 4 for b, _ in images)
    if need > LIMIT:
        raise TooLarge(f"{need / 2**30:.1f} GiB: past the 4 GiB one .glb can hold")
    blob = bytearray()
    views: list[dict] = []
    accessors: list[dict] = []
    meshes: list[dict] = []
    nodes: list[dict] = []

    def add(array: np.ndarray, target: int, kind: str, component: int, bounds: bool = False) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        raw = np.ascontiguousarray(array).tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), "target": target})
        blob.extend(raw)
        acc = {"bufferView": len(views) - 1, "componentType": component, "count": int(len(array)), "type": kind}
        if bounds:
            acc["min"] = [float(v) for v in array.min(axis=0)]
            acc["max"] = [float(v) for v in array.max(axis=0)]
        accessors.append(acc)
        return len(accessors) - 1

    for name, prims in parts:
        out = []
        for p in prims:
            if not len(p.triangles):
                continue
            pos = p.positions.astype("<f4", copy=False)
            attributes = {"POSITION": add(pos, 34962, "VEC3", 5126, bounds=True)}
            if p.colours is not None:
                rgba = np.empty((len(pos), 4), np.uint8)
                rgba[:, :3] = p.colours
                rgba[:, 3] = 255
                attributes["COLOR_0"] = add(rgba, 34962, "VEC4", 5121)
                accessors[-1]["normalized"] = True
            elif p.colour is not None:
                colour = np.broadcast_to(np.asarray(p.colour, "<f4"), (len(pos), 3))
                attributes["COLOR_0"] = add(colour, 34962, "VEC3", 5126)
            textured = p.uv is not None and p.image is not None and 0 <= p.image < len(images)
            if textured:
                attributes["TEXCOORD_0"] = add(p.uv.astype("<f4", copy=False), 34962, "VEC2", 5126)
            index = p.triangles.astype("<u4", copy=False).reshape(-1)
            prim = {"attributes": attributes, "indices": add(index, 34963, "SCALAR", 5125), "mode": 4}
            if textured:
                prim["material"] = p.image
            if p.label:
                prim["extras"] = {"class": p.label}
            out.append(prim)
        if not out:
            continue
        meshes.append({"name": name, "primitives": out})
        nodes.append({"name": name, "mesh": len(meshes) - 1})

    def plain(array: np.ndarray, kind: str, **extra) -> int:
        """An accessor of float32 instance data: a buffer view without a target, as the extension asks."""
        blob.extend(b"\0" * (-len(blob) % 4))
        raw = np.ascontiguousarray(array, "<f4").tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw)})
        blob.extend(raw)
        accessors.append({"bufferView": len(views) - 1, "componentType": 5126, "count": int(len(array)),
                          "type": kind, **extra})
        return len(accessors) - 1

    def shape(label: str, verts: np.ndarray, faces: np.ndarray, cols: np.ndarray, tex: dict | None = None) -> int:
        verts = np.ascontiguousarray(verts, "<f4")
        faces = np.asarray(faces)
        rgba = np.empty((len(verts), 4), np.uint8)
        rgba[:, :3] = np.clip(np.round(np.asarray(cols, np.float32) * 255), 0, 255)
        rgba[:, 3] = 255
        runs = [r for r in tex["prims"] if r[1]] if tex else [(0, len(faces), None)]
        prims = []
        for f0, n, key in runs:
            sub = faces[f0:f0 + n]
            # Each run its own vertices: a reader expands every primitive's accessors whole.
            used, local = (np.unique(sub, return_inverse=True) if len(runs) > 1
                           else (np.arange(len(verts)), sub.reshape(-1)))
            pv = np.ascontiguousarray(verts[used], "<f4")
            attributes = {"POSITION": add(pv, 34962, "VEC3", 5126, bounds=True),
                          "COLOR_0": add(np.ascontiguousarray(rgba[used]), 34962, "VEC4", 5121)}
            accessors[-1]["normalized"] = True
            short = len(pv) <= 65535
            index = add(np.asarray(local).astype("<u2" if short else "<u4").reshape(-1), 34963, "SCALAR",
                        5123 if short else 5125)
            prim = {"attributes": attributes, "indices": index, "mode": 4}
            if key in pic_index:
                uv = np.ascontiguousarray(tex["uv"][used], "<f4")
                attributes["TEXCOORD_0"] = add(uv, 34962, "VEC2", 5126)
                tiles = bool((uv < -0.001).any() or (uv > 1.001).any())
                prim["material"] = picture_material(key, tiles)
            prims.append(prim)
        meshes.append({"name": label, "primitives": prims})
        return len(meshes) - 1

    materials: list[dict] = []
    material_of: dict = {}

    def picture_material(key: str, tiles: bool) -> int:
        if (key, tiles) not in material_of:
            cut = pic_bytes[key][2]
            m = {"name": key, "pbrMetallicRoughness": {"baseColorTexture": {"index": len(materials_textures)},
                                                       "metallicFactor": 0.0, "roughnessFactor": 1.0}}
            materials_textures.append({"source": pic_index[key], "sampler": 1 if tiles else 0})
            if cut:
                m.update(alphaMode="MASK", alphaCutoff=0.5, doubleSided=True)
            materials.append(m)
            material_of[(key, tiles)] = len(materials) - 1
        return images_ground + material_of[(key, tiles)]

    materials_textures: list[dict] = []

    for k in kinds or []:
        if not k.count or not k.shapes or not len(k.shapes[0][1]):
            continue
        label = f"{k.prefix}:{level} {k.name}" if level else f"{k.prefix}:{k.name}"
        ids = [shape(label if i == 0 else f"{label} {k.labels[i]}", *s) for i, s in enumerate(k.shapes)]
        t = np.asarray(k.translation, np.float32)
        attrs = {"TRANSLATION": plain(t, "VEC3", min=t.min(axis=0).tolist(), max=t.max(axis=0).tolist()),
                 "ROTATION": plain(k.rotation, "VEC4")}
        per = getattr(k, "scale", None)
        if per is not None and len(per) == k.count:
            attrs["SCALE"] = plain(np.repeat(np.asarray(per, np.float32)[:, None], 3, axis=1), "VEC3")
        extras = {"kind": k.name, "family": k.family, "lods": ids[1:], "levels": list(k.labels),
                  "triangles": k.triangles, "count": int(k.count), "height": round(float(k.height), 3),
                  "lodSource": k.distance_source}
        if getattr(k, "stand_in", None):
            extras["standIn"] = k.stand_in
        if k.prefix == "props":
            # Buildings and other objects ask to be drawn with the level's structures (see-through over the heat in
            # 3DHeat's heat views) once the viewer can; it draws instanced kinds solid for now.
            extras["drawAs"] = "structure"
        if len(ids) > 1:
            extras["lodDistances"] = [float(d) for d in k.lod_distances]
        nodes.append({"name": label, "mesh": ids[0],
                      "extensions": {"EXT_mesh_gpu_instancing": {"attributes": attrs}}, "extras": extras})

    doc = {
        "asset": {"version": "2.0", "generator": generator},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
    }
    if any("extensions" in n for n in nodes):
        # Not required: a reader without it still shows each kind's finest shape once, at the origin.
        doc["extensionsUsed"] = ["EXT_mesh_gpu_instancing"]
    if images:
        imgs = []
        for data, mime in images:
            blob.extend(b"\0" * (-len(blob) % 4))
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
            blob.extend(data)
            imgs.append({"bufferView": len(views) - 1, "mimeType": mime})
        doc["images"] = imgs
        doc["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071},
                           {"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
        # The ground's images first, each its own material and texture (a primitive names it by its number); then
        # the models' pictures' textures and materials.
        doc["textures"] = [{"source": k, "sampler": 0} for k in range(images_ground)] + materials_textures
        for m in materials:
            m["pbrMetallicRoughness"]["baseColorTexture"]["index"] += images_ground
        doc["materials"] = [{"name": f"ground colour {k}", "pbrMetallicRoughness": {
            "baseColorTexture": {"index": k}, "baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0.0,
            "roughnessFactor": 1.0}} for k in range(images_ground)] + materials
    doc.update({"accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob)}]})
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    total = 12 + 8 + len(text) + 8 + len(blob)
    with open(path, "wb") as f:
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(text), 0x4E4F534A))
        f.write(text)
        f.write(struct.pack("<II", len(blob), 0x004E4942))
        f.write(blob)
    return total


def encode_picture(img: np.ndarray) -> tuple[bytes, str, bool]:
    """A model's picture as file bytes: a PNG when some of it is see-through (leaves, cards: cut out at half
    alpha), else a JPEG. Returns the bytes, their type and whether it cuts out."""
    import io

    from PIL import Image

    img = np.asarray(img, np.uint8)
    cut = img.ndim == 3 and img.shape[2] == 4 and int(img[:, :, 3].min()) < 128
    buf = io.BytesIO()
    if cut:
        Image.fromarray(img, "RGBA").save(buf, "PNG", optimize=True)
        return buf.getvalue(), "image/png", True
    Image.fromarray(np.ascontiguousarray(img[:, :, :3]), "RGB").save(buf, "JPEG", quality=88)
    return buf.getvalue(), "image/jpeg", False


def read(path: str | Path) -> tuple[dict, bytes]:
    """The JSON document and binary chunk of a .glb (for tests and checks)."""
    data = Path(path).read_bytes()
    magic, _, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        raise ValueError(f"{path} is not a .glb")
    doc, blob, at = None, b"", 12
    while at < length:
        size, kind = struct.unpack_from("<II", data, at)
        chunk = data[at + 8 : at + 8 + size]
        if kind == 0x4E4F534A:
            doc = json.loads(chunk)
        elif kind == 0x004E4942:
            blob = chunk
        at += 8 + size
    if doc is None:
        raise ValueError(f"{path} has no JSON chunk")
    return doc, blob


def accessor(doc: dict, blob: bytes, index: int) -> np.ndarray:
    a = doc["accessors"][index]
    v = doc["bufferViews"][a["bufferView"]]
    dtype = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}[a["componentType"]]
    width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
    arr = np.frombuffer(blob, dtype, count=a["count"] * width, offset=v.get("byteOffset", 0) + a.get("byteOffset", 0))
    return arr.reshape(a["count"], width) if width > 1 else arr
