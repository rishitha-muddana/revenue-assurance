from pathlib import Path
import shutil

import pytest


@pytest.fixture
def demo_snapshot_dir(tmp_path):
    """A clean checkout's tracked artifacts, independent of generated databases."""
    origin = Path(__file__).resolve().parents[1] / "demo_data"
    target = tmp_path / "demo_data"
    shutil.copytree(origin, target)
    return target
