"""解析日志里的 JSON 行，统计接口耗时分布。"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path


def load(path: Path):
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def summarize(path: Path) -> None:
    buckets: dict[str, list[int]] = defaultdict(list)
    for record in load(path):
        route = record.get("route") or record.get("path") or "unknown"
        cost = record.get("duration_ms")
        if isinstance(cost, (int, float)):
            buckets[route].append(int(cost))

    rows = []
    for route, values in buckets.items():
        values.sort()
        p95 = values[max(0, int(len(values) * 0.95) - 1)]
        rows.append((route, len(values), statistics.median(values), p95, max(values)))

    rows.sort(key=lambda r: -r[3])
    print(f"{'接口':<34}{'次数':>6}{'中位':>8}{'P95':>8}{'最大':>8}")
    for route, count, median, p95, worst in rows:
        print(f"{route:<34}{count:>6}{median:>8.0f}{p95:>8}{worst:>8}")


if __name__ == "__main__":
    import sys

    summarize(Path(sys.argv[1] if len(sys.argv) > 1 else "access.log"))
