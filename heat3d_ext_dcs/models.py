"""
DCS World's unit models as a local 3DHeat model pack: every aircraft, helicopter, ground unit and ship of
`catalog` whose model (`.edm`) is in your install, posed at rest, split into the parts the viewer moves, at the
game's own levels of detail.

- The model of a unit is the `Shape` its Lua names (or the file named like the unit); a `<shape>.lods` file gives
  its levels of detail (one file each, with the distance up to which the game draws it). Within a model, a
  level-of-detail node shows the child whose range holds the distance. The pack keeps the finest level whole, the
  game's next level and its coarsest of `FAR_MIN` to `FAR_MAX` triangles, simplifying only where the game has no
  such level (`plan_levels`).
- Every node's transform is taken with all animation arguments at 0 (the rest pose: wheels down for ground units,
  gear up and canopy closed for aircraft), and a visibility switch shows what it shows at 0 (no muzzle flash, no
  damaged pieces, no rotor blur disc).
- Parts, by the arguments that move them: ground units' turret (argument 0, yaw) and gun (argument 1, pitch), and
  their wheels and tracks (arguments 12-14, or so named); a helicopter's rotors (each node arguments 40, 41 or 37
  turn through a full turn, blades bound to its bones included: the widest `rotor`, the others `rotor.20`,
  `rotor.40`, each with its pivot, spin axis and diameter; stopped blades shown where a model hides them at 0 behind
  a blur disc). The rest is the hull.
- An aircraft's or helicopter's retractable landing gear (arguments 0, 3 and 5) as a part of its own, posed down
  (struts, wheels, opened doors) with a pivot at the top of its box. Pieces that move with the gear legs' own
  joints (shock struts, wheels) leave the hull; the rest (closed doors, folded upper struts) stays in it at rest.
- Collision shells (`ShellNode`) are kept as hit regions under `dm`, with the part they move with.
- A model file that is not an EDM model a version of this reader knows (a protected third-party file, say) is
  skipped and named in the summary. Packed databases (`*.edce`) are never opened.

Positions are metres in the viewer's figure frame, which is DCS's own model frame: x forward, y up, z right.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import time
from pathlib import Path

import numpy as np

from . import edm
from .modelpack import Pack, norm_key, tris

#: Parts by the arguments that turn them, per domain.
TURRET_ARGS = {"ground": (0,), "sea": ()}
GUN_ARGS = {"ground": (1,), "sea": ()}
#: A helicopter's rotors: argument 40 (most main and many tail rotors), 41 (some tail rotors), 37 (the Gazelle's
#: fenestron, and the main rotor of one of its models); a node they turn through a full turn (`ROTOR_TURN`) is one.
ROTOR_ARGS = {"heli": (40, 41, 37)}
ROTOR_TURN = 300.0
WHEEL_ARGS = {"ground": (12, 13, 14)}
#: An aircraft's or helicopter's landing gear: nose, right main, left main; 1 is down.
LANDING_GEAR_ARGS = (0, 3, 5)
#: How far (m) the lowest point of what those arguments move must come down for it to be landing gear.
GEAR_DROP = 0.1
#: Materials and node names that are effects, not the body.
SKIP_MATERIAL = re.compile(r"bano|additive|self_illum|lines|fake_|flame|smoke|halo|shadow|forest", re.I)
#: Material names of effects drawn by arguments the rest pose does not set (wing-tip vapour), and of the inner
#: frame a damaged airframe shows (inside the skin when whole).
SKIP_MATERIAL_NAME = re.compile(r"wisp|vapou?r|condensat|skeleton", re.I)
SKIP_NAME = re.compile(r"flame|fire|smoke|blur|outline|shadow|pilot|_dmg|damage|oblomok|lamp|light|halo|glow|"
                       r"muzzle|tracer|collision|bound|chute", re.I)
#: The same for a person, whose own meshes may be named `pilot`, `parachute` or `helmet_light`.
SKIP_PERSON = re.compile(r"flame|fire|smoke|blur|outline|shadow|oblomok|halo|glow|muzzle|tracer|collision|bound", re.I)
GEAR_NAME = re.compile(r"wheel|koleso|track|gusen|katok|kolesa|tire|tyre", re.I)
NOT_GEAR = re.compile(r"above|over|cover|fender|guard|mudflap|box", re.I)


# ------------------------------------------------------------------------------------------------ transforms

def _quat_matrix(q) -> np.ndarray:
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0],
        [0, 0, 0, 1]])


def _translate(p) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = p
    return m


def _scale(s) -> np.ndarray:
    return np.diag([s[0], s[1], s[2], 1.0])


def _key(keys: list, a: float, quat: bool):
    """A key track's value at argument `a`: linear between the frames around it (quaternions normalised)."""
    if not keys:
        return None
    keys = sorted(keys, key=lambda k: k[0])
    if a <= keys[0][0]:
        return keys[0][1]
    for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
        if f0 <= a <= f1:
            t = 0.0 if f1 == f0 else (a - f0) / (f1 - f0)
            v0, v1 = np.array(v0), np.array(v1)
            if quat and float(np.dot(v0, v1)) < 0:
                v1 = -v1
            v = v0 + (v1 - v0) * t
            return tuple(v / (np.linalg.norm(v) or 1.0)) if quat else tuple(v)
    return keys[-1][1]


