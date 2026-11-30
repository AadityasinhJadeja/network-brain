"""Tests run only against examples/fake_export, in a temporary folder. They never touch your real data."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FAKE = ROOT / "examples" / "fake_export"
TMP = Path(tempfile.mkdtemp(prefix="nb-test-"))

# Point the app at a throwaway database and settings file before any nb module is imported.
os.environ["NB_DB_PATH"] = str(TMP / "test.db")
os.environ["NB_SETTINGS_PATH"] = str(TMP / "settings.json")
os.environ.pop("ANTHROPIC_API_KEY", None)  # keep tests offline
os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def con():
    from nb.db import connect
    from nb.ingest import run

    run(FAKE, verbose=False)
    return connect()
