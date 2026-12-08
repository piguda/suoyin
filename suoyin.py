#!/usr/bin/env python
"""索引本 · 入口。

    python suoyin.py index <目录>
    python suoyin.py search "查询内容"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from suoyin.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
