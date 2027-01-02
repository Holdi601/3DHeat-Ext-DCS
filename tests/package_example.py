"""The made-up example the packed program runs on a clean machine (tools/check_package.py): a small theatre with textured
buildings and trees becomes a level, a tank the install's catalogue and model pack, a recorded mission a match.

The recording is written by the recorder's own Lua in the tests' stand-in for DCS, which needs lupa (the `test` extra)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest

import synth
import synth_ref as sr
import test_models
from test_recorder import _fly
from test_scene5 import write_scene
from test_terrainmodels import _house_recs, _tree_recs
from test_textures import _png, _tile

THEATRE = "TestTheatre"


def _round_hull(lo, hi):
    """A rounded hull in place of the tests' box: enough triangles that the coarser levels are made of it."""
    v, f = test_models._sphere()
    lo, hi = np.array(lo, float), np.array(hi, float)
    return (lo + hi) / 2 + v * (hi - lo) / 2, f


def _tank() -> bytes:
    box = test_models._box
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(test_models, "_box", lambda lo, hi: (_round_hull if lo[0] == -3 else box)(lo, hi))
        return test_models.tank_edm()


def _theatre(game: Path) -> None:
    land = synth.theatre(game) / "Mods" / "terrains" / THEATRE
    for d in ("Scenes", "Models/Set", "SurfaceDetails", "vfstextures"):
        (land / d).mkdir(parents=True)
    write_scene(land / "Scenes" / f"{THEATRE}.scn5",
                [("european_beech", (-10, 0, -10, 10, 29, 10)), ("home2_b", (-4, -11.6, -11, 4, 7.9, 11))],
                [((1100.0, 0.0, 2100.0), [(0, (5, 30, 5), 0), (1, (100, 31, 50), 90), (1, (150, 31, 60), 45)])])
    houses, trees = _house_recs(), _tree_recs()
    for r in trees:
        r.uv = np.full((len(r.positions), 2), 0.25)
    sr.write_ref(land / "Models" / "Set" / "Set.ref", houses)
    sr.write_ref(land / "SurfaceDetails" / "European_Beech.ref", trees)
    with zipfile.ZipFile(land / "Models" / "Set" / "Set.texture.zip", "w") as z:
        z.writestr("set.lod.tif.dds", _png((200, 40, 40, 255)))
    with zipfile.ZipFile(land / "vfstextures" / "TreesSummer.zip", "w") as z:
        z.writestr("atlas_beech.tif.dds", _png((30, 120, 30, 255)))
    with zipfile.ZipFile(land / "vfstextures" / "LandTexturesSummer.zip", "w") as z:
        z.writestr("land_39_0_0.png.dds", _tile((30, 140, 40)))


def make(folder: Path) -> dict:
    game = folder / "game"
    _theatre(game)
    units = game / "Scripts" / "Database"
    units.mkdir(parents=True)
    (units / "db_countries.lua").write_text('cnt_unit( units.Cars.Car, "Testtank-12");\n', encoding="utf-8")
    shapes = game / "Bazar" / "World" / "Shapes"
    shapes.mkdir(parents=True)
    (shapes / "testtank-12.edm").write_bytes(_tank())
    with pytest.MonkeyPatch.context() as mp:
        saved = _fly(folder, mp, frames=100)
    recorded = [p.relative_to(folder).as_posix() for p in sorted((saved / "3DHeat" / "recordings").glob("*.h3r"))]
    return {"games": {"dcs": "game"},
            "run": [["extract", THEATRE, "content:catalog", "content:models"],
                    ["heat3d-dcs-maps", "recorder", "convert", *recorded, "-o", "out"]],
            "expect": [f"levels/dcs/{THEATRE}.glb", "levels/dcs/catalog.json", "levels/model-packs/dcs/*.glb",
                       "out/dcs/*/*.3dheat"]}