def local_matrix(n: edm.Node, args: dict) -> np.ndarray:
    if n.base is not None:
        b = n.base
        pos = np.array(b["position"], np.float64)
        for arg, keys in n.pos:  # position keys move the node from its base position
            v = _key(keys, args.get(arg, 0.0), False)
            if v is not None:
                pos = pos + np.array(v[:3])
        rot = np.eye(4)
        for arg, keys in n.rot:
            v = _key(keys, args.get(arg, 0.0), True)
            if v is not None:
                rot = rot @ _quat_matrix(v)
        # The base is the parts of an affine decomposition (3ds Max's): translation, rotation (quat1), and a scale
        # along axes turned by quat2 (U K U^T), which is no rotation of its own: a uniformly scaled T-80B barrel with
        # a quat2 pointed sideways when quat2 was applied as one.
        u = _quat_matrix(b["quat2"])
        m = b["matrix"] @ _translate(pos) @ _quat_matrix(b["quat1"]) @ rot @ u @ _scale(b["scale"]) @ u.T
        # Scale keys scale the node on top of its base scale, along their own axes (V K V^T), as position keys move it
        # from its base position: the Otokar Cobra's suspension parts have a base scale of 0.015 and keys of 1 at
        # rest, and a Snakeye's fins 0.006 and 1. Taken for the scale itself (0.11.0) they blew those parts up 66 and
        # 166 times (a 253 m Cobra, a 77 m bomb).
        for (arg, keys), (_arg, turns) in zip(n.scale, n.scale_axes or [(None, [])] * len(n.scale)):
            v = _key(keys, args.get(arg, 0.0), False)
            if v is None:
                continue
            q = _key(turns, args.get(arg, 0.0), True)
            w = _quat_matrix(q) if q is not None else np.eye(4)
            m = m @ w @ _scale(v[:3]) @ w.T
        return m
    if n.matrix is not None:
        return n.matrix
    return np.eye(4)


def world_matrices(e: edm.Edm, args: dict) -> list[np.ndarray]:
    out: list[np.ndarray | None] = [None] * len(e.nodes)

    def get(i: int) -> np.ndarray:
        if out[i] is not None:
            return out[i]
        chain = []
        j = i
        while 0 <= j < len(e.nodes) and out[j] is None and j not in chain:
            chain.append(j)
            p = e.nodes[j].parent
            j = p if p != j else -1
        base = out[j] if 0 <= j < len(e.nodes) and out[j] is not None else np.eye(4)
        for k in reversed(chain):
            base = base @ local_matrix(e.nodes[k], args)
            out[k] = base
        return out[i]

    for i in range(len(e.nodes)):
        get(i)
    return out  # type: ignore[return-value]


def visible_nodes(e: edm.Edm, args: dict, dist: float = 0.0) -> np.ndarray:
    """Whether each node shows at the arguments, seen from `dist` metres: every visibility switch above it on, and
    under every level-of-detail node the child whose range holds `dist` (nearer than all of them: the finest)."""
    vis = np.ones(len(e.nodes), bool)
    for i, n in enumerate(e.nodes):
        if n.vis:
            on = True
            for arg, ranges in n.vis:
                a = args.get(arg, 0.0)
                if not any(s <= a < t for s, t in ranges):
                    on = False
            vis[i] = on
        if n.lods and n.children:
            kids = sorted(n.children)[: len(n.lods)]
            ranges = n.lods[: len(kids)]
            nearest = min(range(len(kids)), key=lambda k: ranges[k][0])
            before = dist < ranges[nearest][0]
            for k, c in enumerate(kids):
                near, far = ranges[k]
                if not (near <= dist < far or (before and k == nearest)):
                    vis[c] = False
    out = vis.copy()
    for i in range(len(e.nodes)):  # parents come before children in the file; follow the chain anyway
        j, seen = e.nodes[i].parent, 0
        while 0 <= j < len(e.nodes) and seen < 512:
            if not vis[j]:
                out[i] = False
                break
            j, seen = e.nodes[j].parent, seen + 1
    return out


def uv_of(m: edm.Mesh) -> np.ndarray | None:
    """A mesh's first texture coordinates (u, v; v 0 at the top of the image, as glTF has it), or None."""
    vf = m.material.vertex_format if m.material is not None else []
    if len(vf) < 5 or vf[4] < 2:
        return None
    off = int(sum(vf[:4]))
    if m.positions.shape[1] < off + 2:
        return None
    return m.positions[:, off:off + 2]


def _moving_ancestor(e: edm.Edm, i: int, args: tuple) -> int:
    """The nearest node at or above `i` turned by one of `args`, or -1."""
    seen = 0
    while 0 <= i < len(e.nodes) and seen < 512:
        n = e.nodes[i]
        if any(a in args for a, _ in n.rot):
            return i
        i, seen = n.parent, seen + 1
    return -1


def _turn(keys: list) -> float:
    """How far (degrees) a rotation track turns from its first key to its last."""
    total = 0.0
    keys = sorted(keys, key=lambda k: k[0])
    for (_f0, q0), (_f1, q1) in zip(keys, keys[1:]):
        a, b = np.asarray(q0, np.float64), np.asarray(q1, np.float64)
        d = abs(float(np.dot(a / (np.linalg.norm(a) or 1.0), b / (np.linalg.norm(b) or 1.0))))
        total += 2 * math.degrees(math.acos(min(1.0, d)))
    return total


def _spinner(e: edm.Edm, i: int, args: tuple) -> int:
    """The nearest node at or above `i` that one of `args` turns through a full turn (a rotor), or -1."""
    seen = 0
    while 0 <= i < len(e.nodes) and seen < 512:
        n = e.nodes[i]
        if any(a in args and _turn(k) >= ROTOR_TURN for a, k in n.rot):
            return i
        i, seen = n.parent, seen + 1
    return -1


def spin_axis(e: edm.Edm, i: int, world: list, args: tuple) -> np.ndarray:
    """The axis (figure frame, unit, pointing up or else forward or right) node `i`'s rotor track turns it about."""
    n = e.nodes[i]
    axis = np.array([0.0, 1.0, 0.0])
    best = 0.0
    for a, keys in n.rot:
        if a not in args:
            continue
        for _f, q in keys:
            q = np.asarray(q, np.float64)
            q = q / (np.linalg.norm(q) or 1.0)
            s = float(np.linalg.norm(q[:3]))
            if s > best:  # the key turned furthest gives the clearest axis
                best, axis = s, q[:3] / s
    if n.base is not None:
        b = n.base
        frame = (world[n.parent] if 0 <= n.parent < len(world) else np.eye(4)) @ b["matrix"] @ _quat_matrix(b["quat1"])
    else:
        frame = world[i]
    v = frame[:3, :3] @ axis
    v = v / (np.linalg.norm(v) or 1.0)
    for k in (1, 0, 2):
        if abs(v[k]) > 1e-6:
            return -v if v[k] < 0 else v
    return v


