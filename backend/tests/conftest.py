import os
import tempfile
from pathlib import Path

# Isolate the test database before app modules are imported
os.environ["AGENTTRACE_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ.pop("ANTHROPIC_API_KEY", None)  # tests always run in mock mode
