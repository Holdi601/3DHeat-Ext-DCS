"""Where ground units are: from missions and tables, on made-up files only."""

from __future__ import annotations

import zipfile

import numpy as np

from heat3d_ext_dcs import used

MISSION = """mission =
{
    ["theatre"] = "SinaiMap",
    ["coalition"] = { ["blue"] = { ["country"] = { [1] = {
        ["name"] = "a brace } in a name",
        ["vehicle"] = { ["group"] = { [1] = {
            ["route"] = { ["points"] = { [1] = { ["alt"] = 9, ["type"] = "x", ["y"] = 20.5, ["x"] = -10.5,
                ["task"] = { ["params"] = { ["tasks"] = {} } } } } },
            ["units"] = { [1] = { ["type"] = "T-55", ["y"] = 30, ["x"] = 40, ["heading"] = 1 } },
            ["y"] = 1, ["x"] = 1,
        } } },
        ["static"] = { ["group"] = { [1] = { ["units"] = { [1] = { ["x"] = 5, ["y"] = 6 } } } } },
        ["plane"] = { ["group"] = { [1] = { ["units"] = { [1] = { ["x"] = 7000, ["y"] = 8000 } } } } },
    } } } },
}
"""


def _miz(path, text, theatre=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mission", text)
        if theatre:
            z.writestr("theatre", theatre)


def test_vehicles_statics_and_their_ways_but_no_aircraft():
    assert sorted(map(tuple, used.mission_places(MISSION))) == [(-10.5, 20.5), (5.0, 6.0), (40.0, 30.0)]


def test_the_installs_missions_a_folder_and_a_table(tmp_path):
    dcs = tmp_path / "dcs"
    _miz(dcs / "Mods/a/Missions/one.miz", MISSION, "SinaiMap")
    _miz(dcs / "Mods/a/Missions/other.miz", MISSION.replace("SinaiMap", "Syria"), "Syria")
    (dcs / "broken.miz").write_bytes(b"no zip")
    assert len(used.places("Sinai", dcs)) == 3  # the folder is called Sinai, its missions say SinaiMap
    _miz(tmp_path / "mine/two.miz", MISSION)
    table = tmp_path / "units.csv"
    table.write_text("unit,z,x\nT-55,2,1\nT-55,nan,1\n", encoding="utf-8")
    got = used.places("Sinai", dcs, [tmp_path / "mine", table])
    assert len(got) == 7 and got[-1].tolist() == [1.0, 2.0]
    assert len(used.places("Kola", dcs)) == 0
