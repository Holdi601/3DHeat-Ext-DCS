# Changelog

## 0.18.0 (unreleased)

- **Buildings and trees have their own pictures on every map.** Until now this worked on Caucasus and Nevada, and for
  part of the Persian Gulf. Extract your maps again to get it.
- **The very big maps load.** Sinai, Afghanistan and Iraq come out below 2 GB, with their towns, trees and airfields.
  Iraq was too big to open before.
- **Ground units stand on the ground on the very big maps too.** The ground is finest where missions put vehicles,
  round airfields and along roads and towns; the empty desert pays for it.
- **The Nile and the Tigris lie between their banks.** They were drawn up to 60 m too low.
- **No more black or blue land at the edge of a map.** Where the game has no picture of the ground (the west of Kola,
  the south of Iraq), the land takes the colour of the land beside it.
- **The stray triangles around the land are gone** (Afghanistan, Kola, The Channel).

### Details

- Levels: the theatre's models in their own pictures on every theatre, not only Caucasus and Nevada. The newer theatres
  name their textures in a table at the end of the model file, and their level of detail distances in the model file
  itself; both are read now. Signs, mosaics and pools keep their own picture, and a model's parts that belong together
  are one level of detail (a hotel's signs were taken for its farthest shape before).
- `level --max-gb`: a whole big theatre in a size that loads (docs/level.md). Airfields keep the game's own triangles,
  mountains, shores and towns stay fine, flat desert is thinned; buildings and big things first, then what is near an
  airfield. The program uses it for the theatres it used to thin to 50 m everywhere.
- `--max-gb` holds the ground to about 0.1 m within 2 km of ground units' places (every mission of the install; more
  with `--used`) and of airfields, and keeps roads and towns 25 times nearer to it than the open land. Where a 50 m block is too coarse for that the game's own
  vertices stay.
- Rivers and lakes on Sinai and Iraq lie as high as their banks. The game marks them like the sea, so the Nile and the
  Tigris were drawn at sea level, up to 60 m below the land.
- A whole theatre's model pictures are made small enough to leave the ground's picture its own size in the viewer.
- Ground picture: a clipmap tile of one black or grey is the game's filler, not a picture (23 % of Kola's), and counts
  as no tile. Land without a picture is laid in the mean colour of the nearest land that has one; it was left black, or
  sea blue.
- The frame of huge triangles the game lays round a theatre's land (`rim.py`: Afghanistan 1,928 of up to 27 km, Kola
  2,940, The Channel 3,052) is left out. A long triangle with land all round it, a dry lake, stays.

## 0.17.0

- **Buildings and trees have their own pictures.** This works on Caucasus and Nevada, and for part of the Persian
  Gulf. On the other maps they stay in plain colours for now. Extract your maps again to get it.
- **The recorder notes near misses.** Every shell, rocket, bomb and missile that passed close to a unit or came down
  beside it: how far, on which side, and from whom.
- **Units that never move have their name, type and side.** They were missing in the recorder's files.
- **Every conversion tells you whether it is complete.** It looks for missing units, impossible positions and
  missing kills, and says what is not right.
- **Coming from 0.16.0 or older:** updating inside the old program does not work on Windows. Close it, click the
  file that ends in `windows-x64.zip` under **Assets** on this page, unpack it into a new folder and start it from
  there. Your settings stay. You do this only once: after that, updates install themselves. If you use the 3DHeat
  app, it updates its tools for you.

### Details

- Recorder: near misses. Every shell, rocket, bomb and missile that passed close to a unit of another side, or came
  down beside it, gives a `nearmiss` row at that unit: how far, on which side, over, under, short or beside, from whom
  (docs/recorder.md). `missLevel` 0 marks those whose last stretch was not checked against the map.
- Recorder: a unit's first row says what it is. The recorder writes a place before the object's name, type and side,
  so the first row of every object had none of them - for a unit that never moves, all its rows.
