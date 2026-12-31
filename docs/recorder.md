---
title: Flight recorder
nav_order: 8
---

# Flight recorder

**What is it?** A recorder that runs inside DCS World while you fly and writes down everything DCS lets a script
read: every unit, weapon, shell, flare and chaff with its place for its whole life, your own aircraft every frame
with every flight value, cockpit switch and display text, every event (launch, hit, damage, kill, crash,
ejection, take-off, landing ...), and, in single-player and on your own server, every unit's health, fuel, ammunition,
sensors, the targets it has found and whether it has a task. When the mission ends, the recording becomes one
`.3dheat` file for the 3DHeat viewer.

**It only reads.** It never changes a mission, a unit or a setting of the simulation. It uses DCS's own ways for
scripts in your Saved Games folder: the export script (`Export.lua`), a hook in `Scripts\Hooks`, and, if you
allow it, the mission scripting state. On someone else's server the server decides what is shared: there it records
your own aircraft and what the server allows to export.

## Setting it up

In the tool's window: **Set up the DCS flight recorder**, then start DCS. Or on the command line:

```
heat3d-dcs-maps recorder install             # into every Saved Games\DCS* folder
heat3d-dcs-maps recorder install --deep      # also every unit's full state (see below)
heat3d-dcs-maps recorder status
heat3d-dcs-maps recorder remove              # takes everything out again; recordings stay
```

`install` writes, all in your `Saved Games\DCS` folder:

| File | What |
|---|---|
| `Scripts\heat3d-recorder\*.lua` | the recorder |
| `Scripts\Hooks\heat3d-recorder.lua` | loads it when DCS starts |
| `Scripts\Export.lua` | one line at the end loads its export part; other tools' lines (Tacview, SRS ...) keep working |
| `3DHeat\recorder.lua` | the rates |
| `Config\autoexec.cfg` | only with `--deep` (in the window: *Also every unit's health, fuel, ammo and targets*, off by default): a marked block that lets the hook reach the mission scripting state |

The first time a shared file is changed, a copy of it as it was stays beside it (`.heat3d-backup`). `remove`
deletes the recorder's files and cuts its line and block out again.

**Multiplayer integrity check.** Everything above sits in your own `Saved Games\DCS` folder; nothing in the DCS
install is changed. The integrity check compares the game's own files; `autoexec.cfg` is not one of them (DCS does
not ship it; Eagle Dynamics' own documentation, `API\Sim_ControlAPI.md` in the install, tells you to create it for
exactly these settings). The deep-mode block only fills the two allow-lists that documentation names
(`net.allow_unsafe_api = {"userhooks"}`, `net.allow_dostring_in = {"mission", "scripting"}`); it does not open the
unsafe functions to mission scripts. Setting the switch back to *No* (or `install --no-deep`, or `remove`) takes the
block out again. On someone else's server deep mode has no effect: there DCS keeps the mission state on the server.

## Recording

