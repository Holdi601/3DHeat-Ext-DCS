import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture(autouse=True)
def _own_settings(tmp_path_factory, monkeypatch):
    """Never the library settings of whoever runs the tests (2027-01-02: a test found the folders set on this PC)."""
    monkeypatch.setenv("HEAT3D_DATA_DIR", str(tmp_path_factory.mktemp("data")))
