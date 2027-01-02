---
title: Command reference
nav_order: 90
---

# Command reference

Generated from the code by `tools/gen_docs_reference.py`: do not edit by hand.
The other pages explain each command step by step.

## `heat3d-dcs-maps`

```text
usage: heat3d-dcs-maps [-h] [--version]
                       {list,level,towns,fit,ranges,catalog,models,layouts,recorder} ...

DCS World theatres into 3DHeat levels

positional arguments:
  {list,level,towns,fit,ranges,catalog,models,layouts,recorder}
    list                the theatres installed, and whether each can be read
    level               one theatre's ground and sea as a .glb level
    towns               a theatre's place names with DCS coordinates, as JSON
    fit                 a theatre's projection from a recording holding x, z, lat and
                        lon
    ranges              weapon and sensor ranges from your own install, as JSON for
                        the match replay
    catalog             every aircraft, ground unit, ship and weapon of your install
                        -> catalog.json
    models              every unit's model of your install -> a local model pack
                        (model-packs/dcs)
    layouts             each theatre's airbases, runways and parking stands as 3DHeat
                        layouts
    recorder            the flight recorder: every unit, event and state of a mission,
                        read-only

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
```

## `list`

```text
usage: heat3d-dcs-maps list [-h] [--dcs DCS]

options:
  -h, --help  show this help message and exit
  --dcs DCS   the DCS World folder (the one holding Mods\terrains)
```

## `level`

```text
usage: heat3d-dcs-maps level [-h] -o OUT [--dcs DCS] [--name NAME] [--cell CELL]
                             [--around LAT LON KM | --bounds X0 Z0 X1 Z1] [--seabed]
                             [--no-water] [--objects {models,boxes,none}] [--no-trees]
                             [--no-buildings] [--class-colours] [--max-gb MAX_GB]
                             [--used PATH] [--max-placed MAX_PLACED] [--force]
                             [--projection LON0 FE FN]
                             theatre

positional arguments:
  theatre               the folder name under Mods\terrains, as list prints it

options:
  -h, --help            show this help message and exit
  -o, --out OUT         folder to write <name>.glb and <name>.json into
  --dcs DCS             the DCS World folder
  --name NAME           the level's name (default: the theatre's)
  --cell CELL           thin the mesh to this many metres (default 0: the game's own
                        triangles)
  --around LAT LON KM   only a square this many km either side of a point
  --bounds X0 Z0 X1 Z1  only this box, in DCS metres (x north, z east)
  --seabed              keep the sea floor as ground (default: left out)
  --no-water            leave out the flat sea
  --objects {models,boxes,none}
                        the scene's placed objects: the theatre's own models in their
                        levels of detail (default), buildings as plain boxes (the
                        earlier look), or none
  --no-trees            leave out the trees and bushes (with --objects models)
  --no-buildings        leave out the buildings of the theatre's scene (the same as
                        --objects none)
  --class-colours       colour the ground by class only, not with the land's own
                        colour where the theatre has it
  --max-gb MAX_GB       a whole theatre in at most about this many GB (1.8 loads
                        anywhere the page runs): the ground thinned where nothing is
                        lost, the biggest things and those near airfields kept
  --used PATH           with --max-gb: more places of ground units, where the ground
                        stays as the game has it: a folder of missions (.miz) or a
                        table of x, z in DCS metres (the install's own missions are
                        always read)
  --max-placed MAX_PLACED
                        with --max-gb: how many placed things at most (default
                        20000000)
  --force               export a very large map whole at full detail
  --projection LON0 FE FN
                        the theatre's Transverse Mercator constants, for one this tool
                        does not know (see fit)
```

## `towns`

```text
usage: heat3d-dcs-maps towns [-h] [--dcs DCS] theatre

positional arguments:
  theatre

options:
  -h, --help  show this help message and exit
  --dcs DCS   the DCS World folder
```

## `fit`

```text
usage: heat3d-dcs-maps fit [-h] recording

positional arguments:
  recording   .parquet, .jsonl or .csv with columns lat, lon, x, z (DCS metres)

options:
  -h, --help  show this help message and exit
```

## `ranges`

```text
usage: heat3d-dcs-maps ranges [-h] [-o OUT] [--dcs DCS] [--saved-games SAVED_GAMES]
                              [--no-saved-games]

options:
  -h, --help            show this help message and exit
  -o, --out OUT         the .json to write (default: ranges.json here)
  --dcs DCS             the DCS World folder
  --saved-games SAVED_GAMES
                        the DCS Saved Games folder whose Mods to read too (default:
                        found)
  --no-saved-games      read the install only, not mods in Saved Games
```

## Output

### Ground classes

The colour each class is drawn with (Captured colour in the viewer).

| Class | Colour (sRGB) |
|---|---|
| `land` | `#a0967c` |
| `forest` | `#49683a` |
| `field` | `#99a560` |
| `rock` | `#8c877f` |
| `beach` | `#dbcc9e` |
| `water` | `#3d72b7` |
| `town` | `#bc664f` |
| `rail` | `#604c42` |
| `road` | `#474747` |
| `runway` | `#191919` |
| `seabed` | `#546d87` |

### `<name>.glb` parts

Parts of the test level (each named `<part>:<Level>`): `ground`, `water` (a theatre whose scene has buildings adds `structure`).

### `<name>.json`

Top-level keys: `tool`, `version`, `written`, `theatre`, `level`, `source`, `coordinates`, `projection`, `bounds`, `bounds_latlon`, `region`, `cell`, `thinned`, `buildings_in_glb`, `seabed`, `tiles`, `triangles`, `classes`, `colours`, `ground_colour`, `towns_on_land`, `towns`, `airfields`, `buildings`, `objects`, `glb_bytes`, `seconds`.
