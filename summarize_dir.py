"""把某个结果目录下所有的 *_stats.csv 汇总成一张表，并按并发档（目录名里的数字或文件名）分组。

    python summarize_dir.py results\ab3-pool10

用途：同一配置重复跑 n 次后，看中位数而不是被某一次运气带跑。
"""

from __future__ import annotations

import csv
import glob
import os
import statistics
import sys


def summarize(path: str) -> dict:
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("Name") not in (None, "Aggregated")]
    total = sum(int(r["Request Count"]) for r in rows)
    fails = sum(int(r["Failure Count"]) for r in rows)
    if not total:
        return {}
    w = lambda key: sum(float(r[key]) * int(r["Request Count"]) for r in rows) / total  # noqa: E731
    return {
        "reqs": total,
        "rps": sum(float(r["Requests/s"]) for r in rows),
        "p50": w("50%"),
        "p95": w("95%"),
        "p99": w("99%"),
        "err": fails / total * 100,
    }


def main() -> int:
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    files = sorted(glob.glob(os.path.join(root, "*_stats.csv")))
    if not files:
        print(f"{root} 下没有 *_stats.csv")
        return 1
    print(f"| 轮次 | 请求数 | RPS | p50 | p95 | p99 | 错误率 |")
    print("|---|---|---|---|---|---|---|")
    results = []
    for path in files:
        s = summarize(path)
        if not s:
            continue
        results.append(s)
        print(f"| {os.path.basename(path).replace('_stats.csv', '')} | {s['reqs']} | {s['rps']:.1f} | "
              f"{s['p50']:.0f} ms | {s['p95']:.0f} ms | {s['p99']:.0f} ms | {s['err']:.2f}% |")
    if len(results) > 1:
        print(f"\n中位数：RPS {statistics.median(r['rps'] for r in results):.1f}，"
              f"p50 {statistics.median(r['p50'] for r in results):.0f} ms，"
              f"p95 {statistics.median(r['p95'] for r in results):.0f} ms，"
              f"p99 {statistics.median(r['p99'] for r in results):.0f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