def _gear_named(*names: str) -> bool:
    """A mesh, its node or that node's parent named as running gear ("track_L", "wheel_3"), not "above_tracks"."""
    return any(GEAR_NAME.search(n or "") and not NOT_GEAR.search(n or "") for n in names)


# ------------------------------------------------------------------------------------------------ assembly

def _animated_by(n: edm.Node) -> set:
    """The arguments that move a node: tracks whose keys differ (some files key arguments to one value)."""
    out = set()
    for tracks in (n.pos, n.rot, n.scale):
        for a, keys in tracks:
            if a not in out and len(keys) > 1:
                first = np.asarray(keys[0][1], np.float64)
                if any(float(np.abs(np.asarray(v, np.float64) - first).max()) > 1e-5 for _f, v in keys[1:]):
                    out.add(a)
    return out


def landing_gear(e: edm.Edm, dist: float = 0.0) -> dict | None:
    """For a model whose nodes the landing-gear arguments move: per node, the gear node it hangs from (`root`: the
    highest node above it those arguments move or switch, -1 for none) and whether it leaves the hull (`leg`: a joint
    of another argument between it and a gear node: shock struts, wheels); with the gear-down pose's matrices and
    visibility. None for a model without one."""
    g = set(LANDING_GEAR_ARGS)
    nodes = e.nodes
    count = len(nodes)
    anims = [_animated_by(n) for n in nodes]
    if not any(a & g for a in anims):
        return None
    root = np.full(count, -1, np.int64)
    leg = np.zeros(count, bool)
    for i in range(count):
        j, seen, other = i, 0, False
        while 0 <= j < count and seen < 512:
            if anims[j] & g or any(a in g for a, _ in nodes[j].vis):
                root[i] = j
            if anims[j] & g and other:
                leg[i] = True
            if anims[j] - g:
                other = True
            j, seen = nodes[j].parent, seen + 1
    down = {a: 1.0 for a in LANDING_GEAR_ARGS}
    # Switches above the gear that hide it at 0 and show it at 1 (some models' "gear fitted" arguments) are on.
    for i in range(count):
        if not anims[i] & g:
            continue
        j, seen = nodes[i].parent, 0
        while 0 <= j < count and seen < 512:
            for a, ranges in nodes[j].vis:
                if a not in g and any(s <= 1.0 < t for s, t in ranges) and not any(s <= 0.0 < t for s, t in ranges):
                    down[a] = 1.0
            j, seen = nodes[j].parent, seen + 1
    return {"root": root, "leg": leg, "world": world_matrices(e, down), "vis": visible_nodes(e, down, dist)}


def _rotors(e: edm.Edm, parts: dict, world: list, args: tuple, pivot_nodes: dict) -> dict:
    """Gathers the pieces `assemble` put under `rotor@<node>` into rotors: nodes on one axis line (a rotor head and
    the swashplate turning with it) are one rotor; the widest is `rotor` (the main rotor; of a coaxial or tandem pair
    the wider or first), the others `rotor.20`, `rotor.40` (`ROTOR_STEP`), each with its pivot node in `pivot_nodes`.
    Returns {part: {"axis", "diameter"}}."""
    from .modelpack import ROTOR_STEP

    keys = [k for k in parts if k.startswith("rotor@") and parts[k]]
    groups: list[dict] = []
    for k in sorted(keys, key=lambda k: int(k[6:])):
        i = int(k[6:])
        at = world[i][:3, 3]
        ax = spin_axis(e, i, world, args)
        for g in groups:
            off = at - g["at"]
            if abs(float(np.dot(ax, g["axis"]))) > 0.98 and float(np.linalg.norm(off - np.dot(off, g["axis"]) * g["axis"])) < 0.3:
                g["items"] += parts[k]
                break
        else:
            groups.append({"node": i, "at": at, "axis": ax, "items": list(parts[k])})
    for k in keys:
        del parts[k]
    for k in [k for k in parts if k.startswith("rotor@")]:
        del parts[k]
    for g in groups:
        v = np.concatenate([np.asarray(x[0])[:, :3] for x in g["items"]])
        off = v - g["at"]
        radial = off - np.outer(off @ g["axis"], g["axis"])
        g["diameter"] = 2 * float(np.sqrt((radial ** 2).sum(1)).max()) if len(v) else 0.0
    groups.sort(key=lambda g: -g["diameter"])
    spins = {}
    for n, g in enumerate(groups):
        name = "rotor" if n == 0 else f"rotor.{n * ROTOR_STEP}"
        parts[name] = g["items"]
        pivot_nodes[name] = g["node"]
        spins[name] = {"axis": [round(float(x), 4) for x in g["axis"]], "diameter": round(g["diameter"], 3)}
    return spins


def _rotors_stopped(e: edm.Edm, args: tuple) -> dict:
    """Rotor arguments whose blades some models show only below 0 (the rotor stopped; from 0 up a blur disc turns
    instead, AH-64 and AH-1): {argument: just under 0} for those, so their switches show the blades."""
    out = {}
    for n in e.nodes:
        for a, ranges in n.vis:
            if a in args and any(s <= -1e-3 < t for s, t in ranges) and not any(s <= 0.0 < t for s, t in ranges):
                out[a] = -1e-3
    return out


def lod_steps(e: edm.Edm) -> list[float]:
    """The distances (m) where a level-of-detail node inside the model changes child, nearest first."""
    out = set()
    for n in e.nodes:
        if n.lods and n.children:
            out.update(round(float(near), 3) for near, _far in n.lods[: len(n.children)] if near > 0)
    return sorted(out)


