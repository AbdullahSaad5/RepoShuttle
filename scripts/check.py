#!/usr/bin/env python3
"""Run RepoShuttle's portable contributor checks."""

from __future__ import annotations

import compileall
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    os.chdir(ROOT)
    if not compileall.compile_dir("reposhuttle", quiet=1):
        return 1
    if not compileall.compile_dir("tests", quiet=1):
        return 1
    suite = unittest.defaultTestLoader.discover("tests")
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        return 1
    subprocess.run(
        [sys.executable, "-m", "reposhuttle", "--help"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    if os.name != "nt":
        for test in ("tests/test_launcher.sh", "tests/test_macos_installer.sh"):
            subprocess.run(["/bin/bash", test], check=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
