"""Converted missions go to the 3DHeat library's own folder for the game, once (never `dcs/dcs`)."""

from heat3d_ext_dcs import recconvert, recorder


def test_missions_go_to_the_librarys_folder_for_their_game(tmp_path, monkeypatch):
    monkeypatch.setenv("HEAT3D_LEVELS", str(tmp_path / "levels"))
    out = recorder.default_out()
    assert out == tmp_path / "converted" / "dcs"
    assert recconvert.game_out(out) == out
    assert recconvert.game_out(tmp_path / "elsewhere") == tmp_path / "elsewhere" / "dcs"