- Every conversion checks itself: are the units there, inside the map, moving at a plausible speed,
  for the whole length, with their kills? The answer, `good` or `incomplete` with the reason, is in the
  table's footer (`heat3d_check`), in the match document (`selfCheck.check`) and on one `HEAT3D_CHECK` line per file
  (https://github.com/Holdi601/3DHeat/blob/main/docs/converters.md#the-verdict).
- Levels: the theatre's models in their own pictures. Each level of a model with a diffuse texture is written with
  it (one glTF primitive per texture), trees' leaves and far cards with their atlases cut out by alpha (drawn from
  both sides). A building's finest levels, which the game draws with tiled detail textures this reader does not
  rebuild, are laid with the baked picture of the building's next coarser level: each triangle takes the coarse
  wall facing the same way nearest to it. This covers Caucasus and Nevada, and part of the Persian Gulf's models. The
  other theatres' model files do not name their textures in this way; their models stay in vertex colours for now.
- Shrunk textures keep their colour where alpha is 0 or low: each channel is resized on its own (Pillow
  weights an RGBA picture's colour by its alpha, which darkened textures that keep spec or a mask there).
- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.
- A check for new maps reads a game's item lists and hashes its big archives again only when the game or the tool changed,
  and no longer holds the PC up while it runs.

## 0.16.0

- `level`: trees are drawn at the size the scene gives each placement instead of their model's full size, so a
  forest no longer buries the towns. The scene's `SEED_SCALE` holds a random seed in its low 16 bits and the
  placement's size less one as a float16 in its high 16 bits (read from the files; checked on the power lines,
  whose 1 m wire this size stretches to the span between two poles' arms: 11,002 spans on flat ground, the median
  off by 5 mm). On Caucasus the trees come out 0.3 to 1.0 times their model (median about 0.6: a European beech
  17 m instead of 29 m). A tree kind's instances carry glTF `SCALE` (the same on every axis), and its
  `extras.height` is its tallest placement's top. The level's summary lists the trees' sizes (`tree_sizes`).
  Other objects stay at their model's size; scenes of the older layout (Nevada, The Channel) hold no size.

## 0.15.0

- `recorder`: the window's *Set up the DCS flight recorder* has a switch for deep mode (*Also every unit's health,
  fuel, ammo and targets*), off by default. *Yes* adds the marked `Config\autoexec.cfg` block, *No* takes it out
  again byte for byte (`recorder install --no-deep` on the command line). The block stays in your Saved Games folder
  and the multiplayer integrity check still passes (docs/recorder.md).

## 0.14.0

- `level`: the theatre's placed objects are drawn as the theatre's own models instead of boxes: houses, flats,
  hangars, factories, towers, bridges, walls, fences, poles, wires, lights and trees, read from the install's
  `Models/<set>/<set>.ref` and `SurfaceDetails/*.ref` (a new reader, `terrainmodels`; the files are plain, not
  enciphered). Each model is one node (`props:<Level> <model>`, trees and bushes `plants:<Level> <model>`) with
  `EXT_mesh_gpu_instancing`: its finest level of detail as the mesh, its coarser levels in `extras.lods`, the
  distances the game switches at in `extras.lodDistances` (from the set's `.ref.m5`; trees, which have none in the
  files, 120, 300 and 800 m), and every placement as an instance (translation and rotation, exact). The 3DHeat
  viewer's Level detail *Full* draws the game's finest shape everywhere. On Caucasus 96 % of the placements have
  their model; placed trees without one get a stand-in tree sized to their box (`extras.standIn`).
- `level`: colours per vertex from the models' own textures (read at a small mip for the colour, never embedded).
- `level --objects boxes` keeps the earlier look (buildings as boxes); `--objects none` (or `--no-buildings`) leaves
  every object out; `--no-trees` leaves out the trees and bushes. A level past the 4 GiB one `.glb` holds drops the
  trees first, then the other models (buildings back to boxes). Buildings whose model no file holds stay boxes;
  the `.json`'s `buildings.rows` (the viewer's hybrid backdrop) are unchanged, and a new `objects` key counts the
  kinds, placements per family and where the distances came from.

## 0.13.1

