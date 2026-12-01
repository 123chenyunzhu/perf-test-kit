"""CI 兜底：读 locust 的 stats.csv，超过阈值就以非 0 退出。

    python ci_check.py ci/u10_stats.csv --max-p95 500 --max-error-rate 1

退出码：0 通过；1 超阈值；2 没有结果文件（或缺数据）。
判定逻辑在 `measure()` / `breaches()` 里，不读命令行也不碰文件，测试见 tests/test_ci_check.py。
"""

from __future__ import annotations

import argparse
import csv
import sys


def measure(rows: list[dict]) -> dict:
    """把 locust 各接口行按请求数加权成一个整体；没有请求时返回总数为 0 的结果。"""
    total = sum(int(r["Request Count"]) for r in rows)
    fails = sum(int(r["Failure Count"]) for r in rows)
    weight = max(total, 1)
    return {
        "requests": total,
        "failures": fails,
        "rps": sum(float(r["Requests/s"]) for r in rows),
        "p95": sum(float(r["95%"]) * int(r["Request Count"]) for r in rows) / weight,
        "error_rate": fails / weight * 100,
    }


def breaches(stats: dict, max_p95: float, max_error_rate: float, min_rps: float = 0.0) -> list[str]:
    out = []
    if stats["p95"] > max_p95:
        out.append(f"p95 {stats['p95']:.0f} ms 超过 {max_p95:.0f} ms")
    if stats["error_rate"] > max_error_rate:
        out.append(f"错误率 {stats['error_rate']:.2f}% 超过 {max_error_rate:.2f}%")
    if stats["rps"] < min_rps:
        out.append(f"吞吐 {stats['rps']:.1f} RPS 低于 {min_rps:.1f}")
    return out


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

    stats = measure(rows)
    if not stats["requests"]:
        print("结果里一个请求都没有，判定失败")
        return 2

    print(f"请求数 {stats['requests']}，RPS {stats['rps']:.1f}，"
          f"加权 p95 {stats['p95']:.0f} ms，错误率 {stats['error_rate']:.2f}%")
    print(f"阈值：p95 ≤ {args.max_p95:.0f} ms，错误率 ≤ {args.max_error_rate:.2f}%，"
          f"RPS ≥ {args.min_rps:.1f}")

    failed = breaches(stats, args.max_p95, args.max_error_rate, args.min_rps)
    if failed:
        print("不通过：" + "；".join(failed))
        return 1
    print("通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
