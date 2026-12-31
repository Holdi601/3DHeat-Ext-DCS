"""
The standalone app's description of this tool (app/spec.py): the DCS World
install it reads, its theatres as maps (new ones after an update or a new
terrain module are found by app/manifest.py), and how one theatre becomes a
level; and the install's other content: the catalogue (aircraft, ground units,
ships, weapons) and the model pack, with the item ids the install holds, so a
new module's units are noticed too. `python -m heat3d_ext_dcs.standalone_spec`
runs the app from a checkout; the release executables run the same.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from . import __version__
from .app.spec import Check, GameSpec, Input, MapSource, Spec, Task

#: A theatre above `cli.LARGE` vertices at full detail fills this many GB for a one-click export (`level --max-gb`).
MAX_GB = 1.8


def _find(given: str | None) -> Path | None:
    from .install import find

    return find(given)


def _theatres(dcs: Path):
    from .install import theatres

    return [t for t in theatres(dcs) if t.surface is not None]


def _maps(dcs: Path) -> list[MapSource]:
    out = []
    for t in _theatres(dcs):
        sources = [t.surface] + [p for p in (t.scene, t.towns) if p is not None and p.is_file()]
        out.append(MapSource(t.name, t.name, sources))
    return out


def _level_id(theatre: str) -> str:
    """The level name the theatre's layouts and recordings use ("GermanyCW" for the GermanyColdWar folder)."""
    from .layouts import _theatre_id

    return _theatre_id(theatre)


def _extract(dcs: Path, m: MapSource, out: Path, log) -> list[Path]:
    from . import cli
    from .level import estimate_vertices
    from .surface5 import Surface5

    argv = ["level", m.id, "-o", str(out), "--dcs", str(dcs)]
    with Surface5(m.sources[0]) as s:
        need = estimate_vertices(s, None)
    if need > cli.LARGE:
        log(f"{m.id}: {need / 1e6:.0f} M vertices at full detail; made to fit {MAX_GB:g} GB")
        argv += ["--max-gb", str(MAX_GB)]
    code = cli.main(argv)
    if code != 0:
        raise RuntimeError(f"heat3d-dcs-maps level exited {code}")
    # The theatre's airbases, runways and parking stands, named by the theatre's level id ("SinaiMap" for
    # Sinai); a theatre without any is not an error. A layouts file already there is kept: `layouts` also
    # rewrites the layouts of every area level of the theatre, which a new extract must not touch.
    layouts = out / f"{_level_id(m.id)}.layouts.json"
    if not layouts.is_file():
        cli.main(["layouts", m.id, "-o", str(out), "--dcs", str(dcs)])
    return [p for p in (out / f"{m.id}.glb", out / f"{m.id}.json", layouts) if p.is_file()]


def _existing(out: Path, m: MapSource) -> list[Path]:
    """What an untracked entry already has. A theatre: its whole-map level, or the area levels made before
    the manifest (`<theatre>/r1/...glb`, `hybrid/<theatre>_*.glb`, also under its level id); the airbase
    layouts alone are not a level. Content: the catalogue, or the model pack's index."""
    kind = getattr(m, "kind", "map")
    if kind == "catalog":
        return [out / "catalog.json"]
    if kind == "models":
        return [out.parent / "model-packs" / "dcs" / "model-pack.json"]
    found = [out / f"{m.id}.glb"]
    for name in dict.fromkeys((m.id, _level_id(m.id))):
        folder = out / name
        if folder.is_dir():
            found += sorted(folder.rglob("*.glb"))[:1]
        if (out / "hybrid").is_dir():
            found += sorted((out / "hybrid").glob(f"{name}_*.glb"))[:1]
    return found


# ------------------------------------------------------------------ catalogue and model pack


def _extra() -> list[Path]:
    from .ranges import saved_games

    return saved_games()


def _content_sources(dcs: Path) -> list[Path]:
    """The files the catalogue and the model pack are made from, as the manifest tracks them: every
    module's and asset pack's `entry.lua` (a new module brings a new one) and the unit type list."""
    from .ranges import _mods

    files = [mod / "entry.lua" for mod in _mods(dcs, _extra())]
    files.append(dcs / "Scripts" / "Database" / "wsTypes.lua")
    return sorted({p for p in files if p.is_file()}, key=lambda p: p.as_posix().lower())


def _content(cid: str, title: str, sources: list[Path], kind: str, note: str = "") -> MapSource:
    m = MapSource(cid, title, sources, note)
    m.kind = kind  # the kit's MapSource has `kind` since the content contract; set either way
    return m


def _contents(dcs: Path) -> list[MapSource]:
    src = _content_sources(dcs)
    return [
        _content("catalog", "Aircraft, ground units, ships and weapons (catalogue)", src, "catalog",
                 "catalog.json: every unit and weapon of the install and its mods"),
        _content("models", "Unit models (model pack)", src, "models",
                 "model-packs/dcs: each unit's own model, for the viewer's figures"),
    ]


