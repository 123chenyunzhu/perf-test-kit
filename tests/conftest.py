"""让 `pytest` 在任意目录下都能 import 到仓库根目录的脚本（analyze.py / ci_check.py）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
