"""无依赖入口：python docmask.py mask ... / restore ... / audit ..."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from offline_mask.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