DCS records by itself while the recorder is installed: two files a mission in
`Saved Games\DCS\3DHeat\recordings\` (`<date>-<time>-export.h3r`, `<date>-<time>-hook.h3r`). In the window,
**Record DCS missions** turns each one into a `.3dheat` as soon as the mission ends; or:

```
heat3d-dcs-maps recorder watch               # until stopped
heat3d-dcs-maps recorder convert             # every finished mission not converted yet
heat3d-dcs-maps recorder convert a-hook.h3r a-export.h3r -o out
```

The file goes to `%LOCALAPPDATA%\3DHeat\converted\dcs\<theatre>\<theatre>_<mission>_<Single-Player|Server|Client>_<date>-<id>.3dheat`.

## Rates

Each part has its own rate, in samples a second (`0` = every frame):

| Setting | Default | What |
|---|---|---|
| `own_hz` | 0 | your aircraft's flight values |
| `own_full_hz` | 10 | your aircraft's other tables: engines, systems, sensors, radar warning, payload, route |
| `cockpit_hz` | 5 | cockpit arguments, display texts, the aircraft's draw arguments, radios |
| `world_hz` | 10 | every unit's place and attitude |
| `ballistic_hz` | 20 | weapons, shells, flares and chaff in flight |
| `deep_hz` | 1 | every unit's full state (each unit this often) |
| `weapon_hz` | 0 | weapons followed in the mission: target, speed, launcher |
| `slow_hz` | 1 | players, pause, mission result, log, chat |

With `auto = true` (the default) the recorder measures its own time every frame. Every 10 seconds it writes its
cost (average, p50, p99 and longest frame, per part), and while it takes more than `budget_ms` (1 ms) a frame it
halves the costliest part's rate, down to once a second; when it is cheap again it raises it, never above the
setting. Every rate change is in the file. Events are written at their own moment, whatever the rates.

```
heat3d-dcs-maps recorder config --rate high          # or auto, normal, low, minimum
heat3d-dcs-maps recorder config --world-hz 30 --auto off
```

## What the file holds

The table is the Tacview table the viewer reads ([data formats](https://holdi601.github.io/3DHeat/data-formats.html)):
`Time`, `X`/`Y` (metres east and north of the theatre's origin), `Altitude`, `Heading`/`Pitch`/`Roll`, `Object`,
`Name`, `Type`, `Pilot`, `Coalition`, `Event`, `Shooter`, `Target`, `Weapon`, `Detail` and:

| Column | What |
|---|---|
| `Health`, `Life`, `Life0` | a unit's life now and at the start, and their share |
| `Fuel`, `Ammo`, `InAir`, `Active` | fuel (0-1), rounds and weapons left, in the air, active |
| `RadarOn`, `RadarTarget` | its radar emitting, and what it tracks |
| `Detected`, `HasTask` | how many targets its controller knows, and whether it has a task |
| `dcs.<function>` | every other answer the mission scripting state gave for the unit |
| `export.<value>` | every value of the unit in DCS's object list (`Flags.RadarActive`, `Flags.Jamming` ...) |
| `IAS`, `TAS`, `Mach`, `AOA`, `AOS`, `AGL`, `VerticalGForce`, `LandingGear`, `Flaps`, `FuelWeight`, `EngineRPM` ... | your aircraft, under Tacview's names |
| `own.<function>.<value>` | every fast value of your aircraft |

Events: `spawn`, `despawn`, `end`, `launch`, `hit` (at the shooter) and `hit_taken` (at the unit hit), `damage` (its
life went down; who and what hit it last, within 3 s), `repair`, `death`, `kill`, `crash`, `eject`, `pilot_death`,
`takeoff`, `landing`, `touchdown`, `burst_start`, `burst_end`, `target_detected`, `target_lost`, `state` (an on/off
value, a word, a whole number or a draw argument past half way changed: `Detail` says which, from and to), and every
other world event under its own name. And `nearmiss`, at each unit a weapon narrowly missed.

### Near misses

DCS tells who was hit, not who was narrowly missed. The conversion works that out: the path of every shell, rocket, bomb
and missile the recorder saw, against every unit of another side where that unit was at the same moment. A `nearmiss`
row stands at the unit missed and says by how much (`missDistance`, metres from its box), on which side
(`missRight`, `missUp`, `missFwd`), what kind (`missKind`: `beside`, `over`, `under`, `short`, or `cover` where
something else was hit first), who fired (`other`) and with what (`WeaponName`); shells and bullets within 50 m, the rest
within 200 m. [All the columns](https://github.com/Holdi601/3DHeat/blob/main/docs/near-misses.md). What to know:

- Everything in these rows is worked out, never told by DCS (`Inferred` is `inferred`). `missCalc` 1: also the weapon's
  end is, because it was gone between two samples.
- Ground and buildings: the game itself flew the weapon, so its recorded path was free. Only the stretch after its last
  sample is worked out; such a row at a unit that was not flying carries `missLevel` 0 (not checked against the map).
- They are exact to about 5 m: the path is joined straight between samples, and a unit's box follows from its kind
  (aircraft, helicopter, vehicle, person, ship), not from its model.
- A unit DCS reported hit within half a second is no near miss. A weapon with no side and no known launcher gives no rows.
- `selfCheck.aim` in the match document counts the shots, the near misses by kind, and the paths that went through a
  unit's box without a hit reported (`through`).

Beside the table, in the same file:

| Member | What |
|---|---|
| `props` | every value that changed, as a row: every table of your aircraft, every cockpit argument and display text, every unit's every answer (ammunition, sensors, warehouse), the user flags, the map marks, the players |
| `events` | what happened at no place: callbacks, the game's own events, chat, the log, trigger and radio messages, the recorder's cost and rate changes |
| `raw` | every line of the recording, as written |
| `match` | the mission's whole table as DCS gave it, its options, each unit type's and weapon's description, what DCS offered (`inventory`), the rates and the measured cost |

## After a DCS update

The recorder finds what to ask by name when a mission starts (every `LoGet*` function, every `get`, `is` and `has`
function of every unit, group, weapon and controller class), so what an update adds is recorded without a new
recorder. `heat3d-dcs-maps recorder inventory` prints what the newest recordings say DCS offered.

## What it cannot record

- The AI's settings (rules of engagement, alarm state, reaction to threat, formation): DCS lets scripts set them,
  not read them. The mission's own (in its table) are in the file; changes made later by triggers are not.
- Fire and smoke on a unit, and damage to a unit's single parts other than your own aircraft's (draw arguments,
  failure lights): DCS gives a script a unit's life, not its parts.
- On someone else's server: what the server does not export (other units, sensors), and the mission scripting state.
