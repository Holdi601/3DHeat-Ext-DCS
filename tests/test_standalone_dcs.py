"""The standalone app on a synthetic DCS install: theatres as maps, a new terrain found as new."""

from __future__ import annotations

import json
import os
import struct

import pytest

import synth
from heat3d_ext_dcs import install
from heat3d_ext_dcs.app import entry, paths
from heat3d_ext_dcs.standalone_spec import SPEC


def glb(payload: bytes = b"") -> bytes:
    """A whole glTF 2.0 binary carrying `payload` (the app refuses an empty or broken .glb)."""
    js = b'{"asset":{"version":"2.0"}}' + b" " * 1
    b = payload + b"\0" * (-len(payload) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(b), 0x004E4942) + b
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


@pytest.fixture
def dcs(tmp_path, monkeypatch):
    root = synth.theatre(tmp_path / "DCS", name="Alpha")
    (root / "autoupdate.cfg").write_text('{\n  "branch": "release",\n  "version": "2.9.0.1"\n}\n', encoding="utf-8")
    monkeypatch.setenv("DCS_PATH", str(root))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "appdata"))
    monkeypatch.setenv("HEAT3D_LEVELS", str(tmp_path / "levels"))
    monkeypatch.setenv("HEAT3D_NO_UPDATE", "1")
    monkeypatch.setattr("heat3d_ext_dcs.update.startup", lambda *a, **k: None)
    return root


def status(capsys) -> dict:
    assert entry.main(SPEC, ["status", "--json"]) == 0
    return json.loads(capsys.readouterr().out)["games"][0]


def test_find_and_maps(dcs):
    g = SPEC.games[0]
    assert g.find(None) == dcs
    maps = g.maps(dcs)
    assert [m.id for m in maps] == ["Alpha"]
    assert maps[0].sources[0].name == "Alpha.surface5"
    assert g.build(dcs) == "2.9.0.1"


def test_steam_library_found(tmp_path, monkeypatch):
    monkeypatch.delenv("DCS_PATH", raising=False)
    lib = tmp_path / "Steam"
    (lib / "steamapps").mkdir(parents=True)
    game = synth.theatre(lib / "steamapps" / "common" / "DCSWorld")
    monkeypatch.setattr(install, "_registry", lambda: [])
    monkeypatch.setattr(paths, "steam_roots", lambda: [lib])
    assert install.find() == game


def test_install_that_gains_a_theatre(dcs, tmp_path, capsys):
    g = status(capsys)
    assert g["found"] and g["build"] == "2.9.0.1" and g["counts"]["new"] == 1

    assert entry.main(SPEC, ["extract", "--new", "--progress-json"]) == 0
    events = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]
    assert events[-1] == {"event": "done", "ok": 1, "failed": 0}
    out = tmp_path / "levels" / "dcs"
    assert (out / "Alpha.glb").is_file() and (out / "Alpha.json").is_file()
    man = json.loads((out / ".heat3d-extract.json").read_text(encoding="utf-8"))
    assert "dcs/Alpha.glb" in man["entries"]["Alpha"]["outputs"]

    # A new terrain module: the new theatre is new, the extracted one stays current.
    synth.theatre(dcs, name="Bravo")
    states = {m["id"]: m["state"] for m in status(capsys)["maps"]}
    assert states == {"Alpha": "current", "Bravo": "new"}


def test_area_levels_made_before_the_manifest_are_not_new(dcs, tmp_path, capsys):
    # Area levels (`level --around`) of an earlier run: the theatre is extracted, untracked, not new. Newer than
    # the game files it is current (and said to be untracked), older outdated.
    out = tmp_path / "levels" / "dcs"
    (out / "Alpha" / "r1").mkdir(parents=True)
    level = out / "Alpha" / "r1" / "Alpha-r1.glb"
    level.write_bytes(glb(b"glTF"))
    (out / "Alpha.layouts.json").write_text("{}", encoding="utf-8")
    # Both files are written within one tick of the clock: say which is newer, never leave it to the disk.
    src = SPEC.games[0].maps(dcs)[0].sources[0].stat().st_mtime_ns
    os.utime(level, ns=(src + 1_000_000_000, src + 1_000_000_000))
    maps = status(capsys)["maps"]
    assert [(m["id"], m["state"], m.get("untracked")) for m in maps] == [("Alpha", "current", True)]
    os.utime(level, (1, 1))
    assert {m["id"]: m["state"] for m in status(capsys)["maps"]} == {"Alpha": "outdated"}


