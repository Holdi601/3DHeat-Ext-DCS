"""
A soldier's joints (the pack's `rig`, see `rig.py`), so 3DHeat can make him walk, crouch, lie and aim.

DCS has two kinds of soldiers. Today's (`soldier_ru_00`, `soldier_us_00`, `soldier_wwii_us_01`...) are one skinned mesh
on a named skeleton (`soldier L Thigh`, `soldier L Calf`...); with every argument at 0 they stand with the weapon in
their hands, and each joint is where its bone starts. The older ones (`Soldier_M4`, `Infantry_typeD_AKS-74`) hold one
whole figure per pose and no skeleton: the joints of the standing ones are given here (`STANDING`), measured on the
figure. Figures that only kneel (`Soldier_AK`, `Soldier_RPG`, the Igla crews' chiefs) or stand by a launcher on the
ground (`Stinger_com`) get none: 3DHeat draws them as they are, and another
soldier while they move (`MOVING_AS`).
"""

from __future__ import annotations

from . import edm, models, rig

_M4 = {"pelvis": (0.0, 0.97, 0.0), "spine": (-0.02, 1.08, 0.0), "neck": (-0.03, 1.50, 0.0), "head": (0.0, 1.60, 0.0),
       "hip_l": (0.03, 0.93, -0.10), "knee_l": (0.045, 0.50, -0.165), "ankle_l": (0.03, 0.12, -0.235),
       "hip_r": (-0.02, 0.93, 0.10), "knee_r": (-0.02, 0.50, 0.142), "ankle_r": (-0.045, 0.12, 0.195),
       "shoulder_l": (-0.05, 1.43, -0.21), "elbow_l": (0.0, 1.16, -0.29), "wrist_l": (0.24, 1.08, -0.17),
       "shoulder_r": (-0.05, 1.43, 0.21), "elbow_r": (-0.03, 1.18, 0.30), "wrist_r": (0.17, 1.14, 0.22)}
_PARA = {"pelvis": (0.0, 0.94, 0.0), "spine": (-0.02, 1.03, 0.0), "neck": (0.0, 1.42, 0.01), "head": (0.05, 1.52, 0.02),
         "hip_l": (0.05, 0.90, -0.08), "knee_l": (0.155, 0.50, -0.065), "ankle_l": (0.19, 0.10, -0.064),
         "hip_r": (-0.02, 0.90, 0.09), "knee_r": (-0.075, 0.50, 0.093), "ankle_r": (-0.21, 0.10, 0.08),
         "shoulder_l": (-0.02, 1.36, -0.21), "elbow_l": (0.10, 1.09, -0.22), "wrist_l": (0.34, 0.94, -0.06),
         "shoulder_r": (-0.07, 1.36, 0.20), "elbow_r": (-0.13, 1.10, 0.25), "wrist_r": (0.14, 1.04, 0.15)}
#: Joints of the standing soldiers without a skeleton, by model name: metres, x forward, y up, z right.
STANDING = {
    "soldier_m4": _M4,
    "soldier_m249": {j: (x, y, round(z + 0.017, 3)) for j, (x, y, z) in _M4.items()},
    "infantry_typed_aks-74": _PARA,
    "infantry_typed_rpg-16": {**_PARA, "elbow_l": (0.06, 1.12, -0.24), "wrist_l": (0.14, 0.87, -0.18),
                              "elbow_r": (-0.10, 1.12, 0.25), "wrist_r": (0.10, 1.28, 0.20)},
}

#: Units the game shows in one fixed pose (kneeling, or beside a launcher on the ground) -> the unit with joints 3DHeat
#: draws while they move (the pack entry's `movingAs`): the same uniform or side, and the nearest weapon.
MOVING_AS = {"Soldier AK": "Infantry AK", "Soldier RPG": "SA-18 Igla manpad", "SA-18 Igla comm": "SA-18 Igla manpad",
             "SA-18 Igla-S comm": "SA-18 Igla-S manpad", "Stinger comm": "Soldier stinger",
             "Stinger comm dsr": "Soldier stinger", "JTAC": "Soldier M4"}


def moving_as(units: dict) -> None:
    """Sets `movingAs` in a pack's entries: only for a unit without joints, and only where the other one is in the
    pack and has them."""
    for uid, entry in units.items():
        entry.pop("movingAs", None)
        other = MOVING_AS.get(uid)
        if other and "rig" not in entry and "rig" in units.get(other, {}):
            entry["movingAs"] = other


def _bone_names(e: edm.Edm) -> dict[str, int]:
    """The skinned meshes' bones by name without the skeleton's own first word (`soldier L Thigh` -> `L Thigh`)."""
    used = {b for m in e.meshes.get("RENDER_NODES", []) + e.meshes.get("SKIN_NODES", [])
            if isinstance(m, edm.Mesh) and m.type == "model::SkinNode" for b in m.bones if 0 <= b < len(e.nodes)}
    out: dict[str, int] = {}
    for i in sorted(used):
        name = e.nodes[i].name
        first, _, rest = name.partition(" ")
        if rest and first.lower() not in rig.SIDE_WORDS:
            name = rest
        out.setdefault(name, i)
    return out


def rig_of(e: edm.Edm, model: str, cls: str, pose: dict | None = None) -> dict | None:
    """The `rig` block of a person drawn from `e` (its finest level, file name `model`) at the arguments `pose`; None
    for one without a person's skeleton, or whose joints do not stand like a person's."""
    if cls not in ("infantry", "manpads"):
        return None  # the ejected crew hang under their canopies or sit in their seats: they do not walk
    given = STANDING.get(model.lower().rsplit(".", 1)[0])
    if given is not None:
        return rig.rig_block({j: list(p) for j, p in given.items()}, {}, pose="idle", armed=True)
    bones = _bone_names(e)
    if not bones:
        return None
    world = models.world_matrices(e, dict(pose or {}))
    pts, used = rig.points_from_bones({n: world[i] for n, i in bones.items()}, lambda p: p)
    return rig.rig_block(pts, {j: e.nodes[bones[b]].name for j, b in used.items()}, pose="idle", armed=True)
