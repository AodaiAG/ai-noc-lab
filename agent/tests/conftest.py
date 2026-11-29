import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("AINOC_REPO_ROOT", str(REPO_ROOT))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def inventory(repo_root):
    from ainoc.inventory import Inventory
    return Inventory.load(repo_root / "inventory" / "lab.yaml")
