"""Offline regression tests for the retained RGSA runtime."""
# Existing release tests use top-level fixture imports.
import sys
from pathlib import Path
_test_dir = str(Path(__file__).resolve().parent)
if _test_dir not in sys.path:
    sys.path.insert(0, _test_dir)
