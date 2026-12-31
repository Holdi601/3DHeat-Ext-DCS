"""The DCS flight recorder: its Lua in a made-up DCS (fake_dcs.py), install and remove, and the conversion."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from heat3d_ext_dcs import heat3d_check, recconvert, recorder

pytest.importorskip("pyarrow")


def _saved(tmp_path: Path, monkeypatch) -> Path:
    sg = tmp_path / "Saved Games" / "DCS"
    (sg / "Config").mkdir(parents=True)
    monkeypatch.setenv("HEAT3D_DCS_SAVED_GAMES", str(sg))
    return sg


# ------------------------------------------------------------------ install / remove


def test_install_and_remove_leave_the_users_files_as_they_were(tmp_path, monkeypatch):
    sg = _saved(tmp_path, monkeypatch)
    exp = sg / "Scripts" / "Export.lua"
    exp.parent.mkdir(parents=True)
    before = "local other=require('lfs');dofile(other.writedir()..'Scripts/OtherTool.lua')\n"
    exp.write_text(before, encoding="utf-8")
    ac = sg / "Config" / "autoexec.cfg"
    ac_before = "options.graphics.maxfps = 120\n"
    ac.write_text(ac_before, encoding="utf-8")

    done = recorder.install(sg, deep=True)
    assert any("Export.lua" in d for d in done)
    text = exp.read_text(encoding="utf-8")
    assert text.startswith(before) and recorder.MARK in text and text.count(recorder.MARK) == 1
    assert recorder.AUTOEXEC_BEGIN in ac.read_text(encoding="utf-8")
    assert (sg / "Scripts" / "Hooks" / "heat3d-recorder.lua").is_file()
    for n in recorder.LUA_FILES:
        assert (sg / "Scripts" / "heat3d-recorder" / n).is_file()
    st = recorder.status(sg)
    assert st["installed"] and st["current"] and st["export_line"] and st["deep_allowed"]

    recorder.install(sg, deep=True)  # twice: still one line, one block
    assert exp.read_text(encoding="utf-8").count(recorder.MARK) == 1
    assert ac.read_text(encoding="utf-8").count(recorder.AUTOEXEC_BEGIN) == 1

    recorder.remove(sg)
    assert exp.read_text(encoding="utf-8") == before
    assert ac.read_text(encoding="utf-8") == ac_before
    assert not (sg / "Scripts" / "Hooks" / "heat3d-recorder.lua").exists()
    assert not (sg / "Scripts" / "heat3d-recorder").exists()


def test_an_export_lua_we_made_goes_again(tmp_path, monkeypatch):
    sg = _saved(tmp_path, monkeypatch)
    recorder.install(sg)
    assert (sg / "Scripts" / "Export.lua").is_file()
    recorder.remove(sg)
    assert not (sg / "Scripts" / "Export.lua").exists()
    assert not (sg / "Config" / "autoexec.cfg").exists()


def test_config_round_trip_and_presets(tmp_path, monkeypatch):
    sg = _saved(tmp_path, monkeypatch)
    recorder.write_config(sg, recorder.PRESET_VALUES["low"])
    c = recorder.read_config(sg)
    assert c["world_hz"] == 5 and c["auto"] is False
    recorder.write_config(sg, recorder.PRESET_VALUES["auto"])
    c = recorder.read_config(sg)
    assert c["auto"] is True and c["own_hz"] == 0 and c["world_hz"] == 10


# ------------------------------------------------------------------ the Lua in a made-up DCS


def _fly(tmp_path, monkeypatch, frames=300, shells=False):
    pytest.importorskip("lupa")
    from fake_dcs import FakeDCS

    sg = _saved(tmp_path, monkeypatch)
    recorder.install(sg)
    recorder.write_config(sg, {"auto": False, "deep_hz": 2, "world_hz": 10, "cockpit_hz": 5, "cockpit_args": 20,
                               "draw_args": 5, "devices": 2, "cost_s": 0.001})
    d = FakeDCS(sg)
    d.start()
    for i in range(frames):
        d.frame()
        lua_s, lua_e = d.scripting, d.export
        if i == 50:   # the own aircraft fires at Red-1, which is hit and damaged
            lua_s.execute("W[900] = { name = '16777999', type = 'Missile-X', cat = 1, x = 0, y = 0, z = 0, target = 101, launcher = 103, life0 = 1 }"
                          " world.onEvent({ id = world.event.S_EVENT_SHOT, time = MT(), initiator = obj(Unit, 103), weapon = obj(Weapon, 900) })")
            lua_e.execute("BALL[900] = { lat = 42.12, lon = 42.13, alt = 2500, hdg = 1 }")
        if i == 60:
            lua_e.execute("BALL[900] = nil")
            lua_s.execute("W[900].dead = true"
                          " world.onEvent({ id = world.event.S_EVENT_HIT, time = MT(), initiator = obj(Unit, 103), target = obj(Unit, 101), weapon = obj(Weapon, 900), weapon_name = 'Missile-X' })"
                          " U[101].life = 12 SEEN = true FLAGS['5'] = 1")
        if shells and 80 <= i <= 95:  # a Red shell flies east past the Blue tank, 5 m north of it and 1 m over its foot
            lua_e.execute("BALL[901] = nil" if i == 95 else f"BALL[901] = {{ lat = 42.11 + 5 / 111100, lon = 42.12 + {i - 87} * 0.0002, alt = 21, hdg = 1.57, shell = true }}")
        if i == 200:  # the tank is destroyed and leaves
            lua_s.execute("world.onEvent({ id = world.event.S_EVENT_DEAD, time = MT(), initiator = obj(Unit, 102) }) U[102].dead = true")
            lua_e.execute("P[102].dead = true")
        for p in (101, 103):
            lua_e.execute(f"P[{p}].lat = P[{p}].lat + 0.00002")
    d.stop()
    return sg


def test_the_lua_records_everything_in_a_made_up_dcs(tmp_path, monkeypatch):
    sg = _fly(tmp_path, monkeypatch)
    files = sorted((sg / "3DHeat" / "recordings").glob("*.h3r"))
    assert {p.name.split("-")[-1] for p in files} == {"hook.h3r", "export.h3r"}
    kinds = {}
    for p in files:
        for ln in p.read_text(encoding="utf-8").splitlines():
            k = json.loads(ln)["k"] if ln.startswith("{") else ln.split("\t")[0]
            kinds[k] = kinds.get(k, 0) + 1
    # export: hello, inventory, own every frame, the other tables, cockpit, every unit, the missile in flight, bye
    for k in ("hello", "inventory", "own", "own_full", "cockpit", "w", "o", "b", "bo", "bogone", "ogone", "bye", "cost"):
        assert kinds.get(k), (k, kinds)
    assert kinds["own"] >= 250  # every frame (its values change every frame)
    # hook: the mission, the deep state, its events, every unit's state, refs and descriptions, flags, players
    for k in ("mission", "deep", "event", "new", "state", "ref", "desc", "flags", "player", "cb"):
        assert kinds.get(k), (k, kinds)
    hook = next(p for p in files if p.name.endswith("-hook.h3r")).read_text(encoding="utf-8")
    deep = [json.loads(ln) for ln in hook.splitlines() if '"k":"deep"' in ln][0]
    assert deep["d"]["ok"] and deep["d"]["way"] == "dostring_in scripting"
    assert "10.0.0.1" not in hook  # another player's address is never written


def test_conversion_makes_one_match_with_every_unit_event_and_state(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    sg = _fly(tmp_path, monkeypatch)
    rec = sg / "3DHeat" / "recordings"
    ss = recconvert.sessions(rec)
    assert len(ss) == 1 and ss[0].finished and len(ss[0].files) == 2
    out = tmp_path / "out"
    path = recconvert.convert(ss[0].files, out)
    assert path.suffix == ".3dheat" and path.parent.parent.name == "dcs" and path.parent.name == "Caucasus"
    verdict = heat3d_check.read(path)  # is the recording whole?
    assert verdict["game"] == "dcs" and {c["id"]: c["ok"] for c in verdict["checks"]}["people"] is True
    assert path.name.startswith("Caucasus_Test-mission_Single-Player_")
    with zipfile.ZipFile(path) as z:
        man = json.loads(z.read("manifest.json"))
        roles = man["roles"]
        assert {"table", "match", "events", "props", "raw"} <= set(roles)
        tdir = tmp_path / "x"
        tdir.mkdir()
        z.extractall(tdir)
    t = pq.read_table(tdir / roles["table"])
    meta = t.schema.metadata
    hints = json.loads(meta[b"heat3d"])
    assert hints["geo"]["lat0"] == 42 and hints["geo"]["lon0"] == 42
    assert b"acmi" in meta
    rows = t.to_pylist()
    ev = [r for r in rows if r["Event"]]
    words = {r["Event"] for r in ev}
    assert {"spawn", "launch", "hit", "damage", "death", "despawn", "target_detected"} <= words, words
    hit = next(r for r in ev if r["Event"] == "hit")
    assert hit["Shooter"] == "103" and hit["Target"] == "101" and hit["WeaponName"] == "Missile-X"
    dmg = next(r for r in ev if r["Event"] == "damage")
    assert dmg["Object"] == "101" and dmg["Shooter"] == "103" and "20 -> 12" in dmg["Detail"]
    pos = [r for r in rows if not r["Event"]]
    objs = {r["Object"] for r in pos}
    assert {"101", "102", "103"} <= objs
    own = [r for r in pos if r["Object"] == "103"]
    assert len(own) >= 250 and all(r["Pilot"] == "Tester" for r in own)
    assert own[-1]["IAS"] > 150 and abs(own[-1]["AOA"] - 2.8648) < 1e-3 and own[-1]["VerticalGForce"] == 1.5
    assert own[-1]["Flaps"] == 0.2 and own[-1]["EngineRPM"] == 85
    red = [r for r in pos if r["Object"] == "101"]
    assert red[0]["Type"] == "Air+FixedWing" and red[0]["Coalition"] == "Red"
    assert red[-1]["Health"] == pytest.approx(0.6) and red[-1]["RadarOn"] == "1" or red[-1]["RadarOn"] == 1
    assert red[-1]["Detected"] == 1 and red[-1]["Actor"] == "ai"
    assert all(abs(r["X"]) < 50_000 and abs(r["Y"]) < 50_000 for r in pos)
    props = pq.read_table(tdir / roles["props"]).to_pylist()
    keys = {(r["Channel"], r["Key"]) for r in props}
    assert ("cockpit", "arg.7") in keys and ("own_full", "TWSInfo.Emitters.1.Power") in keys
    assert any(c == "deep" and k.startswith("getAmmo.1.count") for c, k in keys)
    doc = json.loads((tdir / roles["match"]).read_text(encoding="utf-8"))
    assert doc["format"] == "heat3d-sim-recording" and doc["deep"]["ok"] and doc["cost"]
    assert doc["descs"]["Unit:Fighter-A"]["life"] == 20
    raw = pq.read_table(tdir / roles["raw"])
    assert raw.num_rows >= 500 and set(raw.column("file").to_pylist()) == {"hook", "export"}


def test_a_shell_past_the_tank_is_a_near_miss(tmp_path, monkeypatch):
    import pyarrow.parquet as pq

    sg = _fly(tmp_path, monkeypatch, shells=True)
    path = recconvert.convert(recconvert.sessions(sg / "3DHeat" / "recordings")[0].files, tmp_path / "out")
    with zipfile.ZipFile(path) as z:
        roles = json.loads(z.read("manifest.json"))["roles"]
        z.extractall(tmp_path / "x")
    rows = pq.read_table(tmp_path / "x" / roles["table"]).to_pylist()
    # What an object is, is known from its first row on: a unit that never moves has only that one.
    assert all(r["Type"] and r["Coalition"] for r in rows if r["Object"] in ("102", "901"))
    near = [r for r in rows if r["Event"] == "nearmiss"]
    (r,) = [r for r in near if r["Object"] == "102"]
    assert r["Weapon"] == "901" and r["Coalition"] == "Blue" and r["Inferred"] == "inferred" and r["missRole"] == "target"
    assert r["missKind"] == "beside" and 1.0 < r["missDistance"] < 5.0 and r["missCalc"] == 0 and r["fromX"] < r["X"]
    aim = json.loads((tmp_path / "x" / roles["match"]).read_text(encoding="utf-8"))["selfCheck"]["aim"]
    assert aim["nearMisses"] == len(near) and aim["nearAccuracy"] == 5.0


def test_sessions_pair_hook_and_export_files_by_time(tmp_path):
    rec = tmp_path / "rec"
    rec.mkdir()
    for name, t in (("20261222-100000-hook.h3r", 1000), ("20261222-100001-export.h3r", 1001),
                    ("20261222-110000-hook.h3r", 4600), ("20261222-110002-export.h3r", 4602)):
        side = "hook" if "hook" in name else "export"
        (rec / name).write_text(json.dumps({"k": "hello", "t": 0, "d": {"side": side, "os_time": t}}) + "\n"
                                + json.dumps({"k": "bye", "t": 1}) + "\n", encoding="utf-8")
    ss = recconvert.sessions(rec)
    assert [len(s.files) for s in ss] == [2, 2]
    assert ss[0].files[1].name == "20261222-100001-export.h3r" and all(s.finished for s in ss)


def test_every_lua_file_compiles_as_lua_5_1():
    lupa = pytest.importorskip("lupa.luajit21")
    lua = lupa.LuaRuntime(encoding="utf-8")
    load = lua.eval("function(s, n) local f, err = loadstring(s, n) return err end")
    for n in recorder.LUA_FILES:
        assert load(recorder.lua_source(n), n) is None, n
    assert load(recorder.HOOK_LOADER, "loader") is None
    assert load(recorder.EXPORT_LINE, "line") is None
    assert load(recorder.AUTOEXEC_BLOCK, "autoexec") is None


def test_the_governor_lowers_a_rate_that_costs_too_much(tmp_path, monkeypatch):
    pytest.importorskip("lupa")
    from fake_dcs import FakeDCS

    sg = _saved(tmp_path, monkeypatch)
    recorder.install(sg)
    recorder.write_config(sg, {"auto": True, "budget_ms": 0.000001, "cost_s": 0.0001, "cockpit_args": 50})
    d = FakeDCS(sg)
    d.start()
    for _ in range(60):
        d.frame()
    d.stop()
    text = next((sg / "3DHeat" / "recordings").glob("*-export.h3r")).read_text(encoding="utf-8")
    rates = [json.loads(ln)["d"] for ln in text.splitlines() if ln.startswith('{"k":"rate"')]
    # A window that measured nothing (a coarse clock on a slow machine) may give a rate back: that is the governor
    # working too, up to 0 again, so only the lowering is asserted. A rate of 0 is every frame, so 0 -> 30 Hz lowers it.
    down = [r for r in rates if r["why"] == "over budget"]
    assert down and all(r["from"] == 0 or r["to"] < r["from"] for r in down)  # 0 = every frame
    assert all(r["why"] in ("over budget", "under budget") for r in rates)
    assert all(r["to"] >= 1 for r in down)


# ------------------------------------------------------------------ Tacview keeps recording beside us

#: A stand-in for Tacview's export script (made up here): it chains the export functions it finds, as such tools do,
#: and counts its own calls.
FAKE_TACVIEW = """
TV = { start = 0, before = 0, after = 0, activity = 0, stop = 0 }
local p = { start = LuaExportStart, before = LuaExportBeforeNextFrame, after = LuaExportAfterNextFrame,
  activity = LuaExportActivityNextEvent, stop = LuaExportStop }
