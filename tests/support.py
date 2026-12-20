"""Run the tests against src/ without installing, and keep every cache in a temporary folder."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]
CACHE = tempfile.mkdtemp(prefix="library-cli-test-")
os.environ["LIBRARY_CLI_CACHE"] = CACHE
atexit.register(shutil.rmtree, CACHE, ignore_errors=True)
