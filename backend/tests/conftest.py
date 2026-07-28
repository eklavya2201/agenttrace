import os
import tempfile
from pathlib import Path

import pytest

# Isolate the test database before app modules are imported
os.environ["AGENTTRACE_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ.pop("DATABASE_URL", None)
os.environ.pop("ANTHROPIC_API_KEY", None)  # tests always run in mock mode


@pytest.fixture(autouse=True)
def _wipe_db():
    from app import store
    store.wipe()
    yield
