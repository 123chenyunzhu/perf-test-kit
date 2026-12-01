"""CI 兜底：读 locust 的 stats.csv，超过阈值就以非 0 退出。

    python ci_check.py results/ci/u10_stats.csv --max-p95 500 --max-error-rate 1

退出码：0 通过；1 超阈值；2 没有结果文件。
"""

from __future__ import annotations

import argparse
import csv
import sys


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stats", help="locust --csv 产出的 *_stats.csv")
    parser.add_argument("--max-p95", type=float, default=500.0, help="加权 p95 上限（ms）")
    parser.add_argument("--max-error-rate", type=float, default=1.0, help="错误率上限（%）")
    parser.add_argument("--min-rps", type=float, default=0.0, help="吞吐下限（RPS），0 表示不校验")
    args = parser.parse_args()

    try:
        with open(args.stats, newline="", encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if r.get("Name") not in (None, "Aggregated")]
    except FileNotFoundError:
        print(f"找不到结果文件：{args.stats}")
        return 2

    total = sum(int(r["Request Count"]) for r in rows)
    if not total:
        print("结果里一个请求都没有，判定失败")
        return 2

    fails = sum(int(r["Failure Count"]) for r in rows)
    p95 = sum(float(r["95%"]) * int(r["Request Count"]) for r in rows) / total
    rps = sum(float(r["Requests/s"]) for r in rows)
    error_rate = fails / total * 100

    print(f"请求数 {total}，RPS {rps:.1f}，加权 p95 {p95:.0f} ms，错误率 {error_rate:.2f}%")
    print(f"阈值：p95 ≤ {args.max_p95:.0f} ms，错误率 ≤ {args.max_error_rate:.2f}%，RPS ≥ {args.min_rps:.1f}")

    breached = []
    if p95 > args.max_p95:
        breached.append(f"p95 {p95:.0f} ms 超过 {args.max_p95:.0f} ms")
    if error_rate > args.max_error_rate:
        breached.append(f"错误率 {error_rate:.2f}% 超过 {args.max_error_rate:.2f}%")
    if rps < args.min_rps:
        breached.append(f"吞吐 {rps:.1f} RPS 低于 {args.min_rps:.1f}")

    if breached:
        print("不通过：" + "；".join(breached))
        return 1
    print("通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