def _extract_content(dcs: Path, m: MapSource, out: Path, log) -> list[Path]:
    from . import cli

    kind = getattr(m, "kind", "")
    if kind == "catalog":
        path = out / "catalog.json"
        code = cli.main(["catalog", "-o", str(path), "--dcs", str(dcs)])
        if code != 0:
            raise RuntimeError(f"heat3d-dcs-maps catalog exited {code}")
        return [path]
    if kind == "models":
        pack = out.parent / "model-packs" / "dcs"
        before = {p: p.stat().st_mtime_ns for p in pack.glob("*.glb")} if pack.is_dir() else {}
        code = cli.main(["models", "-o", str(pack), "--dcs", str(dcs)])
        if code != 0:
            raise RuntimeError(f"heat3d-dcs-maps models exited {code}")
        # Models already up to date are kept, not rewritten: the files written are the new or changed ones.
        written = [p for p in sorted(pack.glob("*.glb")) if before.get(p) != p.stat().st_mtime_ns]
        return [p for p in [pack / "model-pack.json"] + written if p.is_file()]
    raise ValueError(f"no such content: {m.id}")


def _catalog_items(dcs: Path) -> dict[str, list[str]]:
    """The unit and weapon ids the install holds (the ids `catalog` writes), by kind."""
    from .gear import build

    got: dict[str, set[str]] = {}
    for it in build(dcs, _extra()):
        got.setdefault(it["kind"], set()).add(it["id"])
    return {k: sorted(v) for k, v in sorted(got.items())}


def _build(dcs: Path) -> str | None:
    try:
        text = (dcs / "autoupdate.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = re.search(r'"version"\s*:\s*"([^"]+)"', text)
    return found.group(1)[:40] if found else None


def _checks(found: dict, levels: Path) -> list[Check]:
    dcs = found.get("dcs")
    if dcs is None:
        return []
    n = len(_theatres(dcs))
    return [Check(
        "theatres", "Theatres with a version-5 terrain", n > 0,
        f"{n} found under Mods/terrains" if n else "none found under Mods/terrains (no terrain this reader reads)",
    )]


def _content_hooks(**hooks) -> dict:
    """The content contract's GameSpec fields, those the kit in this checkout has (all of them once synced)."""
    have = {f.name for f in dataclasses.fields(GameSpec)}
    return {k: v for k, v in hooks.items() if k in have}


# ------------------------------------------------------------------ the flight recorder

TOOL = "heat3d-dcs-maps"


def _recordings(levels: Path) -> str:
    from .recorder import default_out

    return str(default_out())


_OUT = Input("out", "Where the recorded missions go", "folder", default=_recordings)


def _rate_choices() -> list[tuple[str, str]]:
    from .recorder import PRESETS

    return list(PRESETS.items())


TASKS = [
    Task("rec-install", "Set up the DCS flight recorder",
         [Input("rate", "How often it records", "choice", default="auto", choices=_rate_choices(),
                hint="As fast as DCS allows: it measures its own cost and slows down by itself if DCS would."),
          Input("deep", "Also every unit's health, fuel, ammo and targets (single-player and your own server)", "choice",
                default="no", choices=[("no", "No"), ("yes", "Yes")],
                hint="You still pass DCS's multiplayer integrity check: this only adds two lines to your own "
                     "Saved Games\\DCS\\Config\\autoexec.cfg, never to DCS's files.")],
         lambda v, levels: [TOOL, "recorder", "install", "--rate", v.get("rate") or "auto",
                            "--deep" if v.get("deep") == "yes" else "--no-deep"],
         help="puts the recorder into your Saved Games DCS folder. It only reads; it changes nothing in a mission. "
              "Start DCS after this.", kind="quick", action="Set up"),
    Task("rec-watch", "Record DCS missions",
         [_OUT],
         lambda v, levels: [TOOL, "recorder", "watch", "-o", v["out"]],
         help="DCS records while you fly; this turns each mission into one 3DHeat file when it ends", kind="live",
         action="Start"),
    Task("rec-convert", "Convert recorded DCS missions now", [_OUT],
         lambda v, levels: [TOOL, "recorder", "convert", "-o", v["out"]],
         help="every finished mission not converted yet", action="Convert"),
    Task("rec-status", "Is the DCS recorder set up?", [],
         lambda v, levels: [TOOL, "recorder", "status"], kind="quick", action="Check"),
    Task("rec-remove", "Take the recorder out of DCS", [],
         lambda v, levels: [TOOL, "recorder", "remove"],
         help="deletes its files and its line in Export.lua; your recordings stay", kind="quick", action="Remove"),
]

SPEC = Spec(
    id="heat3d-dcs",
    name="3DHeat DCS",
    repo="Holdi601/3DHeat-Ext-DCS",
    version=__version__,
    tools={"heat3d-dcs-maps": "heat3d_ext_dcs.cli:main"},
    default_tool="heat3d-dcs-maps",
    description="DCS World theatres as 3D levels for the 3DHeat viewer",
    module="heat3d_ext_dcs.standalone_spec",
    games=[GameSpec(
        key="dcs", label="DCS World", find=_find, subdir="dcs", build=_build,
        maps=_maps, extract=_extract,
        existing_outputs=_existing,
        output_version="0.18.0",
        platforms=("windows-x64", "linux-x64"),
        **_content_hooks(contents=_contents, extract_content=_extract_content, catalog_items=_catalog_items),
    )],
    checks=_checks,
    tasks=TASKS,
    tray=True,
    min_free_gb=5.0,
    notice="Not affiliated with or endorsed by Eagle Dynamics.",
)

if __name__ == "__main__":
    from . import update
    from .app.entry import main

    raise SystemExit(main(SPEC, apply_source=update.apply))
