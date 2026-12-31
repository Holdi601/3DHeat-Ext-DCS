# 3DHeat DCS: DCS World maps as 3D levels

**What is it?** A theatre is DCS World's word for a map: a region of the
world you fly over. This tool turns the ground of one theatre, read from your
own DCS install, into a 3D model you can fly over in the
[3DHeat](https://github.com/Holdi601/3DHeat) viewer.

**Why would I use it?** To see your DCS flights over the game's own map -
its hills, coast, airfields, roads and towns - instead of today's earth.

**Example:** `heat3d-dcs-maps level <theatre> -o levels` -> `levels/<theatre>.glb`
(the 3D level) + `levels/<theatre>.json` (where it lies on the earth, its
towns and airfields).

![From a DCS install to a 3DHeat level](docs/assets/img/flow.svg)

**Documentation:** [holdi601.github.io/3DHeat-Ext-DCS](https://holdi601.github.io/3DHeat-Ext-DCS/), a page per
command with step-by-step use and example output. Part of
[3DHeat](https://github.com/Holdi601/3DHeat) ([documentation](https://holdi601.github.io/3DHeat/)).

Each game reader is its own small project with its own licence file, releases
and issue tracker, so it can be installed, updated, maintained - or withdrawn
on a rights holder's request - on its own, without affecting the viewer or the
other tools.

The levels it writes stay on your machine.

## The flight recorder

The same tool also records your DCS missions, read-only, with more than a Tacview recording holds: every unit's
place for its whole life, every event, your aircraft every frame with every cockpit value, and in single-player and
on your own server every unit's health, fuel, ammunition, sensors, targets and tasks. Each mission becomes one
`.3dheat` file. `heat3d-dcs-maps recorder install` (every unit's full state: add `--deep`, or the switch in the window; off by default), then fly; see [Flight recorder](docs/recorder.md).

## In 3DHeat

Install it from the Games page of 3DHeat: 3DHeat installs it and runs it for you. The manifest
[`plugin.json`](plugin.json) in this repository, also beside the program in every release, tells 3DHeat
what the tool does, which games it is for and how to call it.

## The standalone program

No Python needed: download the file for your system from the
[latest release](https://github.com/Holdi601/3DHeat-Ext-DCS/releases/latest)
(`heat3d-dcs-<version>-windows-x64.zip` for Windows,
`heat3d-dcs-<version>-linux-x64.tar.gz` for DCS World under Proton or Wine on
Linux), check it against `SHA256SUMS`, unpack it and start `heat3d-dcs`. Its
window finds your DCS World install, says what is missing, lists the theatres
that are new or changed since the last extraction and extracts the ones you
pick into the 3DHeat levels folder, and asks before it updates itself.
`heat3d-dcs --help` lists its commands (every command below runs through it
too). The 3DHeat app's Extractors panel can install and update it for you. See
[The standalone program](https://holdi601.github.io/3DHeat-Ext-DCS/#the-standalone-program-no-python-needed).

The window walks through four steps (find the game, choose, work, done) in the 3DHeat look, dark or light. On Windows the program opens only its window, with no console window; in a terminal it prints as usual, and `heat3d-dcs-cli.cmd` in the same folder makes the terminal wait for it and pass on its exit code.

## Quick start for new users (Python)

You need: Windows, [Python](https://www.python.org/downloads/) 3.10 or later
("Add python.exe to PATH" ticked in its installer), DCS World installed (found
by itself from the registry, the Steam libraries and the usual folders), and
about 800 MB of disk space for a whole Caucasus. No Git is needed.

1. Install the tool (one line, in PowerShell or a command prompt):

   ```bash
   python -m pip install https://github.com/Holdi601/3DHeat-Ext-DCS/archive/refs/tags/v0.3.0.zip
   ```

2. List the theatres, then export one (a DCS folder that is not found needs
   `--dcs "<DCS World folder>"`, the one holding `Mods\terrains`):

   ```bash
   heat3d-dcs-maps list
   heat3d-dcs-maps level Caucasus -o levels
   ```

   A large theatre (above 30 million vertices, as `list` shows) stops and asks
   for a region: `heat3d-dcs-maps level <theatre> --around <lat> <lon> 12 -o levels --name <name>`
   writes a square 12 km either side of a point.
3. The output is `levels\Caucasus.glb` (the level, about 710 MB) and
   `levels\Caucasus.json` beside it (where it lies on the earth, its towns and
   airfields); the whole Caucasus takes about 3 minutes.
4. Open it in the [3DHeat viewer](https://github.com/Holdi601/3DHeat#quick-start):
   download the viewer (**Code -> Download ZIP**, unpack) and double-click
   `start.bat`; it offers to install [Node.js](https://nodejs.org/) when it is
   missing and opens Chrome or Edge at `http://127.0.0.1:5273`. There,
   **Background / level -> 3D model...** and pick the `.glb`; **Captured
   colour** in the same panel shows the ground classes.

When a new release is out, the tool says so when it starts, shows its notes
and asks: update now, later, or skip this version. It updates without asking
only when you chose that: `--auto-update` (this run), the standalone window's
*Update automatically*, or `HEAT3D_AUTO_UPDATE=1`. `python -m heat3d_ext_dcs.update`
updates on request; `HEAT3D_NO_UPDATE=1` switches the check off.

## Install from a checkout

New to the command line? Read [Before you start](https://holdi601.github.io/3DHeat-Ext-DCS/before-you-start.html) first.

1. Install Python 3.10 or later, and DCS World.
2. `git clone https://github.com/Holdi601/3DHeat-Ext-DCS` (or download the
   ZIP) and open a terminal in that folder.
3. Install the command and list your theatres:

```bash
python -m pip install -e .        # installs the heat3d-dcs-maps command
heat3d-dcs-maps list              # the theatres installed, and whether each can be read
```

You should see one line per installed theatre: its name, its size, and `readable`.

![list on a synthetic install](docs/assets/img/list.svg)

## Commands

| Command | Does | Page |
|---|---|---|
| `list [--dcs FOLDER]` | the theatres installed, and whether each can be read | [list](https://holdi601.github.io/3DHeat-Ext-DCS/list.html) |
| `level <theatre> -o <folder>` | one theatre's ground, sea and buildings as a `.glb` level | [level](https://holdi601.github.io/3DHeat-Ext-DCS/level.html) |
| `towns <theatre>` | the theatre's place names, with DCS coordinates, as JSON | [towns](https://holdi601.github.io/3DHeat-Ext-DCS/towns.html) |
| `ranges -o <file>` | a catalogue of weapon and sensor ranges from your own installation, for the match replay | [ranges](https://holdi601.github.io/3DHeat-Ext-DCS/ranges.html) |
| `catalog [-o <file>]` | every aircraft, helicopter, ground unit, ship and weapon of your installation (name, class, the model it is drawn with, its weapons), as `catalog.json` for the viewer's unit names and order (default `$HEAT3D_LEVELS/dcs/catalog.json`) | below |
| `models [-o <folder>] [--units A,B] [--only air,static] [--force] [--no-textures]` | every unit's model of your installation as a local model pack for the viewer (default `$HEAT3D_LEVELS/model-packs/dcs`): one `.glb` per model at three levels of detail, with the parts the viewer moves | below |
| `fit <recording>` | find a theatre's projection from a recording | [fit](https://holdi601.github.io/3DHeat-Ext-DCS/fit.html) |

```bash
heat3d-dcs-maps level <theatre> -o levels                                      # a whole (small) theatre
heat3d-dcs-maps level <theatre> --around <lat> <lon> 12 -o levels --name <name>  # 12 km either side of a point
heat3d-dcs-maps towns <theatre>                                                # its place names
heat3d-dcs-maps ranges -o ranges.json                                          # weapon and sensor ranges
heat3d-dcs-maps catalog                                                        # unit and weapon catalogue
heat3d-dcs-maps models                                                         # the units' models as a model pack
```

`<theatre>` is the name `list` prints. The install is found from the
registry, the Steam libraries and the usual folders; `--dcs <folder>` (the
one holding `Mods\terrains`) or the `DCS_PATH` environment variable say
where it is otherwise. Exit status: 0 done; 1 failed (or too large, or for
`fit` a poor fit); 2 nothing found.

| `level` option | Does |
|---|---|
| `-o`, `--out FOLDER` | where `<name>.glb` and `<name>.json` go (required) |
| `--dcs FOLDER` | the DCS World folder (also for `list` and `towns`) |
| `--name NAME` | the level's name (default: the theatre's) |
| `--around LAT LON KM` / `--bounds X0 Z0 X1 Z1` | only a square around a point / a box in DCS metres |
| `--cell M` | thin the mesh to *M* metres (default 0: the game's own triangles) |
| `--max-gb GB` | a whole theatre in at most about this many GB: detail where it matters, the biggest things first |
| `--seabed`, `--no-water` | keep the sea floor; leave out the flat sea |
| `--objects models\|boxes\|none` | the placed objects as the theatre's own models in their levels of detail (default), buildings as boxes, or none |
| `--no-trees`, `--no-buildings` | leave out the trees and bushes; leave out every object (`--objects none`) |
| `--force` | export a very large theatre whole at full detail |
| `--projection LON0 FE FN` | Transverse Mercator constants for a theatre this tool does not know (see `fit`) |

Every option, as the program prints it: [Command reference](https://holdi601.github.io/3DHeat-Ext-DCS/cli-reference.html).

### Models

`models` reads the unit list as `catalog` does, finds each unit's model
(`.edm`, and the levels of detail its `.lods` names) under the install's
`Bazar\World\Shapes`, `CoreMods` and `Mods` and the mods in Saved Games, and
writes a model pack the viewer draws in place of its figures:

- the model at rest: every animation argument at 0 (wheels down for ground
  units, gear up and canopy closed for aircraft), with what a visibility switch
  hides at rest left out (muzzle flash, damaged pieces, rotor blur);
- the parts the viewer moves: a ground unit's turret (argument 0) and gun
  (argument 1) with their pivots, its wheels and tracks, a helicopter's rotors
  (the nodes arguments 40, 41 or 37 turn through a full turn): the widest
  `rotor`, the others `rotor.20`, `rotor.40`, each with node extras
  `{joint: "spin", pivot, axis, diameter}`; blades a model shows only stopped
  (behind a blur disc from 0 up) are drawn;
- an aircraft's or helicopter's retractable landing gear (arguments 0, 3 and
  5) as a part of its own, `gear`, posed down with its doors open, with node
  extras `{retract: true, pivot}` (the top centre of the gear's box) and
  `gear: "retract"` in the pack's index; the hull keeps the gear bays shut;
- the weapons (missiles, rockets, bombs, drop tanks) as units of domain
  `missile` under the type names recordings give them (`AIM_120C`, `Mk-82`),
  `--no-weapons` to leave them out;
- people (domain `person`): the infantry with their weapons, the shoulder-launched
  missile crews (`manpads`) and the ejected crews (`aircrew`, named by their model
  as recordings do), with their joints (`rig` format 1: `points` in metres in the
  model's frame, `armed`) read from the soldier's skeleton, so 3DHeat makes them
  walk, crouch, lie and aim. A soldier the game shows in one fixed pose (kneeling,
  or beside a launcher on the ground) has no joints; `movingAs` names the soldier
  of the pack drawn in its place while it moves. The deck crew of the carriers is
  kept packed by the game and left out;
- static objects (buildings, barriers, containers, cargo, FARP pieces,
  markers...) with `kind` and `type` `static`, so the viewer can tell them
  from units;
- the collision shells as hit regions under `dm`;
- the game's own levels of detail: `lod0` is the finest level whole, never
  simplified (every piece shown at rest; crew figures, light and effect
  sprites left out), `lod1` the game's next level, `lod2` the game's coarsest
  level with 600 to 8,000 triangles (the far level, drawn for every distant
  unit). They come from the `.lods` chain (one file per level) and from the
  level-of-detail nodes inside a model (the child the game shows at that
  distance). Where the game has no such level the pack simplifies one: `lod2`
  from the coarsest level down to 8,000 triangles; `lod1` from `lod0` (12,000
  triangles, ships 30,000) when the game's next level is missing or far too
  coarse (a MiG-29 drawn whole to 15 km, then 2,600 triangles). Each level's
  extras say which file it is (`source`) and whether it was simplified
  (`simplified`);
- a part over 65,000 vertices split for the viewer (`hull`, `hull.2`, ...; a
  jointed part's pieces carry its joint), and each double-sided face (the same
  corners both ways) kept once, the side facing out;
- base colours: one primitive per material, each with `TEXCOORD_0`, `COLOR_0`
  (the material's colour, its texture's average, for far or untextured draws)
  and a glTF material whose `baseColorTexture` is the material's diffuse
  texture (slot 0), found where the game finds it (the model's module first,
  then `Bazar`; loose files and `.zip` archives; DDS, TGA, PNG, BMP) and
  embedded once per file (JPEG, PNG where the alpha is used; at most 1,024
  pixels a side and about 3 MB of images a unit, the least used scaled down
  first), shared by the three levels. A unit's `default` livery replaces the
  textures it names; without one the model's own textures show. Glass is
  `BLEND`, alpha-tested surfaces (nets, grilles, foliage) `MASK` and
  double-sided; material extras give `kind` (`paint`, `glass`, `emissive`,
  `track`, `decal`). A texture not found or not readable leaves its material
  the colour alone (counted in the run's output). Wing vapour and the inner
  frame a damaged airframe shows are left out. The full level (`lod0`) also
  carries the material's normal map (`normalTexture`; the game's maps are
  DirectX-style, so green is flipped to glTF's, and two-channel maps get their
  blue rebuilt) and its `_RoughMet` map (`metallicRoughnessTexture`: R ambient
  occlusion, also `occlusionTexture`, G roughness, B metal - the game's own
  order), JPEG at most 512 pixels a side and about 2 MB a unit; `lod1` and
  `lod2` draw the same materials without them. Older models' specular maps are
  not read. `--no-textures` writes geometry only;
- positions in metres, x forward, y up, z right.

Units that share a model share one file (the others are its aliases). A run
skips models that have not changed since the last one; `--force` rewrites
them, `--only` limits a run to some domains or classes (`air`, `heli`,
`ground`, `sea`, `person`, `static`, `mbt`...). A file that is not an
EDM model this reader opens is skipped and listed at the end, and packed
databases (`*.edce`) are never opened, so units defined only there have no
model. The pack stays on your machine.

## What comes out

`<out>/<name>.glb` (a glTF binary level) and `<name>.json` beside it. Levels
are not match files: the viewer's one-file-a-match container
([One file a match (.3dheat)](https://holdi601.github.io/3DHeat/container.html))
holds the telemetry you load on top.

| Part | What it is |
|---|---|
| `ground:<Level>` | the terrain's own triangles, coloured by what the game draws over each |
| `water:<Level>` | every triangle the game marks as under the sea, laid flat at sea level |
| `props:<Level> <model>` | one of the theatre's models (house, hangar, bridge, fence, pole...) in its levels of detail, every placement an instance (`EXT_mesh_gpu_instancing`) |
| `plants:<Level> <model>` | the same for a tree or bush |
| `structure:<Level>` | buildings whose model the theatre's files do not hold, as boxes (every building with `--objects boxes`) |

The placed objects come from the theatre's own model files in your install (`Models/<set>/<set>.ref` and `.ref.m5`,
`SurfaceDetails/*.ref`): each model once per level of detail, finest first (`extras.lods`), with the distances the
game switches at (`extras.lodDistances`, from the `.m5`), so the viewer's Level detail *Full* draws the game's finest
shape everywhere. Colours per vertex come from the models' own textures (read for the colour, never embedded).
Details: [The level files: Objects](https://holdi601.github.io/3DHeat-Ext-DCS/output.html#objects).

The natural ground (land, field, forest, rock, beach, town, seabed) takes the land's own colour: per vertex in
`COLOR_0` and as one JPEG over the ground's box (at most 4,096 pixels a side) with `TEXCOORD_0`. The colour is the
theatre's land tiles where it ships them (`vfstextures/LandTextures<Season>.zip`: Caucasus, 39 m a pixel at best),
else its clipmaps (`clipmaps/colortexture/<set>/*.clipmap`: every other theatre; the summer sets, down to 1 m a
pixel where the theatre has them). Runways, roads, rails and inland water keep their class colours.
`--class-colours` keeps the class colours everywhere.

The colours show with **Captured colour** in the viewer's Background / level panel:

| Class | Colour | From the game's overlay |
|---|---|---|
| runway | near black | `Runway` - runways, taxiways and aprons |
| road | dark grey | `Road` |
| rail | brown | `Rail` |
| town | brick red | `Town`, `Building` |
| water | blue | `River`, `Lake` (inland water, drawn as ground) |
| beach | sand | `Beach` |
| rock | grey | `Rock` |
| field | light green | `Field`, `Grass` |
| forest | dark green | `Forest`, `Trees` |
| land | khaki | none of these |
| seabed | slate blue | only with `--seabed` |

**Coordinates** are DCS's own world metres: x north, y up, z east, the same
as the glTF axes. Telemetry in DCS metres - the 3DHeat Watcher's DCS hook
writes exactly that - lands on the level with no placement step.
`<name>.json` carries the theatre's projection, the level's corners in
latitude and longitude, and its towns, airfields and buildings: see
[The level files](https://holdi601.github.io/3DHeat-Ext-DCS/output.html).

## The 3DHeat tools

| Tool | What it does | Code | Docs |
|---|---|---|---|
| 3DHeat viewer | shows the data: heatmaps, race analysis, match review | [3DHeat](https://github.com/Holdi601/3DHeat) | [docs](https://holdi601.github.io/3DHeat/) |
| GameFiles | levels and courses from a game's own files | [3DHeat-GameFiles](https://github.com/Holdi601/3DHeat-GameFiles) | [docs](https://holdi601.github.io/3DHeat-GameFiles/) |
| GameCapture | lap telemetry, and levels rebuilt from gameplay video | [3DHeat-GameCapture](https://github.com/Holdi601/3DHeat-GameCapture) | [docs](https://holdi601.github.io/3DHeat-GameCapture/) |
| Unreal Exporter | an Unreal Editor plugin: a level as one `.glb` | [3DHeat-UnrealExporter](https://github.com/Holdi601/3DHeat-UnrealExporter) | [docs](https://holdi601.github.io/3DHeat-UnrealExporter/) |
| CS2 | Counter-Strike 2 demos and maps | [3DHeat-CS2](https://github.com/Holdi601/3DHeat-CS2) | [docs](https://holdi601.github.io/3DHeat-CS2/) |
| Watcher | records what games publish while you play | [3DHeat-Watcher](https://github.com/Holdi601/3DHeat-Watcher) | [docs](https://holdi601.github.io/3DHeat-Watcher/) |
| Ext-WarThunder | War Thunder replays | [3DHeat-Ext-WarThunder](https://github.com/Holdi601/3DHeat-Ext-WarThunder) | [docs](https://holdi601.github.io/3DHeat-Ext-WarThunder/) |
| Ext-WoT | World of Tanks replays | [3DHeat-Ext-WoT](https://github.com/Holdi601/3DHeat-Ext-WoT) | [docs](https://holdi601.github.io/3DHeat-Ext-WoT/) |
| Ext-WoWs | World of Warships replays | [3DHeat-Ext-WoWs](https://github.com/Holdi601/3DHeat-Ext-WoWs) | [docs](https://holdi601.github.io/3DHeat-Ext-WoWs/) |
| Ext-Squad | Squad server demos | [3DHeat-Ext-Squad](https://github.com/Holdi601/3DHeat-Ext-Squad) | [docs](https://holdi601.github.io/3DHeat-Ext-Squad/) |
| Ext-DCS | DCS World maps as 3D levels | [3DHeat-Ext-DCS](https://github.com/Holdi601/3DHeat-Ext-DCS) | [docs](https://holdi601.github.io/3DHeat-Ext-DCS/) |
| Ext-IL2 | IL-2 Sturmovik maps as 3D levels | [3DHeat-Ext-IL2](https://github.com/Holdi601/3DHeat-Ext-IL2) | [docs](https://holdi601.github.io/3DHeat-Ext-IL2/) |
| Ext-Dota | the Dota 2 map from your own install as a 3D level | [3DHeat-Ext-Dota](https://github.com/Holdi601/3DHeat-Ext-Dota) | [docs](https://holdi601.github.io/3DHeat-Ext-Dota/) |
| Ext-DotaReplay | Dota 2 replays | [3DHeat-Ext-DotaReplay](https://github.com/Holdi601/3DHeat-Ext-DotaReplay) | [docs](https://holdi601.github.io/3DHeat-Ext-DotaReplay/) |
| Ext-Riot | League of Legends and VALORANT replays (what they carry unencrypted) | [3DHeat-Ext-Riot](https://github.com/Holdi601/3DHeat-Ext-Riot) | [docs](https://holdi601.github.io/3DHeat-Ext-Riot/) |
| Ext-Forza | Forza courses, races and cars from your own install | [3DHeat-Ext-Forza](https://github.com/Holdi601/3DHeat-Ext-Forza) | [docs](https://holdi601.github.io/3DHeat-Ext-Forza/) |
| Ext-Battlefield | Battlefield levels (Frostbite) as 3D levels | [3DHeat-Ext-Battlefield](https://github.com/Holdi601/3DHeat-Ext-Battlefield) | [docs](https://holdi601.github.io/3DHeat-Ext-Battlefield/) |
| Ext-BeamNG | BeamNG.drive courses | [3DHeat-Ext-BeamNG](https://github.com/Holdi601/3DHeat-Ext-BeamNG) | [docs](https://holdi601.github.io/3DHeat-Ext-BeamNG/) |
| Ext-ACRally | Assetto Corsa Rally stages as courses | [3DHeat-Ext-ACRally](https://github.com/Holdi601/3DHeat-Ext-ACRally) | [docs](https://holdi601.github.io/3DHeat-Ext-ACRally/) |
| Ext-Reforger | Arma Reforger worlds (Enfusion) as 3D levels | [3DHeat-Ext-Reforger](https://github.com/Holdi601/3DHeat-Ext-Reforger) | [docs](https://holdi601.github.io/3DHeat-Ext-Reforger/) |
| Ext-R6 | Rainbow Six Siege match replays | [3DHeat-Ext-R6](https://github.com/Holdi601/3DHeat-Ext-R6) | [docs](https://holdi601.github.io/3DHeat-Ext-R6/) |

## What the reader reads

The reader reads data files of your own DCS World installation on your
computer ([How the files are
read](https://holdi601.github.io/3DHeat-Ext-DCS/reading.html)). It changes
nothing in the game and talks to no server.

Nothing from the game is shipped or redistributed: no game files, no game
code, no DLLs; the tests build every file they read. The levels it writes stay
on your machine.

3DHeat DCS is not affiliated with or endorsed by Eagle Dynamics. DCS World and
related names and trademarks belong to their owners.

Rights holders: open an issue at
[github.com/Holdi601/3DHeat-Ext-DCS/issues](https://github.com/Holdi601/3DHeat-Ext-DCS/issues) -
we respond quickly and remove anything on request.

## Licence and sources

MIT ([`LICENSE`](LICENSE)). Needs numpy (BSD-3-Clause) and, for `models`,
fast-simplification (MIT); `fit` on a `.parquet` needs pyarrow (Apache-2.0). Written for this project. The
projection constants are facts published by pydcs
(github.com/pydcs/dcs, `dcs/terrain/*/projection.py`); only the numbers were
taken. The projection is Krüger's series as C. F. F. Karney gives it
("Transverse Mercator with an accuracy of a few nanometers", Journal of
Geodesy 85, 2011). No code was taken from any other project.
