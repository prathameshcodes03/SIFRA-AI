"""Shared, deterministic test setup.

Adds the ML package to sys.path (so CI does not depend on an editable
install) and exposes synthetic fixtures only - never participant data.
"""
import json
import sys
from pathlib import Path

import pytest

ML_ROOT = Path(__file__).resolve().parent.parent
for path in (ML_ROOT, ML_ROOT / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _load(name):
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(scope="session")
def squat_frames():
    return _load("synthetic_squat_frames.json")["frames"]


@pytest.fixture(scope="session")
def pushup_frames():
    return _load("synthetic_pushup_frames.json")["frames"]


@pytest.fixture(scope="session")
def squat_expected_features():
    return _load("synthetic_squat_expected_features.json")["features"]


@pytest.fixture(scope="session")
def pushup_expected_features():
    return _load("synthetic_pushup_expected_features.json")["features"]
