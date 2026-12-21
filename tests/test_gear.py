from heat3d_ext_dcs.gear import PREFIX, TAG, _classify


def test_classes_from_attributes():
    assert _classify(["ground units", "tanks", "modern tanks"], "ground") == ("ground", "mbt")
    assert _classify(["air", "attack helicopters"], "air") == ("air", "heli-attack")
    assert _classify(["air", "multirole fighters"], "air") == ("air", "fighter")
    assert _classify(["ships", "heavy armed ships"], "ground") == ("sea", "warship")
    # an aircraft never becomes a ground class
    assert _classify(["infantry"], "air")[0] == "air"


def test_real_vehicle_name_from_the_display_name():
    assert TAG.sub("", PREFIX.sub("", "MBT T-90M [CH]")).strip() == "T-90M"
    assert PREFIX.sub("", "SAM SA-11 Buk LN 9A310M1") == "SA-11 Buk LN 9A310M1"


def test_static_objects():
    from heat3d_ext_dcs.gear import is_static
    from heat3d_ext_dcs.lua import LuaTable, Ref

    def table(category=None, attribute=()):
        t = LuaTable()
        if category:
            t.set("category", category)
        att = LuaTable()
        for i, a in enumerate(attribute, 1):
            att.set(i, a)
        t.set("attribute", att)
        return t

    assert is_static(table("Fortification", [5, 9]), [])
    assert is_static(table("Warehouses"), [])
    assert is_static(table(None, [Ref("wsType_Static"), Ref("wsType_Standing")]), [])
    assert is_static(table("Cargo", ["Cargos"]), ["cargos"])
    assert is_static(table("Personnel", [5, 9]), [])  # deck crew placed as statics
    assert not is_static(table("Carriage", [2, 17, 27]), [])  # a railway car is a unit
    assert not is_static(table("Air Defence", [2, 16, 26, "AA_flak"]), ["aa_flak"])
    assert not is_static(table("Unarmed", [2, 17, 25, "Trucks"]), ["trucks"])


def test_core_units_from_the_countries_lists(tmp_path):
    from heat3d_ext_dcs.gear import core_units

    db = tmp_path / "Scripts" / "Database"
    db.mkdir(parents=True)
    (db / "db_countries.lua").write_text(
        'cnt_unit( units.Planes.Plane, "E-3A");\n'
        'cnt_unit( units.Planes.Plane, "MiG-29S");\n'
        'cnt_unit( units.Helicopters.Helicopter, "Mi-24V");\n'
        'cnt_unit( units.Cars.Car, "T-80UD");\n'
        'cnt_unit( units.Cars.Car, "Soldier M4");\n'
        'cnt_unit( units.Ships.Ship, "KUZNECOW");\n'
        'cnt_unit( units.Cargos.Cargo, "ammo_cargo");\n'
        'cnt_unit( units.Cars.Car, "T-80UD");\n'
        'cnt_unit( units.Planes.Plane, "F-16C_50");\n', encoding="utf-8")
    got = {u["id"]: u for u in core_units(tmp_path, {"F-16C_50"})}
    # Once each, none the modules' tables already have, no cargo.
    assert sorted(got) == ["E-3A", "KUZNECOW", "Mi-24V", "MiG-29S", "Soldier M4", "T-80UD"]
    assert (got["E-3A"]["domain"], got["E-3A"]["class"], got["E-3A"]["shape"]) == ("air", "awacs", "e-3")
    assert (got["MiG-29S"]["class"], got["MiG-29S"]["key"]) == ("fighter", "MiG-29S")
    assert got["Mi-24V"]["class"] == "heli-attack"
    assert (got["T-80UD"]["class"], got["T-80UD"]["key"]) == ("mbt", "T-80UD")
    assert (got["Soldier M4"]["domain"], got["Soldier M4"]["class"]) == ("person", "infantry")
    assert got["KUZNECOW"]["class"] == "carrier"
    assert all(u["core"] and u["kind"] == "vehicle" for u in got.values())
    assert core_units(tmp_path / "nowhere", set()) == []


def test_a_core_unit_found_by_its_file_name(tmp_path):
    from heat3d_ext_dcs.models import shape_by_name

    shapes = tmp_path / "Bazar" / "World" / "Shapes"
    shapes.mkdir(parents=True)
    for f in ["F-15.EDM", "F-15C-COLLISION.EDM", "f-15_lod01.EDM", "mig-29.edm", "m-109.edm", "LEOPARD-1A3.edm",
              "MI-8MT_lod0.EDM", "MI-8MT_rotor.EDM", "zsu-23-4.edm", "hawk.edm", "t-72.edm"]:
        (shapes / f).write_bytes(b"EDM")
    from heat3d_ext_dcs.models import shape_index

    idx = shape_index([shapes])
    name = lambda uid: [p.name for p, _ in shape_by_name(uid, idx)]
    assert name("Leopard1A3") == ["LEOPARD-1A3.edm"]
    assert name("Mi-8MT") == ["MI-8MT_lod0.EDM"]
    assert name("F-15C") == ["F-15.EDM"]
    assert name("MiG-29S") == ["mig-29.edm"]
    assert name("ZSU-23-4 Shilka") == ["zsu-23-4.edm"]
    # The number goes on: another vehicle. A name without a digit or a long rest in the same word: none.
    assert name("M1097 Avenger") == []
    assert name("Hawk ln") == []
    assert name("T-72BXYZ") == []
    assert name("") == []