def test_layouts_alone_and_level_ids(dcs, tmp_path):
    from heat3d_ext_dcs.standalone_spec import _existing, _level_id

    out = tmp_path / "levels" / "dcs"
    out.mkdir(parents=True)
    (out / "Alpha.layouts.json").write_text("{}", encoding="utf-8")
    m = SPEC.games[0].maps(dcs)[0]
    assert not [p for p in _existing(out, m) if p.exists()]  # airbase layouts alone are no level
    assert _level_id("GermanyColdWar") == "GermanyCW" and _level_id("Sinai") == "SinaiMap"
    (out / "hybrid").mkdir()
    (out / "hybrid" / "Alpha_Town.glb").write_bytes(glb(b"glTF"))
    assert [p.name for p in _existing(out, m) if p.exists()] == ["Alpha_Town.glb"]


def test_extract_keeps_a_layouts_file_already_there(dcs, tmp_path, monkeypatch):
    from heat3d_ext_dcs import cli
    from heat3d_ext_dcs.standalone_spec import _extract

    out = tmp_path / "levels" / "dcs"
    out.mkdir(parents=True)
    keep = out / "Alpha.layouts.json"
    keep.write_text('{"kept": true}', encoding="utf-8")
    calls = []
    real = cli.main

    def spy(argv):
        calls.append(argv[0])
        return real(argv)

    monkeypatch.setattr(cli, "main", spy)
    files = _extract(dcs, SPEC.games[0].maps(dcs)[0], out, lambda m: None)
    assert calls == ["level"] and keep.read_text(encoding="utf-8") == '{"kept": true}'
    assert {p.name for p in files} == {"Alpha.glb", "Alpha.json", "Alpha.layouts.json"}


def test_content_hooks_on_an_install_with_modules(tmp_path, monkeypatch):
    import test_ranges
    from heat3d_ext_dcs import standalone_spec as sp

    root = test_ranges.install.__wrapped__(tmp_path, monkeypatch) if hasattr(test_ranges.install, "__wrapped__") \
        else None
    if root is None:  # the fixture's body, without pytest's fixture call
        root = tmp_path / "DCS"
        (root / "Mods" / "terrains").mkdir(parents=True)
        for rel, text in (("Scripts/Database/wsTypes.lua", test_ranges.WSTYPES),
                          ("CoreMods/tech/TestPack/entry.lua", test_ranges.PACK_ENTRY),
                          ("CoreMods/tech/TestPack/Database/sensors.lua", test_ranges.SENSORS),
                          ("CoreMods/tech/TestPack/Database/weapons.lua", test_ranges.WEAPONS),
                          ("CoreMods/tech/TestPack/Database/units.lua", test_ranges.UNITS),
                          ("CoreMods/tech/TestPack/Database/vehicles/test_sam.lua", test_ranges.VEHICLE),
                          ("CoreMods/aircraft/TestJet/entry.lua", test_ranges.JET_ENTRY)):
            test_ranges._write(root, rel, text)
    monkeypatch.setattr(sp, "_extra", lambda: [])
    contents = sp._contents(root)
    assert [(c.id, c.kind) for c in contents] == [("catalog", "catalog"), ("models", "models")]
    assert {p.name for p in contents[0].sources} == {"entry.lua", "wsTypes.lua"} and len(contents[0].sources) == 3
    items = sp._catalog_items(root)
    assert "TestJet_A" in items["vehicle"] and "TEST_SAM_LN" in items["vehicle"] and "local-dcs-test-aam" in items["weapon"]

    # A new module: one more entry.lua, its unit among the install's items.
    test_ranges._write(root, "Mods/aircraft/NewJet/entry.lua",
                       'declare_plugin("New Jet", {})\nadd_aircraft({ Name = "NewJet_B", DisplayName = _("New Jet B") })\n')
    assert len(sp._contents(root)[0].sources) == 4 and "NewJet_B" in sp._catalog_items(root)["vehicle"]

    out = tmp_path / "levels" / "dcs"
    monkeypatch.setattr("heat3d_ext_dcs.update.startup", lambda *a, **k: None)
    files = sp._extract_content(root, contents[0], out, lambda m: None)
    doc = json.loads((out / "catalog.json").read_text(encoding="utf-8"))
    assert files == [out / "catalog.json"] and any(i["id"] == "NewJet_B" for i in doc["items"])
    assert [p.name for p in sp._existing(out, contents[0]) if p.exists()] == ["catalog.json"]
