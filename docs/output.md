---
title: The level files
nav_order: 4
---

# The level files

A level is a 3D model of the ground; a theatre is DCS World's word for a map.

`<out>/<name>.glb` and `<name>.json` beside it.

| Part | What it is |
|---|---|
| `ground:<Level>` | the terrain's own triangles, coloured by what the game draws over each |
| `water:<Level>` | every triangle the game marks as under water, laid flat at sea level; a river or lake whose banks stand higher lies as high as its banks |
| `props:<Level> <model>` | one of the theatre's models (house, hangar, bridge, fence, pole, wire...) in its levels of detail, placed everywhere the game places it ([Objects](#objects)) |
| `plants:<Level> <model>` | the same for a tree or bush |
| `structure:<Level>` | buildings whose model the theatre's files do not hold, as boxes (all buildings with `--objects boxes`) |

The natural ground (land, field, forest, rock, beach, town, seabed) takes the land's own colour instead of its class
colour: per vertex in `COLOR_0` and as one JPEG over the ground's box (at most 4,096 pixels a side) with
`TEXCOORD_0`; the `.json` says so under `ground_colour` (with its source). The colour comes from the theatre's land
tiles where it ships them (`vfstextures/LandTextures<Season>.zip`: Caucasus) and from its clipmaps on every other
theatre (`clipmaps/colortexture`, the summer sets). Runways, roads, rails and inland water keep their class
colours. `level --class-colours` keeps the class colours everywhere.

![A synthetic theatre's level from above, coloured by ground class](assets/img/level-top.svg)

The colours are the classes below:

![Ground classes and their colours](assets/img/classes.svg)

The colours show with **Captured colour** in the viewer's Background / level panel. Each
ground triangle takes the class of the overlay the game draws it with:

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

Where several overlays draw the same triangle, the order of the table decides
(a road through a forest is road). Every overlay triangle is one of the
ground's own - checked on every class of the theatres tried, every one matched - so
the classes are exact, not guessed from nearby points.

**Coordinates** are DCS's own world metres: x north, y up, z east, and the
glTF axes are the same (X = x, Y = y, Z = z). Telemetry in DCS metres - the
3DHeat Watcher's DCS hook writes exactly that - lands on the level with the
viewer's defaults (Y up, scale 1) and no placement step.

**Latitude and longitude:** every theatre is a Transverse Mercator projection
with its own constants; `<name>.json` carries them, the level's corners in
latitude and longitude, and every town with both its latitude/longitude and
its DCS x/z. Where a theatre's constants are not published, they are fitted
to the beacons its own `beacons.lua` gives in both frames (a few cm root mean
square; the same fit gives the published constants of other theatres back to
the millimetre).
For a theatre without constants, [`fit`](fit.md) finds them from any
recording that holds both, such as a Watcher session of one flight.

**The sea floor** is left out (a flight-sim heatmap does not need the sea
floor); `--seabed` keeps it as ground. `--no-water` leaves out the
flat sea.

**Size.** See [Building a level: Size](level.md#size).

**Airfields.** Each `AirfieldsTaxiways/<name>.rn4` holds one airfield's taxi
network, named after it; its points are (x, y, z) doubles in DCS metres. The
level's `.json` lists every airfield inside the region with its name (the
file's), the middle of its points' box, the box, and the ground there. On the theatre tried, every airfield file read, each placed on its field
(within a few hundred metres of the surveyed airport reference point: the
middle of the taxiways, not the runway's).

## Objects

`Scenes/<theatre>.scn5` places every object of the theatre (millions of them - trees, lamps, fences, wires, houses).
By default (`--objects models`) each is drawn as the theatre's own model, read from your install when the level is
made: `Models/<set>/<set>.ref` (houses, flats, hangars, factories, towers, bridges, walls, fences, poles, wires,
lights) and `SurfaceDetails/<species>.ref` (trees and bushes). On Caucasus 96 % of the placements have their model
there. A placed tree whose model none of these files holds (a few older sets there, about 2 % of the placements) is
drawn as the region's most placed tree, sized to its own box from the scene (`extras.standIn` names the tree used);
light sources and the airfields' light points have no shape and are not drawn.

Each model is one node with glTF's `EXT_mesh_gpu_instancing`:

- the node's mesh is the model's finest level of detail, and `extras.lods` lists the meshes of its coarser levels
  (finest first); each level is one primitive (positions, a colour per vertex);
- `extras.lodDistances` is the distance (metres) up to which each level but the last is drawn: the game's own
  ranges from `<set>.ref.m5` where it gives them (`extras.lodSource` `game`); trees get 120, 300 and 800 m (the
  theatre's files give none for them; `lodSource` `default`), and a model without ranges gets 40 times its radius,
  then twice the one before;
- its placements are `TRANSLATION` (DCS metres) and `ROTATION` (the model's heading and tilt), one per placement; the
  game places nothing mirrored and nothing scaled, so these are exact;
- `extras` also carries the model's name (`kind`), its family (`buildings`, `objects`, `trees`), the triangles of
  each level, the placement count and the tallest top.

The 3DHeat viewer's **Level detail** draws them: *Full* the finest level everywhere (as in the game close up),
*Simplified* the coarsest, *Auto* by the game's ranges.

**Colours** (`COLOR_0`, sRGB, one per vertex) come from the model's own textures, read at a small mip level and not
copied into the level: a level with a diffuse texture takes the texel under each vertex (`<set>.texture.zip`
beside the `.ref`); a building's finest level, which the game draws with tiled detail textures, takes the colour
of the nearest vertex of its next level facing the same way; a tree's leaves and bark each take their texture's
mean colour over the part they use (the summer set in `vfstextures`; see-through texels left out). Where no texture
is found or read: a tree's leaves green and its bark brown, a building its kind's colour (house, block, industrial,
airfield, tower, other), other objects grey.

A building whose model the files do not hold is still drawn as a box (`structure:<Level>`): its model's bounding box
from the scene, turned to its heading and standing where the game puts it, from up to 3 m below its origin to its
top. `--objects boxes` draws every building that way (houses, flats, sheds, hangars, factories, towers, terminals,
told by name and size; other objects are left out), as levels before 0.14.0 did. `<name>.json` lists the buildings
either way (`buildings.rows`: x, z, base, height, half lengths, heading, kind) for the viewer's hybrid backdrop,
which draws them in the game's towns instead of the mapped buildings, and under `objects` the kinds, the placements
drawn per family, where the ranges came from and the models placed without a shape in the files.
`--no-trees` leaves the trees and bushes out; `--no-buildings` (or `--objects none`) every object.

A level made with [`--max-gb`](level.md#a-whole-theatre-that-loads) says in its `.json` how far its ground is off
(`thinned`) and what was left out (`objects.budget`: the trees and buildings placed and drawn, and the 40 models with the
most placements left out). It has no list of every building.

`<name>.json` also records the source file, its size and date, the tiles
read, the triangle count per class, and how many of the theatre's towns land
on the ground - a check of the projection that should read "N of N".

The level is a glTF binary with named parts, as every 3DHeat level is; the viewer's
[Levels](https://holdi601.github.io/3DHeat/levels.html) page says how it loads them.