def skinned(e: edm.Edm, m: edm.Mesh, world: list[np.ndarray]) -> np.ndarray | None:
    """A skinned mesh's vertices moved by its bones (at the arguments `world` was made with); None where it names no
    bones or carries no weights. The first of a skin's nodes is the mesh's own, the bone numbers count from the
    second. At rest this gives the file's own positions back."""
    vf = m.material.vertex_format if m.material is not None else []
    off = int(sum(vf[:21]))  # the weights are the vertex format's item 21; the four bone numbers are the bytes of w
    if len(vf) < 22 or vf[21] < 1 or len(m.bones) < 2 or m.positions.shape[1] < off + vf[21]:
        return None
    if any(not 0 <= b < len(e.nodes) for b in m.bones):
        return None
    k = min(int(vf[21]), 4)
    idx = np.ascontiguousarray(m.positions[:, 3]).astype("<f4").view(np.uint8).reshape(-1, 4)[:, :k]
    wt = m.positions[:, off:off + k].astype(np.float64)
    total = wt.sum(1, keepdims=True)
    if (total < 1e-6).any():
        return None
    eye = np.eye(4)
    mats = np.array([world[b] @ (e.nodes[b].bind if e.nodes[b].bind is not None else eye) for b in m.bones[1:]])
    p = np.c_[m.positions[:, :3].astype(np.float64), np.ones(len(m.positions))]
    q = np.einsum("vkij,vj->vki", mats[np.minimum(idx, len(mats) - 1)], p)
    return ((q * wt[:, :, None]).sum(1) / total)[:, :3]