- `models`: textures a module keeps beside its models (a `Shapes/Textures` folder) are found too; the F4U-1D pilot
  was missing its textures.

## 0.13.0

- `recorder`: a read-only flight recorder for DCS World (Saved Games: `Scripts\Hooks`, one line in `Export.lua`, and
  with `--deep` a marked block in `Config\autoexec.cfg`). It records every unit, weapon, shell, flare and chaff with its
  place for its whole life, the own aircraft every frame with every `LoGet*` table, cockpit arguments and display texts,
  every callback and world event, and in single-player and on the user's own server every unit's whole state (every
  `get`/`is`/`has` function of its class, found at run time: life, fuel, ammunition, sensors, detected targets, tasks,
  draw arguments). Rates per part (`3DHeat\recorder.lua`, presets, `auto` keeps the recorder under 1 ms a frame and
  writes its cost). `recorder convert|watch` turn each mission into one `.3dheat` (the viewer's Tacview table with
  every value as columns, `props`, `events`, `raw`, `match`). `install`, `remove` (undoes every change), `status`,
  `config`, `inventory`; window tasks. See [Flight recorder](docs/recorder.md).
- The recorder runs beside Tacview and every other export script and hook: its `Export.lua` line only adds itself
  and calls the ones before it every frame; `install`/`remove` change `Export.lua` and `autoexec.cfg` byte for byte.
  The `autoexec.cfg` block (`--deep`) is command line only and off by default; the window never sets it.
