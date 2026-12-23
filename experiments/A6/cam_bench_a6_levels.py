#!/usr/bin/env python3
"""CAM-Bench A6 difficulty levels (easy / medium / hard), adapter-driven.

Thin wrapper over run_a6.py:

    python3 experiments/A6/cam_bench_a6_levels.py --level easy --rounds 10 --inject file
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_a6 import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["--variant", "levels", *sys.argv[1:]]))
