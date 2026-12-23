#!/usr/bin/env python3
"""CAM-Bench A6 baseline (explicit trigger -> receipt), adapter-driven.

Thin wrapper over run_a6.py so existing invocations keep working:

    python3 experiments/A6/cam_bench_a6.py --rounds 10
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_a6 import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["--variant", "baseline", *sys.argv[1:]]))
