"""Runs all tests: python tests/run_all.py (no Qt and no game needed)."""
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
failed = 0
for name in ("test_settings.py", "test_lives.py", "test_gui_methods.py",
             "test_recording_core.py"):
    result = subprocess.run([sys.executable, "-I", str(here / name)])
    print(f"== {name}: {'OK' if result.returncode == 0 else 'FAILED'}")
    failed += result.returncode != 0
sys.exit(1 if failed else 0)
