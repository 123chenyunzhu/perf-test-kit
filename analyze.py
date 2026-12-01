"""把一轮阶梯压测的 CSV 汇总成一张表，用来判定拐点。

    python analyze.py results/20261201-101500-before
"""

from __future__ import annotations

import csv
import glob
import os
import re
import sys


def load(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def tier_of(path: str) -> int:
    return int(re.search(r"u(\d+)_stats", os.path.basename(path)).group(1))


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python analyze.py <结果目录>")
        return 2
    out_dir = sys.argv[1]
    files = sorted(glob.glob(os.path.join(out_dir, "u*_stats.csv")), key=tier_of)

    print(f"结果目录：{out_dir}\n")
    print("| 并发 | 请求数 | RPS | p50 | p95 | p99 | 错误率 | 瓶颈信号 |")
    print("|---|---|---|---|---|---|---|---|")
    knee = None
    for path in files:
        tier = tier_of(path)
        rows = [r for r in load(path) if r.get("Name") not in (None, "", "Aggregated")]
        if not rows:
            continue
        total = sum(int(r["Request Count"]) for r in rows)
        fails = sum(int(r["Failure Count"]) for r in rows)
        rps = sum(float(r["Requests/s"]) for r in rows)
        p50 = sum(float(r["50%"]) * int(r["Request Count"]) for r in rows) / max(total, 1)
        p95 = sum(float(r["95%"]) * int(r["Request Count"]) for r in rows) / max(total, 1)
        p99 = sum(float(r["99%"]) * int(r["Request Count"]) for r in rows) / max(total, 1)
        rate = fails / total * 100 if total else 0

        slowest = max(rows, key=lambda r: float(r["95%"]))
        signal = ""
        if rate > 1:
            signal = f"错误率超 1%（{slowest['Name']}）"
        elif p95 > 200:
            signal = f"p95 超 200ms（{slowest['Name']}）"
        if signal and knee is None:
            knee = tier
        print(f"| {tier} | {total} | {rps:.1f} | {p50:.0f} ms | {p95:.0f} ms | {p99:.0f} ms | {rate:.2f}% | {signal or '—'} |")

    print()
    print(f"拐点（首个 p95>200ms 或错误率>1% 的档位）：{('在 ' + str(knee) + ' 并发') if knee else '本轮没压出来，需要更高档位'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