def test_weapons_as_pack_units_by_their_recorded_names(tmp_path):
    """Weapons for the model pack (domain `missile`): a weapon pack's plain-Lua declaration with its model, and the
    core weapons `wsTypes.lua` lists from its missiles on, with the name the comment gives as an alias; racks are not
    weapons, aircraft above the weapon sections are not taken."""
    from heat3d_ext_dcs.gear import weapon_units

    pack = tmp_path / "CoreMods" / "aircraft" / "WeaponPack"
    pack.mkdir(parents=True)
    (pack / "aim120.lua").write_text(
        'declare_missile("AIM_120C", _("AIM-120C"), {\n  category = CAT_AIR_TO_AIR,\n  name = "AIM_120C",\n'
        '  class_name = "wAmmunitionSelfHoming",\n  model = "aim-120c",\n})\n', encoding="utf-8")
    db = tmp_path / "Scripts" / "Database"
    db.mkdir(parents=True)
    (db / "wsTypes.lua").write_text(
        "-- Airplanes list.\nMiG_29 = 3;\n"
        "-- Air-to-Air Missiles.  Ракеты воздух-воздух.\nAIM_9  = 22;        -- AIM-9   'Sidewinder'\n"
        "AIM_120C = 106;\n"
        "-- Bombs. Бомбы.\nMk_82       = 31;  -- Mk-82\nMBD_MK_82 = 14; -- MDB & 6 MK-84\n", encoding="utf-8")
    got = {u["id"]: u for u in weapon_units(tmp_path, [], set())}
    assert sorted(got) == ["AIM_120C", "AIM_9", "Mk_82"]
    assert (got["AIM_120C"]["shape"], got["AIM_120C"]["class"], got["AIM_120C"]["domain"]) == ("aim-120c", "missile", "missile")
    assert got["AIM_120C"]["aliases"] == ["AIM-120C"]
    assert (got["Mk_82"]["class"], got["Mk_82"]["name"], got["Mk_82"]["aliases"]) == ("bomb", "Mk-82", ["Mk-82"])
    assert got["AIM_9"]["aliases"] == ["AIM-9"] and got["AIM_9"]["shape"] == ""
    assert all(u["core"] and u["kind"] == "vehicle" for u in got.values())


def test_people_no_unit_list_names(tmp_path):
    """The ejected pilot, a soldier of an add-on, and an aircraft's crew by their model's name; no canopies alone, no
    coarser levels, nothing the list has already."""
    from heat3d_ext_dcs.gear import people_units

    assert people_units(tmp_path, [], set()) == []
    shapes = tmp_path / "Bazar" / "World" / "Shapes"
    shapes.mkdir(parents=True)
    (shapes / "pilot_parashut.edm").write_bytes(b"EDM")
    (u,) = people_units(tmp_path, [], set())
    assert (u["id"], u["shape"], u["domain"], u["class"], u["aliases"], u["pose"]) == (
        "pilot_parashut", "pilot_parashut", "person", "parachutist", ["PILOT_F16"], {0: 0.3})
    assert people_units(tmp_path, [], {"pilot_parashut"}) == []
    for f in ("pilot_f16.edm", "pilot_f16_lod1.edm", "pilot_f16_seat.lods", "pilot_f86_parachute.edm", "F-4E_WSO.edm",
              "f-4e_pilotcanopy.edm", "soldier_wwii_us_01.edm"):
        (shapes / f).write_bytes(b"EDM")
    got = {u["id"]: u for u in people_units(tmp_path, [], set())}
    assert set(got) == {"pilot_parashut", "PILOT_F16", "PILOT_F16_SEAT", "F-4E_WSO", "soldier_wwii_us"}
    assert got["pilot_parashut"]["aliases"] == []  # the F-16C's pilot has his own model
    assert got["PILOT_F16"]["class"] == "aircrew" and got["soldier_wwii_us"]["class"] == "infantry"
    assert got["PILOT_F16"]["pose"] == {3: 0.3} and "pose" not in got["PILOT_F16_SEAT"]  # canopy open; not in a seat


def test_soldiers_of_the_core_lists():
    """Each infantry type names the model the game draws it with, and is a person (the shoulder-launched missiles'
    crews too, not ground vehicles)."""
    from heat3d_ext_dcs.gear import CORE_SHAPES, core_class

    assert CORE_SHAPES["Infantry AK"] == "soldier_ru_00"  # once drawn with the old kneeling `soldier_ak`
    for uid, cls in (("Infantry AK ver2", "infantry"), ("JTAC", "infantry"), ("SA-18 Igla-S manpad", "manpads"),
                     ("Stinger comm dsr", "manpads"), ("Igla manpad INS", "manpads"), ("Soldier stinger", "manpads")):
        assert core_class(uid, "ground", "car") == ("person", cls)
    assert core_class("M1097 Avenger", "ground", "car")[0] == "ground"
