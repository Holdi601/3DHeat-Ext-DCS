---
title: "Building a level: level"
nav_order: 3
---

# Building a level: `level`

```text
heat3d-dcs-maps level <theatre> -o <folder> [--dcs FOLDER] [--name NAME]
                      [--around LAT LON KM | --bounds X0 Z0 X1 Z1] [--cell M]
                      [--seabed] [--no-water] [--objects models|boxes|none]
                      [--no-trees] [--no-buildings] [--force]
                      [--max-gb GB [--max-placed N] [--used PATH]]
                      [--projection LON0 FE FN]
```

## Step by step

New to the command line? Read [Before you start](before-you-start.md) first.

1. Find the theatre's folder name with [`list`](list.md).
2. For a small theatre, build it whole: `heat3d-dcs-maps level <theatre> -o levels`.
3. For a large one, pick a region: `--around <lat> <lon> <km>` (a square that
   many km either side of a point) or `--bounds X0 Z0 X1 Z1` in DCS metres.
   Name it with `--name`.
4. The command prints the tiles as it reads them, the triangle count, the
   file written, and how many of the theatre's towns land on the ground - a
   check of the projection that should read "N of N".
5. Load `<folder>/<name>.glb` in the viewer's Background / level panel and turn on
   **Captured colour** to see the ground classes.

![level on a synthetic install](assets/img/level.svg)

A region of the same synthetic theatre, by DCS metres:

![level with --bounds and --name](assets/img/level-bounds.svg)

## Options

| Option | Default | Does |
|---|---|---|
| `theatre` | - | the folder name under `Mods\terrains`, as `list` prints it (any case) |
| `-o`, `--out` | required | the folder to write `<name>.glb` and `<name>.json` into |
| `--dcs FOLDER` | found | the DCS World folder ([where it is found](list.md#where-the-install-is-found)) |
| `--name NAME` | the theatre's | the level's name, and its files' |
| `--around LAT LON KM` | - | only a square this many km either side of a point |
| `--bounds X0 Z0 X1 Z1` | - | only this box, in DCS metres (x north, z east) |
| `--cell M` | `0` | thin the mesh: every vertex within *M* metres becomes one (0: the game's own triangles) |
| `--seabed` | off | keep the sea floor as ground (by default it is left out) |
| `--no-water` | off | leave out the flat sea |
| `--objects` | `models` | the scene's placed objects: `models` draws houses, hangars, bridges, fences, poles, wires, trees and bushes as the theatre's own models in their levels of detail ([The level files](output.md#objects)); `boxes` draws the buildings as plain boxes (the look before 0.14.0); `none` leaves them out |
| `--no-trees` | off | with `--objects models`: leave out the trees and bushes (most of a theatre's placements) |
| `--no-buildings` | off | the same as `--objects none` |
| `--max-gb GB` | off | a whole theatre in at most about this many GB ([Size](#a-whole-theatre-that-loads)); 1.8 is what the program's own window uses for the big ones |
| `--max-placed N` | `20000000` | with `--max-gb`: how many placed things at most |
| `--used PATH` | | with `--max-gb`: more places of ground units, where the ground stays right: a folder of missions (`.miz`) or a table of `x`, `z` in DCS metres. Can be given more than once |
| `--force` | off | export a very large map whole at full detail |
| `--projection LON0 FE FN` | the theatre's | Transverse Mercator constants for a theatre this tool does not know ([fit](fit.md)) |

Every option, as the program prints it: [Command reference](cli-reference.md).

## Airbases, runways and parking (layouts)

`heat3d-dcs-maps layouts -o <levels folder>` writes each theatre's airbases as a
3DHeat layout: `<theatre>.layouts.json` in the levels folder, and
`<level>.layouts.json` beside each level of that theatre found below it, with
the airbases inside the level. The viewer draws them on the level (Objectives
panel, Tactics board) and names the airbases of a `.miz` read onto the board.

- **Airbases:** id and name from the theatre's `Radio.lua` and `Beacons.lua`,
  placed at the middle of their taxiways.
- **Runways:** from the landing beacons at both ends (where a runway has them).
- **Parking stands:** every stand that the missions in your install start an
  aircraft from (the `.miz` files under the DCS folder; only their `mission`
  table is read), placed where those missions put it.

Encrypted files are never opened. FARPs are a mission's own: they come with a
mission read onto the board, not with the theatre.

## Size

The game's mesh is adaptive - open sea in triangles kilometres across, coasts
and roads in a few metres. A small theatre is a few million triangles; the big
ones are tens of millions of vertices. Above 30 million vertices to read, `level`
stops (exit status 1) and asks for a region, a size to fill (`--max-gb 1.8`), a
thinner mesh (`--cell 50`) or `--force`.

### A whole theatre that loads

`--max-gb` makes a whole theatre fit a size instead of failing at it. It is what
the program uses for a big theatre when you pick it in the window.

- **Ground where units are:** within 2 km of every place the missions of your install
  put a vehicle or a static object or send a vehicle to, and within 2 km of an airfield,
  the ground stays within about 0.1 m of the game's. Tanks stand on it. Roads and
  towns are kept 25 times nearer to the game's ground than the open land. `--used` adds the places of your own missions or matches.
- **Ground elsewhere:** airfields and runways keep the game's own triangles. Everywhere else
  vertices are joined block by block, 50 m to 1,600 m wide: a block is as large as
  one vertex can stand for its ground within a tolerance. Mountains, shores, roads and towns stay fine; open desert
  gets a few large triangles. How far off that is, is in the `.json` (`thinned.off_m`).
- **Things on it:** at most `--max-placed`. Buildings and big things come first, and
  everything within 25 km of an airfield counts for more. Forests get thinner
  evenly. What was left out is counted in the `.json` (`objects.budget`).
- **A building without a model file** is a plain box.

For every fence and every tree, build a region.

The theatre's objects add to that: each model is stored once per level of detail, each placement as 28 bytes
(position and turn). A theatre places millions of trees; one `.glb` holds at most 4 GiB, and past it the trees are
left out first (with a message), then the other models (buildings back to boxes). A region keeps them all.

Exit status: 0 done; 1 failed or too large; 2 the install or the theatre was
not found (the theatres found are listed).

## Examples

```bash
heat3d-dcs-maps level <theatre> -o levels                                       # whole, full detail
heat3d-dcs-maps level <theatre> --around <lat> <lon> 12 -o levels --name Part   # a 24 km square
heat3d-dcs-maps level <theatre> --bounds 1000 2000 1390 2390 -o levels          # a box in DCS metres
heat3d-dcs-maps level <theatre> --max-gb 1.8 -o levels                          # whole, a size that loads
heat3d-dcs-maps level <theatre> --cell 50 -o levels                             # whole, thinned to 50 m
heat3d-dcs-maps level <theatre> --no-buildings --no-water -o levels             # the ground alone
heat3d-dcs-maps level <theatre> --around <lat> <lon> 5 --no-trees -o levels     # objects, no trees
```

What is in the files: [The level files](output.md).