def assemble(e: edm.Edm, domain: str, cls: str = "", dist: float = 0.0, pose: dict | None = None) -> dict:
    """The model at rest as {part: (verts, faces)} plus `pivots` and `dm`, in the figure frame, as the game draws it
    from `dist` metres (which child of each level-of-detail node shows). An aircraft's retractable landing gear is
    the `gear` part, posed down, with its pivot in `pivots["gear"]`."""
    skip_name = SKIP_PERSON if domain == "person" else SKIP_NAME
    args: dict = dict(pose or {})  # `pose`: arguments a unit is drawn at other than 0 (the ejected pilot's canopy open)
    world = world_matrices(e, args)
    heli = domain == "air" and cls.startswith("heli")
    vis = visible_nodes(e, {**args, **(_rotors_stopped(e, ROTOR_ARGS["heli"]) if heli else {})}, dist)
    lg = landing_gear(e, dist) if domain == "air" else None
    # Per gear node: its pieces down, its pieces at rest ((verts, faces, leaves the hull)), and the lowest point of
    # its pieces down and at rest (only pieces shown at rest count there).
    gear_nodes: dict[int, dict] = {}
    heli = domain == "air" and cls.startswith("heli")
    turret_args = TURRET_ARGS.get(domain, ())
    gun_args = GUN_ARGS.get(domain, ())
    rotor_args = ROTOR_ARGS["heli"] if heli else ()
    wheel_args = WHEEL_ARGS.get(domain, ())
    parts: dict[str, list] = {"hull": [], "gear": [], "turret": [], "gun": [], "rotor": []}
    pivot_nodes: dict[str, int] = {}

    def part_of(node: int, name: str) -> str:
        if rotor_args:
            r = _spinner(e, node, rotor_args)
            if r >= 0:
                return f"rotor@{r}"
        if gun_args:
            g = _moving_ancestor(e, node, gun_args)
            if g >= 0 and _moving_ancestor(e, g, turret_args) >= 0:
                pivot_nodes.setdefault("gun", g)
                pivot_nodes.setdefault("turret", _moving_ancestor(e, g, turret_args))
                return "gun"
        if turret_args:
            t = _moving_ancestor(e, node, turret_args)
            if t >= 0:
                pivot_nodes.setdefault("turret", t)
                return "turret"
        if wheel_args and _moving_ancestor(e, node, wheel_args) >= 0:
            return "gear"
        parent = e.nodes[node].parent
        if domain == "ground" and _gear_named(name, e.nodes[node].name, e.nodes[parent].name if parent >= 0 else ""):
            return "gear"
        return "hull"

    mat_index = {id(mt): k for k, mt in enumerate(e.materials)}
    corner_uv: list[np.ndarray] = []
    corner_mat: list[np.ndarray] = []
    nface = 0

    def faces(sub: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The vertices `sub` (triangles, with their face ids in a fourth column) uses, and the triangles on them."""
        used, inv = np.unique(sub[:, :3], return_inverse=True)
        return used, np.c_[inv.reshape(-1, 3), sub[:, 3]]

    for m in e.meshes.get("RENDER_NODES", []) + e.meshes.get("SKIN_NODES", []):
        if m is None or not len(m.indices) or m.positions.shape[1] < 3:
            continue
        if m.material is not None and (SKIP_MATERIAL.search(m.material.material) or m.material.blending == 3):
            if "glass" not in m.material.material:
                continue
        if m.material is not None and SKIP_MATERIAL_NAME.search(m.material.name or ""):
            continue
        if skip_name.search(m.name or ""):
            continue
        if m.type == "model::SkinNode" and m.bones:
            bones = [b for b in m.bones if 0 <= b < len(e.nodes)]
            own = bones[0] if bones else -1
            if own >= 0 and not vis[own] and m.name and e.nodes[own].name == m.name:
                # The mesh's own node hidden at rest: the Stinger gunner's other heads (one of five shows).
                continue
            if bones and not vis[bones].any():
                # A skinned mesh all of whose bones the game hides at rest (a visibility switch above them is off at
                # its argument's rest value): the F-100D's deployed drag chute and its wheel chocks.
                continue
        pos = m.positions[:, :3].astype(np.float64)
        tri = m.indices[: len(m.indices) - len(m.indices) % 3].reshape(-1, 3)
        if m.type == "model::SkinNode":
            vnode = np.full(len(pos), -1, np.int64)
            if args:  # at rest the file's positions are already where the bones put them
                moved = skinned(e, m, world)
                pos = moved if moved is not None else pos
        elif len(m.parents) > 1:
            # A render node split over several nodes: each vertex's fourth component picks its node.
            table = np.array([p[0] for p in m.parents], np.int64)
            w = np.clip(np.rint(m.positions[:, 3]).astype(np.int64), 0, len(table) - 1)
            vnode = table[w]
        else:
            vnode = np.full(len(pos), m.parents[0][0] if m.parents else -1, np.int64)
        vnode[(vnode < 0) | (vnode >= len(e.nodes))] = -1
        placed = pos.copy()
        placed_down = pos.copy() if lg is not None else None
        for node in np.unique(vnode):
            if node >= 0:
                sel = vnode == node
                mat = world[node]
                placed[sel] = pos[sel] @ mat[:3, :3].T + mat[:3, 3]
                if placed_down is not None:
                    mat = lg["world"][node]
                    placed_down[sel] = pos[sel] @ mat[:3, :3].T + mat[:3, 3]
        if lg is not None and len(m.parents) > 1:
            # A piece stretched between the hull and a gear leg (a rubber boot, a hose: a render node split over both)
            # goes with the gear, so its gear end comes down with the leg: each such triangle starts at a gear corner
            # (turned round, its winding kept).
            tri = tri.copy()
            vroot = np.where(vnode >= 0, lg["root"][np.maximum(vnode, 0)], -1)
            tr = vroot[tri]
            for _ in range(2):
                turn = (tr[:, 0] < 0) & ((tr[:, 1] >= 0) | (tr[:, 2] >= 0))
                if not turn.any():
                    break
                tri[turn] = tri[turn][:, [1, 2, 0]]
                tr[turn] = tr[turn][:, [1, 2, 0]]
        # Each triangle's corners' texture coordinates and its material, by face id (a fourth column of the faces).
        uv = uv_of(m)
        corner_uv.append(uv[tri].astype(np.float32) if uv is not None else np.zeros((len(tri), 3, 2), np.float32))
        corner_mat.append(np.full(len(tri), mat_index.get(id(m.material), -1), np.int32))
        tri = np.c_[tri, np.arange(nface, nface + len(tri), dtype=np.int64)]
        nface += len(tri)
        tnode = vnode[tri[:, 0]]
        for node in np.unique(tnode):
            if node >= 0 and skip_name.search(e.nodes[node].name or ""):
                continue
            root = int(lg["root"][node]) if lg is not None and node >= 0 else -1
            if root >= 0 and part_of(int(node), m.name) == "hull":
                gn = gear_nodes.setdefault(root, {"down": [], "rest": [], "low": [np.inf, np.inf]})
                leg = bool(lg["leg"][node])
                sub = tri[tnode == node]
                sub = sub[lg["vis"][np.maximum(vnode[sub[:, :3]], 0)].all(1)] if lg["vis"][node] else sub[:0]
                if len(sub):
                    used, fc = faces(sub)
                    shown = bool(vis[node])
                    # A piece the hull keeps that the gear leaves where it was (a door shut again) would draw twice.
                    if leg or not shown or float(np.abs(placed_down[used] - placed[used]).max()) >= 1e-3:
                        gn["down"].append((placed_down[used], fc))
                        gn["low"][0] = min(gn["low"][0], float(placed_down[used, 1].min()))
                        if shown:
                            gn["low"][1] = min(gn["low"][1], float(placed[used, 1].min()))
                sub = tri[tnode == node]
                sub = sub[vis[np.maximum(vnode[sub[:, :3]], 0)].all(1)] if vis[node] else sub[:0]
                if len(sub):
                    used, fc = faces(sub)
                    gn["rest"].append((placed[used], fc, leg))
                continue
            if node >= 0 and not vis[node]:
                continue
            sub = tri[tnode == node]
            if node >= 0:
                ok = vis[np.maximum(vnode[sub[:, :3]], 0)].all(1)
                sub = sub[ok]
            if not len(sub):
                continue
            used, fc = faces(sub)
            if node >= 0:
                part = part_of(int(node), m.name)
            elif domain == "ground" and _gear_named(m.name):
                part = "gear"
            elif m.bones and 0 <= m.bones[0] < len(e.nodes):
                part = part_of(int(m.bones[0]), m.name)  # a skinned mesh moves with its bones' part (rotor blades)
            else:
                part = "hull"
            parts.setdefault(part, []).append((placed[used], fc))
    for gn in gear_nodes.values():
        # A gear node whose pieces come down (or only show with the gear down) is landing gear; the others (things
        # some models also key to these arguments) stay in the hull at rest.
        is_gear = bool(gn["down"]) and gn["low"][0] <= gn["low"][1] - GEAR_DROP
        parts["gear"] += gn["down"] if is_gear else []
        parts["hull"] += [(v, f) for v, f, leg in gn["rest"] if not (is_gear and leg)]
    spins = _rotors(e, parts, world, rotor_args, pivot_nodes) if rotor_args else {}
    out = {}
    for p, items in parts.items():
        if items:
            from .modelpack import merge
            out[p] = merge(items)
    if "gear" in out and lg is not None:
        lo, hi = out["gear"][0].min(0), out["gear"][0].max(0)
    pivots = {}
    for p, i in pivot_nodes.items():
        if p in out:
            pivots[p] = [round(float(x), 4) for x in world[i][:3, 3]]
    if spins:
        pivots["spin"] = {p: x for p, x in spins.items() if p in out}
    if "gear" in out and lg is not None:
        pivots["gear"] = [round(float((lo[0] + hi[0]) / 2), 4), round(float(hi[1]), 4), round(float((lo[2] + hi[2]) / 2), 4)]
    dm = []
    for m in e.meshes.get("SHELL_NODES", []):
        if m is None or not len(m.indices) or m.positions.shape[1] < 3:
            continue
        node = m.parents[0][0] if m.parents else -1
        mat = world[node] if 0 <= node < len(e.nodes) else np.eye(4)
        v = m.positions[:, :3].astype(np.float64) @ mat[:3, :3].T + mat[:3, 3]
        f = m.indices[: len(m.indices) - len(m.indices) % 3].reshape(-1, 3)
        if not len(f) or int(f.max()) >= len(v):
            continue
        part = part_of(node, m.name) if 0 <= node < len(e.nodes) else "hull"
        dm.append((m.name or f"shell{len(dm)}", v, f, {"part": part, "group": "shell"}))
    corners = {"uv": np.concatenate(corner_uv) if corner_uv else np.zeros((0, 3, 2), np.float32),
               "mat": np.concatenate(corner_mat) if corner_mat else np.zeros(0, np.int32)}
    return {"parts": out, "pivots": pivots, "dm": dm, "corners": corners}


# ------------------------------------------------------------------------------------------------ files

def shape_index(roots: list[Path]) -> dict[str, Path]:
    """Lower-case model name (no extension) -> its `.edm` or `.lods` file, the first root's first."""
    out: dict[str, Path] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, files in _walk(root):
            if "shapes" not in dirpath.lower().replace("\\", "/"):
                continue
            for f in files:
                low = f.lower()
                if low.endswith((".edm", ".lods")):
                    stem = low.rsplit(".", 1)[0]
                    key = stem + (".lods" if low.endswith(".lods") else "")
                    out.setdefault(key, Path(dirpath) / f)
    return out


_LODS_RX = re.compile(r'\{\s*"([^"]+)"\s*,\s*([-+0-9.eE]+)\s*\}')


def chain(shape: str, index: dict[str, Path]) -> list[tuple[Path, float | None]]:
    """A unit's model files, finest first, with the distance (m) up to which the game draws each: the levels its
    `<shape>.lods` lists (those found), else the `.edm` itself (distance None)."""
    s = shape.lower().strip().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    s = s[:-4] if s.endswith(".edm") else s
    lods = index.get(s + ".lods")
    out: list[tuple[Path, float | None]] = []
    if lods is not None:
        try:
            text = lods.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        for given, far in _LODS_RX.findall(text):
            base = given.replace("\\", "/").rsplit("/", 1)[-1]
            name = base.lower()
            name = name[:-4] if name.endswith(".edm") else name
            p = index.get(name) or (lods.parent / base if (lods.parent / base).is_file() else None)
            if p is not None and all(p != q for q, _ in out):
                try:
                    out.append((p, float(far)))
                except ValueError:
                    out.append((p, None))
    if not out and index.get(s) is not None:
        out.append((index[s], None))
    return out


#: Files beside a model that are no unit's model: collision and debris shapes, coarser levels, parts, wrecks.
_NOT_A_MODEL = re.compile(r"collision|oblomok|destr|wreck|crush|_lod0?[1-9]$|-lod[1-9]$|_l0[1-9]$|-tail$|_tail$|fonar|"
                          r"_p_?\d+$|-wing-|_wing_|_rotor$|-rotor$|_d$|\.ship_wake")
_SUFFIX = re.compile(r"(_lod0+|-lod0+|_l0+)$")


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def shape_by_name(uid: str, index: dict[str, Path]) -> list[tuple[Path, float | None]]:
    """The model files of a unit no table names a model for (a core unit, `gear.core_units`), by its type name: the
    model whose file name is the type name without its punctuation (`Leopard1A3` -> `leopard-1a3`, `Mi-8MT` ->
    `MI-8MT_lod0`), else the longest file name that starts the type name at a word's end, where it has a digit
    (`F-15C` -> `f-15`, `MiG-29S` -> `mig-29`, `ZSU-23-4 Shilka` -> `zsu-23-4`; never `M1097` -> `m-109`). []: none."""
    want = _alnum(uid)
    if not want:
        return []
    stems: dict[str, str] = {}
    for k in index:
        name = k[:-5] if k.endswith(".lods") else k
        if _NOT_A_MODEL.search(name):
            continue
        a = _alnum(_SUFFIX.sub("", name))
        # A `.lods` before a lone `.edm` of the same name.
        if a and (a not in stems or k.endswith(".lods")):
            stems[a] = name
    if want in stems:
        return chain(stems[want], index)
    low = uid.lower()
    best = ""
    for a in stems:
        if len(a) < 3 or len(a) <= len(best) or not want.startswith(a) or not re.search(r"\d", a):
            continue
        tail = want[len(a):]
        # The type name's next character continues the number: another vehicle (M1097 is no M109).
        if a[-1].isdigit() and tail[:1].isdigit():
            continue
        if len(tail) > 3:
            # A longer rest only after a word's end ("ZSU-23-4 Shilka").
            seen = 0
            for i, ch in enumerate(low):
                if ch.isalnum():
                    seen += 1
                    if seen == len(a):
                        nxt = low[i + 1:i + 2]
                        break
            else:
                nxt = ""
            if nxt.isalnum():
                continue
        best = a
    return chain(stems[best], index) if best else []


def resolve(shape: str, index: dict[str, Path]) -> Path | None:
    """A unit's nearest model file: the first level of its `.lods`, else the `.edm` itself."""
    c = chain(shape, index)
    return c[0][0] if c else None


#: A coarser level is taken from the game only with at least this many triangles (fewer: a generic stand-in box, as
#: the `ld_tec` many vehicles end their chain with); the pack makes one by simplifying where the game has none.
FAR_MIN = 600
#: An ejected crew's full level at most (the F-104G's seat has 624,098 triangles).
CREW_MAX = 40000
#: The far level (lod2, drawn for every distant unit, thousands at once): at most this many triangles.
FAR_MAX = 8000
#: The coarse level (lod1) the pack makes where the game's next level is far too coarse or missing: triangles.
COARSE = {"ground": 12000, "air": 12000, "heli": 12000, "sea": 30000}


def plan_levels(forward, backward, tris_of, coarse: int = 12000) -> list:
    """Which of the game's levels the pack keeps, as [(level, simplify to or None)] for lod0, lod1, lod2. `forward`
    gives the levels finest first and `backward` the same levels coarsest first (both read lazily, the same object
    for the same level).

    - lod0: the finest level with triangles, whole.
    - lod1: the game's next level (fewer triangles, at least `FAR_MIN`), whole, unless it is far too coarse to stand
      in for lod0 (under both `coarse` and an eighth of lod0: a model drawn whole to 15 km, then a 2,600-triangle
      far level); then lod0 simplified to `coarse` (a third of it for a small model).
    - lod2: the game's coarsest level with at least `FAR_MIN` triangles, whole when it has at most `FAR_MAX`, else
      simplified to `FAR_MAX`; never more than lod1."""
    fw = iter(forward)
    lod0 = next((lv for lv in fw if tris_of(lv)), None)
    if lod0 is None:
        return []
    t0 = tris_of(lod0)
    lod1 = None
    for lv in fw:
        t = tris_of(lv)
        if FAR_MIN <= t < t0:
            if t >= min(coarse, t0 / 8):
                lod1 = (lv, None)
            break
    if lod1 is None:
        want = max(min(coarse, t0 // 3), min(FAR_MIN, t0))
        lod1 = (lod0, want if want < t0 else None)
    lod2 = (lod0, None)
    for lv in backward:
        t = tris_of(lv)
        if t >= FAR_MIN:
            lod2 = (lv, None if t <= FAR_MAX else FAR_MAX)
            break

    def size(x):
        return x[1] if x[1] is not None else tris_of(x[0])

    if size(lod2) > size(lod1):
        lod2 = lod1
    return [(lod0, None), lod1, lod2]


class GameLevels:
    """The levels of detail the game draws a unit's model at: one per model file of its chain and per range of the
    level-of-detail nodes inside it, each read and assembled once, when first asked for, as (label, Edm, assembled)."""

    def __init__(self, files: list[tuple[Path, float | None]], domain: str, cls: str, pose: dict | None = None):
        self.files, self.domain, self.cls, self.pose = files, domain, cls, pose
        self.starts = []
        start = 0.0
        for _path, far in files:
            self.starts.append(start)
            if far is not None:
                start = far
        self._edm: dict = {}
        self._got: dict = {}

    def _steps(self, k: int) -> list[tuple[Path, float]]:
        path, far = self.files[k]
        e = self._edm.get(path)
        if e is None:
            e = self._edm[path] = edm.read_file(path)
        start, top = self.starts[k], far if far is not None else math.inf
        return [(path, d) for d in [start] + [x for x in lod_steps(e) if start < x < top]]

    def _level(self, path: Path, d: float):
        key = (path, d)
        if key not in self._got:
            e = self._edm[path]
            label = path.name + (f"@{d:g}m" if lod_steps(e) else "")
            self._got[key] = (label, e, assemble(e, self.domain, self.cls, d, self.pose))
        return self._got[key]

    def forward(self):
        for k in range(len(self.files)):
            for path, d in self._steps(k):
                yield self._level(path, d)

    def backward(self):
        for k in reversed(range(len(self.files))):
            for path, d in reversed(self._steps(k)):
                yield self._level(path, d)


def game_levels(files: list[tuple[Path, float | None]], domain: str, cls: str):
    """Each level of detail the game draws a unit's model at, finest first: (label, Edm, assembled)."""
    yield from GameLevels(files, domain, cls).forward()


_NAME_RX = re.compile(r'\b(\w+)\.Name\s*=\s*"([^"]+)"')
_SHAPE_RX = re.compile(r'\b(\w+)\.visual\.shape\s*=\s*"([^"]+)"')


def shapes_from_lua(roots: list[Path]) -> dict[str, str]:
    """Type name -> model name for units whose Lua sets `<T>.visual.shape = "..."` field by field (the catalogue's
    table reading sees only shapes written inside the table)."""
    out: dict[str, str] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, files in _walk(root):
            low = dirpath.lower().replace("\\", "/")
            if "database" not in low and "/units" not in low:
                continue
            for f in files:
                if not f.lower().endswith(".lua"):
                    continue
                try:
                    text = (Path(dirpath) / f).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                shapes = dict(_SHAPE_RX.findall(text))
                for var, name in _NAME_RX.findall(text):
                    if var in shapes:
                        out.setdefault(name, shapes[var])
    return out


def roots_of(dcs: Path, extra: list[Path]) -> list[Path]:
    roots = [dcs / "Bazar" / "World" / "Shapes", dcs / "CoreMods", dcs / "Mods" / "aircraft", dcs / "Mods" / "tech"]
    for x in extra:
        roots += [Path(x) / "Mods" / "aircraft", Path(x) / "Mods" / "tech"]
    return roots


#: Folders under a module that hold no models or unit Lua (walked past).
_PRUNE = {"textures", "sounds", "liveries", "cockpit", "terrains", "doc", "docs", "missions", "campaigns",
          "input", "l10n", "theme", "skins", "fonts", "images", "mfd", "indicators", "effects"}


def _walk(root: Path):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d.lower() not in _PRUNE]
        yield dirpath, files


def _is_edm(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(3) == b"EDM"
    except OSError:
        return False


def fingerprint(path: Path) -> str:
    st = path.stat()
    return hashlib.sha1(f"{path.name}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:16]


def build(dcs: Path, extra: list[Path], out: Path, items: list[dict], game_build: str, source: str,
          only: set[str] | None = None, log=print, what: set[str] | None = None, force: bool = False,
          textures: bool = True) -> dict:
    """Writes the pack; returns counts and the files skipped. `only`: these type names; `what`: units of these
    domains or classes ("air", "heli", "static"); `force`: rewrites models that are up to date too; `textures`:
    with base-colour textures and material colours (`textures.py`), else geometry only."""
    from . import people
    from . import textures as tx

    t0 = time.monotonic()
    tindex = tx.TextureIndex(dcs, extra) if textures else None
    roots = roots_of(dcs, extra)
    index = shape_index(roots)
    lua_shapes = shapes_from_lua(roots[1:])
    pack = Pack(out, "dcs", game_build, source)
    stats = {"written": 0, "fresh": 0, "nomodel": 0, "failed": 0, "protected": [], "partial": 0,
             "textures_missing": 0, "textures_bad": 0}
    by_file: dict[Path, list[dict]] = {}
    chains: dict[Path, list] = {}
    for it in items:
        if it.get("kind") != "vehicle":
            continue
        if only and it["id"] not in only:
            continue
        if what and not ({it.get("domain"), it.get("class")} & what
                         or ("heli" in what and (it.get("class") or "").startswith("heli"))):
            continue
        files = chain(it.get("shape") or "", index) if it.get("shape") else []
        if not files and lua_shapes.get(it["id"]):
            files = chain(lua_shapes[it["id"]], index)
        if not files:
            files = chain(it["id"], index)
        if not files and it.get("core"):
            files = shape_by_name(it["id"], index)
        if len(files) == 1 and it.get("domain") == "person":
            # A soldier whose coarser levels lie beside his model with no `.lods` naming them (soldier_ru_02).
            stem = files[0][0].stem.lower()
            files = [(files[0][0], 100.0), *((index[f"{stem}_lod{k}"], d) for k, d in ((1, 500.0), (2, 1000.0))
                                             if f"{stem}_lod{k}" in index)]
        if not files:
            stats["nomodel"] += 1
            continue
        by_file.setdefault(files[0][0], []).append(it)
        chains[files[0][0]] = files
    for path, units in sorted(by_file.items(), key=lambda kv: kv[1][0]["id"].lower()):
        first, rest = units[0], units[1:]
        files = chains[path]
        mark = f"|tex{tx.TEXTURES_VERSION}" if textures else ""
        mark += "|rig1" if first.get("domain") == "person" else ""  # people written before had no joints
        mark += f"|pose{sorted(first['pose'].items())}" if first.get("pose") else ""
        fp = hashlib.sha1(("|".join(fingerprint(p) for p, _ in files) + mark).encode()).hexdigest()[:16]
        if not force and pack.fresh(first["id"], fp):
            stats["fresh"] += 1
            continue
        try:
            head = path.open("rb").read(3)
        except OSError:
            head = b""
        if head != b"EDM":
            stats["protected"].append(str(path))
            log(f"   skipped {path.name}: not an EDM model this reader can open (protected or another format)")
            continue
        try:
            dom = first.get("domain") or "ground"
            # Readable levels only: a coarser file this reader cannot open ends the chain (the levels before stay).
            readable = [f for f in files if f[0] == path or _is_edm(f[0])]
            domain = "heli" if dom == "air" and (first.get("class") or "").startswith("heli") else dom
            gl = GameLevels(readable, dom, first.get("class") or "", first.get("pose"))
            picked = plan_levels(gl.forward(), gl.backward(), lambda lv: tris(lv[2]["parts"]),
                                 COARSE.get(domain, COARSE["ground"]))
            if not picked:
                raise ValueError("no geometry")
            if first.get("class") == "aircrew" and picked[0][1] is None and tris(picked[0][0][2]["parts"]) > CREW_MAX:
                picked[0] = (picked[0][0], CREW_MAX)  # an ejection seat of 600,000 triangles, seen from afar
            e, got = picked[0][0][1], picked[0][0][2]
            stopped = "; ".join(sorted({lv[1].stopped for lv, _t in picked if lv[1].stopped}))
            if stopped:
                stats["partial"] += 1
            looks = None
            lv_corners = [None] * len(picked)
            if tindex is not None:
                module = tx.module_of(path)
                looks = tx.Looks(tindex, module, tx.default_livery(dcs, module, first["id"]))
                lv_corners = [{"uv": lv[2]["corners"]["uv"],
                               "look": looks.map(lv[1].materials)[np.maximum(lv[2]["corners"]["mat"], 0)]}
                              for lv, _want in picked]
            key = first.get("key") or first.get("name") or first["id"]
            entry = pack.add(first["id"], got["parts"], domain, first.get("class") or domain, key=key,
                             pivots=got["pivots"], dm=got["dm"], fingerprint=fp,
                             aliases=[u["id"] for u in rest] + [a for u in units for a in u.get("aliases", [])],
                             extra={"name": first.get("name") or first["id"], "model": path.name,
                                    **({"partial": stopped} if stopped else {})},
                             levels=[(lv[0], lv[2]["parts"], want, c) for (lv, want), c in zip(picked, lv_corners)],
                             looks=looks)
            if looks is not None:
                stats["textures_missing"] += len(looks.missing)
                stats["textures_bad"] += len(looks.bad)
                if looks.missing or looks.bad:
                    log(f"   {first['id']}: {len(looks.missing)} textures not found, {len(looks.bad)} not readable "
                        "(their materials keep their colour)")
            names = {u.get("key") or "" for u in units} | {u.get("name") or "" for u in units}
            entry["names"] = sorted(n for n in names if n and norm_key(n) != norm_key(entry["name"]))
            entry.pop("rig", None)
            if dom == "person":
                joints = people.rig_of(e, path.name, first.get("class") or "", first.get("pose"))
                if joints:
                    entry["rig"] = joints
            stats["written"] += 1
            if stats["written"] % 20 == 0:
                pack.save()  # an interrupted run keeps what it wrote
        except (edm.EdmError, ValueError, IndexError, OSError) as exc:
            stats["failed"] += 1
            log(f"   FAILED {first['id']} ({path.name}): {exc}")
    people.moving_as(pack.index["units"])
    pack.save()
    stats["seconds"] = round(time.monotonic() - t0)
    stats["bytes"] = sum((out / e["file"]).stat().st_size for e in pack.index["units"].values()
                         if (out / e["file"]).is_file())
    stats["units"] = len(pack.index["units"])
    return stats