function LuaExportStart() TV.start = TV.start + 1 if p.start then p.start() end end
function LuaExportBeforeNextFrame() TV.before = TV.before + 1 if p.before then p.before() end end
function LuaExportAfterNextFrame() TV.after = TV.after + 1 if p.after then p.after() end end
function LuaExportActivityNextEvent(t) TV.activity = TV.activity + 1 local r if p.activity then r = p.activity(t) end return t + 0.1 end
function LuaExportStop() TV.stop = TV.stop + 1 if p.stop then p.stop() end end
"""
TACVIEW_LINE = "local tvlfs=require('lfs');dofile(tvlfs.writedir()..'Scripts/FakeTacviewExport.lua')"
OTHER_HOOK = """
OTHER = { frames = 0, starts = 0 }
DCS.setUserCallbacks({
  onSimulationStart = function() OTHER.starts = OTHER.starts + 1 end,
  onSimulationFrame = function() OTHER.frames = OTHER.frames + 1 end,
  onPlayerTrySendChat = function(id, msg, to) return 'filtered by the other hook' end,
})
"""


@pytest.mark.parametrize("where", ["before", "after", "absent"])
@pytest.mark.parametrize("nl", [b"\n", b"\r\n"])
def test_tacview_keeps_recording_beside_the_recorder(tmp_path, monkeypatch, where, nl):
    pytest.importorskip("lupa")
    from fake_dcs import FakeDCS

    sg = _saved(tmp_path, monkeypatch)
    scripts = sg / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "FakeTacviewExport.lua").write_text(FAKE_TACVIEW, encoding="utf-8")
    exp = scripts / "Export.lua"
    head = b"-- the user's own Export.lua" + nl + b"local x = 1" + nl
    before = head + (TACVIEW_LINE.encode() + nl if where == "before" else b"")
    exp.write_bytes(before)
    recorder.install(sg)
    if where == "after":  # Tacview installed after the recorder: its line comes last
        exp.write_bytes(exp.read_bytes() + TACVIEW_LINE.encode() + nl)
    d = FakeDCS(sg, via_export_lua=True, other_hook=OTHER_HOOK)
    d.start()
    for _ in range(40):
        d.frame()
    d.stop()
    tv = d.export.globals().TV
    if where == "absent":
        assert tv is None
    else:  # Tacview's every export function ran every time, whichever line comes first
        assert (tv.start, tv.before, tv.after, tv.activity, tv.stop) == (1, 40, 40, 40, 1)
    text = next((sg / "3DHeat" / "recordings").glob("*-export.h3r")).read_text(encoding="utf-8")
    assert sum(1 for ln in text.splitlines() if ln.startswith('{"k":"own"')) >= 39
    assert '{"k":"bye"' in text
    # the other hook keeps its callbacks, and its answer to onPlayerTry* stands
    other = d.hook.globals().OTHER
    assert other.starts == 1 and other.frames == 40
    assert d.hook.eval("CB.onPlayerTrySendChat(2, 'hi', -1)") == "filtered by the other hook"
    assert next((sg / "3DHeat" / "recordings").glob("*-hook.h3r")).stat().st_size > 0
    # remove: every byte of the user's and Tacview's lines as it was
    recorder.remove(sg)
    after = exp.read_bytes()
    want = before + (TACVIEW_LINE.encode() + nl if where == "after" else b"")
    assert after == want


def test_remove_gives_back_a_file_without_a_last_line_end(tmp_path, monkeypatch):
    sg = _saved(tmp_path, monkeypatch)
    exp = sg / "Scripts" / "Export.lua"
    exp.parent.mkdir(parents=True)
    exp.write_bytes(TACVIEW_LINE.encode())  # no line end at the end
    ac = sg / "Config" / "autoexec.cfg"
    ac.write_bytes(b"a = 1\r\nb = 2")
    recorder.install(sg, deep=True)
    assert exp.read_bytes().startswith(TACVIEW_LINE.encode() + b"\n")
    recorder.remove(sg)
    assert exp.read_bytes() == TACVIEW_LINE.encode()
    assert ac.read_bytes() == b"a = 1\r\nb = 2"


def test_the_window_switch_for_deep_mode_is_off_by_default_and_round_trips(tmp_path, monkeypatch):
    """The window's deep-mode switch (user 2026-12-22): off by default; on adds the autoexec.cfg block, off takes it
    out again byte for byte. The block only fills the two allow-lists ED documents for Saved Games\\DCS\\Config\\
    autoexec.cfg (API\\Sim_ControlAPI.md) and never opens the unsafe API to the mission scripts themselves."""
    from heat3d_ext_dcs import cli
    from heat3d_ext_dcs.standalone_spec import TASKS

    task = next(t for t in TASKS if t.id == "rec-install")
    deep = next(i for i in task.inputs if i.key == "deep")
    assert deep.default == "no" and [v for v, _ in deep.choices] == ["no", "yes"]
    assert "integrity check" in deep.hint
    for other in TASKS:
        if other is not task:
            assert all(i.key != "deep" for i in other.inputs), other.id
            assert "--deep" not in other.argv({"rate": "auto", "out": "x", "deep": "yes"}, Path("x")), other.id
    argv = lambda **v: task.argv({"rate": "auto", **v}, Path("x"))
    assert "--deep" not in argv() and "--no-deep" in argv()
    assert "--deep" not in argv(deep="no") and "--deep" in argv(deep="yes") and "--no-deep" not in argv(deep="yes")

    body = [ln.strip() for ln in recorder.AUTOEXEC_BLOCK.splitlines()[1:-1]]
    assert body == ["net = net or {}",
                    "net.allow_unsafe_api = net.allow_unsafe_api or {}",
                    'table.insert(net.allow_unsafe_api, "userhooks")',
                    "net.allow_dostring_in = net.allow_dostring_in or {}",
                    'table.insert(net.allow_dostring_in, "mission")',
                    'table.insert(net.allow_dostring_in, "scripting")']
    assert not any("allow_unsafe_api" in ln and '"scripting"' in ln for ln in body)

    sg = _saved(tmp_path, monkeypatch)
    monkeypatch.setenv("HEAT3D_NO_UPDATE", "1")
    monkeypatch.setattr(recorder, "dcs_running", lambda: False)
    ac = sg / "Config" / "autoexec.cfg"
    ac.write_bytes(b"options.graphics.maxfps = 90\r\n")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}

    def run(**v):
        assert cli.main(argv(**v)[1:] + ["--saved-games", str(sg)]) == 0

    run()  # default: no block
    assert recorder.AUTOEXEC_BEGIN not in ac.read_text(encoding="utf-8")
    assert ac.read_bytes() == before[ac]
    run(deep="yes")
    assert ac.read_text(encoding="utf-8").count(recorder.AUTOEXEC_BEGIN) == 1 and recorder.status(sg)["deep_allowed"]
    run(deep="yes")
    assert ac.read_text(encoding="utf-8").count(recorder.AUTOEXEC_BEGIN) == 1
    # every file it wrote is under this Saved Games folder (none in a DCS install)
    assert all(sg in p.parents for p in tmp_path.rglob("*") if p.is_file() and p not in before)
    run(deep="no")
    assert ac.read_bytes() == before[ac] and not recorder.status(sg)["deep_allowed"]
    assert recorder.status(sg)["installed"]