- `pyarrow` is a dependency (the recorder's tables).

## 0.12.0

- `models`: soldiers get their joints (`rig` format 1 in the pack's index: hips, knees, ankles, shoulders, elbows,
  wrists, pelvis, waist, neck, head), so 3DHeat makes them walk, crouch, lie and aim. They come from the soldier's own
  skeleton; the four older standing soldiers without one (`Soldier M4`, `Soldier M249`, the two paratroopers) have
  measured ones. Soldiers the game shows in one fixed pose (`Soldier AK`, `Soldier RPG`, the crews' chiefs, the `JTAC`)
  have none; `movingAs` names the soldier of the pack drawn in their place while they move.
- `models`: every infantry type is drawn with the model the game uses for it: `Infantry AK` (it had an old kneeling
  one), `Infantry AK ver2`, `ver3`, `Infantry AK Ins`, `Soldier M4 GRG`, `Soldier AK`, the Igla and Stinger gunners and
  their chiefs, the `JTAC`, and the WWII soldiers (American, British, German; their uniforms, kept in another module,
  are now found). Shoulder-launched missile crews are people (`manpads`), no ground vehicles.
- `models`: the ejected crews under the names recordings give them (`PILOT_F86`, `F-15E_PILOTF`, `F-4E_WSO`,
  `F-4E_SEAT_PILOT`...), hanging under their open canopies or strapped into their seats (class `aircrew`). A unit drawn
  at an argument other than rest has its skinned meshes moved by their bones as the game does. The canopy's thin lines
  are kept when a crew's far levels are simplified. The unit's origin is the game's: at the hips.
- `models`: a texture found neither in the model's own module nor in `Bazar` is looked for in every module's, as the
  game does. A Stinger gunner shows one head (five were drawn inside each other).
- `models --only person` writes the people alone.

## 0.11.1

- `models`: scale keys scale a node on top of its base scale (as position keys move it from its base position), along
  their own axes. 0.11.0 took them for the scale itself: parts with a small base scale and keys of 1 at rest were
  blown up (the Otokar Cobra 253 m long, the Snakeye bombs 77 m, the MQ-9's height 33 m).
- `models`: a skinned mesh whose bones the game hides at rest (a visibility switch above them off at its argument's
  rest value) is left out, as other meshes under such switches are: the F-100D's deployed drag chute and wheel
  chocks (it was drawn 26 m long).

## 0.11.0

- `models`: a scale track's keys are read as what they are: the axes the scale works along (quaternions), then the
  scale itself. The quaternions were taken for the scale, so every scale-animated node was squashed to nothing at
  rest (118 of 900 units of a full pack have such nodes; they change when rewritten, `models --force`).
- `models`: the ejected pilot under his canopy (`Bazar/World/Shapes/pilot_parashut`) as a pack unit
  `pilot_parashut` (person, parachutist; `PILOT_F16` its alias), drawn at argument 0 = 0.3, his canopy open; 3DHeat
  draws a DCS recording's `Pilot` with it. A unit may name the arguments it is drawn at (`pose`).
- `catalog` and `models` take in the units of the core database the game keeps packed (the E-3A, KC-135, Su-27,
  F-15C, IL-76MD, the Ural trucks, the Ticonderoga, Kuznetsov, the SA-11 and Patriot sites...): their type names
  and domains come from the countries' unit lists in the plain `Scripts/Database/db_countries.lua`, a class from the
  type name, their model from a short table of files not named for their unit (`CORE_SHAPES`) or by file name
  (`F-15C` -> `F-15.EDM`, `MiG-29S` -> `mig-29.edm`, `Mi-8MT` -> `MI-8MT_lod0.EDM`; never across a number:
  `M1097` is no `M-109`). About 200 more units on a full install; they carry no numbers or weapons (those stay in
  the packed database). Soldiers of the vehicle lists are people (`domain` `person`).
- `models`: an animated node's scale works along the axes its second quaternion turns (U K U^T, a 3ds Max affine
  decomposition) instead of that quaternion turning the node: the T-80B's barrel (scale 2.457) pointed sideways and
  down, and parts under nodes with a stray second quaternion (road wheels and tracks) sat turned. About half the
  units' files have such nodes; most change little.
- `models`: every rotor of a helicopter is a part of its own with its pivot, spin axis and diameter (glTF extras
  `axis`, `diameter`; the widest `rotor`, the others `rotor.20`, `rotor.40`, ...), so tail rotors, coaxial and tandem
  rotors spin on their own axes in 3DHeat (before: one `rotor` with no axis, drawn still). Rotors are the nodes
  arguments 40, 41 or 37 turn through a full turn (the Gazelle's fenestron and one Gazelle model's main rotor use
  37). Blades a model shows only when stopped (argument 40 below 0; the AH-64's and AH-1's blur disc from 0 up) are
  drawn: those helicopters had no main rotor blades.
- `models` adds the weapons (missiles, rockets, bombs, drop tanks) under the type names recordings give them
  (Tacview's `AIM_120C`, `Mk-82`), domain `missile`, anchored at their centre: the plain-Lua declarations of the
  install's and the mods' weapon packs with their model, and the core weapons `wsTypes.lua` lists, the name its
  comment gives as an alias, their model by file name. About 450 on a full install. `--no-weapons` leaves them out.
- Levels are unchanged (output version stays 0.10.0); run `catalog` and `models` again to add the core units
  (`models --force` to rewrite the units already in the pack with the two fixes above).

## 0.10.0

- `level` colours the natural ground with the land's own colour on every theatre: besides the land tiles
  (Caucasus), the colour kept in clipmaps (`clipmaps/colortexture/<set>/*.clipmap`, formats 3 and 4, BC1/BC3
  tiles of 256 or 512 pixels in a mip pyramid) is read, the summer sets, the sharpest one there is for each
  point. Same output as Caucasus: per vertex and one ground image; the `.json`'s `ground_colour` names the source.
- `models` writes normal and roughness/metal maps for the full level (`lod0`): `normalTexture` (green flipped
  from the game's DirectX-style maps, blue rebuilt for two-channel maps) and the `_RoughMet` map as
  `metallicRoughnessTexture` (and `occlusionTexture`: R occlusion, G roughness, B metal), JPEG at most 512 px,
  about 2 MB a unit; a livery's own normal and roughness/metal maps replace the model's. `lod1`/`lod2` use
  copies of those materials without the maps. Base colours and liveries as in 0.9.0.
- Materials marker 2 (`asset.extras.textures`): packs made before are rewritten. Output version 0.10.0.

## 0.9.0

- `models` writes base colours: each part has one primitive per material with `TEXCOORD_0`, `COLOR_0` (the
  material's colour) and a glTF material whose base colour texture is the EDM material's diffuse texture, found
  in the game's texture folders and archives (the model's module first), decoded from DDS at the mip level it
  needs, embedded once per unit file (JPEG, PNG where alpha is used, at most 1,024 px, about 3 MB a unit) and
  shared by lod0 to lod2. A unit's `default` livery replaces the textures it names. Glass is `BLEND`,
  alpha-tested materials `MASK` and double-sided. Simplified levels keep each face's material and texture
  coordinates. `--no-textures` writes geometry only. Units written before are rewritten (their fingerprint
  changed); unit files grow about 2x (texture coordinates, colours, images).
- Wing-tip vapour and the inner frame of a damaged airframe (`skeleton` materials) are no longer drawn: they
  showed as dark patches over the FA-18C's wings.
- `level` colours the natural ground with the land's own colour on theatres that ship it as tiles (Caucasus): per
  vertex and as one ground image with texture coordinates. `--class-colours` keeps the class colours.
- Needs Pillow (installed with the tool). Output version 0.9.0: maps and packs made before are listed as made by
  an older version.

## 0.8.1

- The far level (`lod2`) is light: the game's coarsest level with 600 to 8,000 triangles, or its coarsest level
  simplified to 8,000 where it has none (before: the game's third level, 187,000 triangles on the F-16C and
  460,000 on the CH-47F; now 5,654 and 7,996). Only the levels needed are read (the chain from its coarse end).
- `lod1` stays the game's next level unless that is far too coarse to stand in for the full model (under 12,000
  triangles and an eighth of it, as the MiG-29's 2,600 after 1,050,000): then it is the full level simplified to
  12,000 triangles (ships 30,000).

## 0.8.0

- `models` keeps the game's own levels of detail instead of simplifying every model to about 14,000 / 2,600 /
  700 triangles: `lod0` is the finest level whole, `lod1` the game's next level and `lod2` the first one after it
  with at least 600 triangles, read from the model's `.lods` chain (one `.edm` per level) and from the
  level-of-detail nodes inside a model (the child shown at that distance). A level the game lacks is still made by
  simplifying the one before (at most 12,000 / 1,500 triangles, ships 30,000 / 4,000). Each level node says which
  file it came from (`source`) and whether it was made (`simplified`). Packs get much bigger (an F-16C about
  10 MB, a CH-47F about 34 MB).
- Parts over 65,000 vertices are split for the viewer (`hull`, `hull.2`, ...); a jointed part's pieces carry its
  joint (`turret.2` turns with the turret).
- The dark blotches over jets came from vertex clustering (gone with it) and from double-sided faces (the same
  corners both ways): each such pair is kept once, the side facing away from the model's middle.
- Spot-light sprites (`FakeSpotLightsNode`, versions 1 and 2) are read, so models like the FA-18C, CH-47F and
  ships no longer end early or skip pieces after them.

## 0.7.1

- A theatre too big for one .glb (4 GiB: TheChannel, Sinai, Afghanistan and Iraq with their buildings)
  failed at the very end with "'I' format requires 0 <= number <= 4294967295". Now it is thinned further
  (50 m cells, then doubled up to 400 m), keeping the buildings; where the buildings alone fill most of
  it, or the coarsest ground still does not fit with them, they are left out of the .glb (still listed in
  the .json, `buildings_in_glb: false`). The .json gives the cell used. A level that cannot fit at all
  says so and writes no .glb.

## 0.7.0

- Theatres exported before as areas (`level --around`: `<theatre>/r1/...`, `hybrid/<theatre>_...`, also under
  the theatre's level name, `GermanyCW` for GermanyColdWar) are no longer shown as new: they are known, made
  before the extract record (`outdated`). Airbase layouts alone do not count as an exported theatre.
- Exporting a theatre keeps a layouts file already there (before, it was written again, and with it the layouts
  of every area level of the theatre); the layouts of Sinai, GermanyColdWar and MarianasWWII (`SinaiMap`,
  `GermanyCW`, `MarianaIslandsWWII`) are among the files the export reports.
- The window and `status` know the catalogue and the model pack as content of their own: a new module (its
  `entry.lua`) marks them, and the aircraft, units and weapons an install has that the catalogue lacks are
  listed (when the 3DHeat extractor kit with new-content detection is in).
- The shared app (3DHeat extractor kit) with new-content detection: `status --json` reports the content
  entries (catalogue, models) and the install's new items beside the maps, `extract --content` /
  `extract content:<id>`, and `check-new [--json] [--auto-extract]`, the unattended check that skips the
  game while it runs or updates and extracts only what is new (never replaces files).
- Maps extracted before the extract record (`.heat3d-extract.json`) existed are no longer all called
  outdated: when every output is newer than the game files it was made from it counts as current
  (`"untracked": true` in `status --json`, not recorded), otherwise outdated. A game file rewritten
  within the same second as its record is compared by its content.
- `plugin.json`: the manifest 3DHeat's Games page reads to know what this tool does, which games it is
  for and how to call it. The release archive carries it and the tool's icon (`icon-64.png`) beside the
  program.

## 0.6.0

- Its own icon: the 3DHeat cube with a text badge for its game (letters in 3DHeat's colours), as the
  program, window, taskbar and docs icon.
- A new window: the 3DHeat look in dark and light (follows the system, switchable), the logo and
  icon, sharp at any display scaling. Four steps: find the game (each requirement with its fix),
  choose (maps ticked when there is something to do, filters, search; jobs with their fields
  inline), work (progress, time left, cancel), done (open in 3DHeat, open the output folder, and
  for a failure what went wrong and what to do, copy details, report a problem).
- No console window on Windows: the program is a window program. From a terminal it still prints
  as before; `heat3d-dcs-cli.cmd` beside it waits for it in a terminal and passes its exit code.
- The update offer in the same look: Update now / Later / Skip this version, and "Update
  automatically" from the dialog.
- CI draws every page and dialog of the window (on Linux under a virtual display) and checks the
  Windows build is a window program.

## 0.5.0

- A standalone program for Windows and Linux (no Python needed), built by CI with a `SHA256SUMS` file. Without
  arguments it opens a window: what is found and what is missing (install, readable theatres, disk space), the
  levels folder, the theatres as new / changed by a game update / extracted by an older version / up to date, and
  extraction of the picked ones one at a time into `<levels>/dcs/` (the level, its `.json` and its airbase
  layouts; a theatre above 30 million vertices thinned to 50 m cells), and updates.
- Each extracted theatre is recorded in `<levels>/dcs/.heat3d-extract.json` (extractor version, game build, size
  and SHA-256 of its terrain, scene and towns files), so a new terrain module or a changed theatre is found and
  only those extracted: `status --json`, `extract --new` / `--changed` / `--outdated` / `<theatre>...`,
  `--progress-json`.
- Updates ask first (update now / later / skip this version) unless automatic updates were chosen
  (`--auto-update`, the window's checkbox, or `HEAT3D_AUTO_UPDATE=1`).
- The install is also found in Steam libraries on Linux (native, flatpak, Steam Deck; DCS World under Proton)
  and in the usual Wine prefixes of a standalone DCS World there.

## 0.4.2

- `models`: no more dark patches over aircraft. Where simplifying a model fell back to joining nearby vertices, the
  triangles it kept were stored with their corners sorted, which turned about half of them inside out; the viewer
  takes a face's side from its winding, so they were lit as seen from behind. Each triangle now keeps its winding.
- `models`: an aircraft's landing gear takes at most 12 % of each level of detail (it took up to 30 % of a jet's),
  so the airframe keeps the detail. Pieces stretched between the hull and a gear leg (rubber boots, hoses: meshes
  split over both) now come down with the gear. A deployed drag chute is no longer part of the model at rest.
- The EDM reader reads models whose root node is of version 2 (it carries one more byte before its bounding boxes);
  the 17 such files of an installation, a static warning board among them, failed to read.

## 0.4.1

- `models`: an aircraft's or helicopter's retractable landing gear is a part of its own (`gear`, posed down with
  its doors open, extras `{retract: true, pivot}`; `gear: "retract"` in the index entry), so the viewer can raise
  and lower it; the hull keeps the gear bays shut. Static objects are written too, tagged `kind` and `type`
  `static`. `--only` limits a run to some domains or classes, `--force` rewrites models that are up to date. Units
  whose names differ only in case get files of their own.
- `catalog`: static objects (fortifications, buildings, cargo, heliports, markers...) have the class `static`,
  from their table's category or their `wsType_Static` attribute.

## 0.4.0

- `models`: every unit's model of your installation as a local model pack (`model-packs/dcs/`) the viewer draws
  in place of its figures. A new reader for DCS's `.edm` models (versions 8 and 10): the node tree with its
  transforms, animation arguments, levels of detail and visibility switches, and the meshes hanging from it,
  including meshes split over several nodes and skinned meshes. Each model at rest, with a ground unit's turret and
  gun and a helicopter's main rotor as parts that turn, wheels and tracks as running gear, and the collision shells
  as hit regions; three levels of detail. Files that are not EDM models it can open are skipped and listed.
- `catalog`: a unit's model is also found where its Lua sets the shape field by field, and units drawn with
  another unit's model file link to it.

## 0.3.0

- `layouts`: each theatre's airbases (ids and names), runways and the parking stands the missions in your install
  start aircraft from, as `<theatre>.layouts.json` and, cut to each level, `<level>.layouts.json` beside the
  levels. Docs: [Level](docs/level.md#airbases-runways-and-parking-layouts).
- `catalog`: every aircraft, helicopter, ground unit, ship and weapon of your installation (the modules', asset
  packs' and Saved Games mods' Lua, as `ranges` reads it) as `catalog.json`: type name, display name, class,
  domain, the model it is drawn with, its weapons and a few numbers, and the real vehicle each stands for. The
  viewer names DCS units by it and draws them with another game's local model of the same vehicle.

## 0.2.0

- `ranges`: builds a catalogue of weapon and sensor ranges, and the units that carry them, from your own installation, for the viewer's match replay.

- Buildings from the theatre's scene, as boxes (`structure` part, `buildings` in the `.json`; `--no-buildings`).
- Airfields: names and positions from the taxiway files.
- A theatre's projection fitted to its own beacons where none is published; `fit` for any other.
- Installs with one pip line from the release zip, no Git needed; a pip install knows its version and updates itself with pip when a newer release is out.
- README: a quick start for new users.

## 0.1.0

- First version: a DCS World theatre's ground and sea as a 3DHeat level; `list`, `level`, `towns`.

## Docs

Where each feature is documented
([holdi601.github.io/3DHeat-Ext-DCS](https://holdi601.github.io/3DHeat-Ext-DCS/)):

| Feature | Page |
|---|---|
| Installing, a first run | [Before you start](docs/before-you-start.md) |
| Finding the install and its theatres (`list`, `--dcs`, `DCS_PATH`) | [Finding theatres: list](docs/list.md) |
| Building a level, regions, size (`level` and its options) | [Building a level: level](docs/level.md) |
| The `.glb` parts, ground classes and colours, the `.json`, coordinates, airfields, buildings | [The level files](docs/output.md) |
| Place names (`towns`) | [Place names: towns](docs/towns.md) |
| Weapon and sensor ranges (`ranges`) | [Weapon and sensor ranges: ranges](docs/ranges.md) |
| Projections (`fit`, `--projection`) | [Projections: fit](docs/fit.md) |
| How the files are read, what was checked, what is not read | [How the files are read](docs/reading.md) |
| What is read, what is not shipped, the licence | [Terms and licence](docs/terms.md) |
| Every option and output key, generated | [Command reference](docs/cli-reference.md) |
| Release checklist for the docs | [Maintaining these docs](docs/maintaining.md) |
