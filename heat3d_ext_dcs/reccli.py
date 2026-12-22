"""`heat3d-dcs-maps recorder ...`: the flight recorder's commands (recorder.py does the work)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import recorder

RATE_ARGS = ("own_hz", "own_full_hz", "cockpit_hz", "world_hz", "ballistic_hz", "deep_hz", "weapon_hz", "slow_hz")


def _folders(args) -> list[Path]:
    if getattr(args, "saved_games", None):
        return [Path(args.saved_games)]
    found = recorder.saved_games()
    if not found:
        print("no Saved Games\\DCS folder found: start DCS once, or give it with --saved-games", file=sys.stderr)
    return found


def cmd_status(args) -> int:
    rows = [recorder.status(sg) for sg in _folders(args)]
    if args.json:
        print(json.dumps({"folders": rows, "dcs_running": recorder.dcs_running(), "out": str(recorder.default_out())}, indent=1))
        return 0
    for r in rows:
        state = "installed" if r["installed"] else "not installed"
        if r["installed"] and not r["current"]:
            state += " (an older version: run install again)"
        print(f"{r['folder']}: {state}; mission state {'allowed' if r['deep_allowed'] else 'not allowed (install --deep)'}; "
              f"{r['files']} recording files, {r['bytes'] / 1e6:.1f} MB in {r['recordings']}")
    return 0 if rows else 2


def cmd_install(args) -> int:
    folders = _folders(args)
    if recorder.dcs_running():
        print("DCS is running: the recorder starts with the next mission after DCS is started again")
    for sg in folders:
        for line in recorder.install(sg, deep=args.deep, preset=args.rate):
            print(line)
        if getattr(args, "no_deep", False):
            for line in recorder.disable_deep(sg):
                print(line)
    return 0 if folders else 2


def cmd_remove(args) -> int:
    folders = _folders(args)
    for sg in folders:
        for line in recorder.remove(sg, keep_deep=args.keep_deep):
            print(line)
    return 0 if folders else 2


def cmd_config(args) -> int:
    folders = _folders(args)
    values = {k: getattr(args, k) for k in RATE_ARGS}
    if args.rate:
        values = {**recorder.PRESET_VALUES[args.rate], **{k: v for k, v in values.items() if v is not None}}
    if args.auto is not None:
        values["auto"] = args.auto == "on"
    if args.budget_ms is not None:
        values["budget_ms"] = args.budget_ms
    for sg in folders:
        p = recorder.write_config(sg, values)
        print(f"{p}: {json.dumps(recorder.read_config(sg))}")
    return 0 if folders else 2


def cmd_convert(args) -> int:
    out = Path(args.out) if args.out else recorder.default_out()
    if args.files:
        from . import recconvert

        path = recconvert.convert([Path(f) for f in args.files], out)
        print(path)
        return 0
    made = recorder.convert_pending(out, all_=args.all, keep_raw=not args.delete_raw)
    print(f"{len(made)} missions converted into {out}")
    return 0


def cmd_watch(args) -> int:
    out = Path(args.out) if args.out else recorder.default_out()
    try:
        recorder.watch(out, every=args.every, keep_raw=not args.delete_raw)
    except KeyboardInterrupt:
        pass
    return 0


def cmd_inventory(args) -> int:
    """What the newest recording says each state offers (its inventory lines), against what the recorder asks."""
    from . import recconvert

    seen: dict[str, object] = {}
    for sg in _folders(args):
        for p in sorted(recorder.recordings_dir(sg).glob("*.h3r"))[-4:]:
            for ln in recconvert._lines(p):
                if ln.kind == "inventory":
                    seen[f"{p.name}"] = ln.d
                if ln.kind == "hello" and isinstance(ln.d, dict):
                    seen[f"{p.name} asked"] = {"fast": ln.d.get("fast"), "full": ln.d.get("full")}
    if not seen:
        print("no recording yet: fly one mission with the recorder installed")
        return 2
    print(json.dumps(seen, indent=1, ensure_ascii=False))
    return 0


def add(sub) -> None:
    r = sub.add_parser("recorder", help="the flight recorder: every unit, event and state of a mission, read-only")
    rs = r.add_subparsers(dest="rcommand", required=True)

    def common(p):
        p.add_argument("--saved-games", help="the Saved Games\\DCS folder (default: every one found)")

    p = rs.add_parser("status", help="where the recorder is installed and what waits to be converted")
    common(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=cmd_status)

    p = rs.add_parser("install", help="put the recorder into Saved Games\\DCS (Scripts\\Hooks, one line in Export.lua)")
    common(p)
    d = p.add_mutually_exclusive_group()
    d.add_argument("--deep", action="store_true",
                   help="also let it read the mission scripting state (every unit's life, fuel, ammo, targets, tasks): "
                        "adds a marked block to Config\\autoexec.cfg (the multiplayer integrity check still passes)")
    d.add_argument("--no-deep", action="store_true",
                   help="take that block out again if it is there (default: leave it as it is)")
    p.add_argument("--rate", choices=list(recorder.PRESETS), help="a rate preset (default: auto)")
    p.set_defaults(run=cmd_install)

    p = rs.add_parser("remove", help="take the recorder out again (recordings stay)")
    common(p)
    p.add_argument("--keep-deep", action="store_true", help="leave the autoexec.cfg block")
    p.set_defaults(run=cmd_remove)

    p = rs.add_parser("config", help="the rates (samples a second, 0 = every frame) in 3DHeat\\recorder.lua")
    common(p)
    p.add_argument("--rate", choices=list(recorder.PRESETS))
    for k in RATE_ARGS:
        p.add_argument("--" + k.replace("_", "-"), dest=k, type=float, help=recorder.RATES[k][1])
    p.add_argument("--auto", choices=("on", "off"), help="lower a rate by itself while the recorder costs too much")
    p.add_argument("--budget-ms", type=float, help="the recorder's time a frame that auto keeps to (default 1.0)")
    p.set_defaults(run=cmd_config)

    p = rs.add_parser("convert", help="finished missions into .3dheat matches")
    common(p)
    p.add_argument("files", nargs="*", help="one mission's .h3r files (default: every finished mission not converted yet)")
    p.add_argument("-o", "--out", help="output folder (default: the 3DHeat recordings folder)")
    p.add_argument("--all", action="store_true", help="convert again the ones converted before")
    p.add_argument("--delete-raw", action="store_true", help="delete the .h3r files once converted (the .3dheat keeps every line)")
    p.set_defaults(run=cmd_convert)

    p = rs.add_parser("watch", help="convert each mission as it ends, until stopped")
    common(p)
    p.add_argument("-o", "--out")
    p.add_argument("--every", type=float, default=20.0, help="seconds between looks (default 20)")
    p.add_argument("--delete-raw", action="store_true")
    p.set_defaults(run=cmd_watch)

    p = rs.add_parser("inventory", help="what DCS offered in the newest recordings (to compare after a DCS update)")
    common(p)
    p.set_defaults(run=cmd_inventory)
