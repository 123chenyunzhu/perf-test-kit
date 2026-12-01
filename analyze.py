"""把一轮阶梯压测的 CSV 汇总成一张表，用来判定拐点。

    python analyze.py results/20261201-101500-before

判定规则只有一条：**首个 p95 > 200 ms 或错误率 > 1% 的档位就是拐点**。
规则本身在 `knee_of()` 里，不依赖文件系统，测试见 tests/test_analyze.py。
"""

from __future__ import annotations

import csv
import glob
import os
import re
import sys

KNEE_P95_MS = 200.0
KNEE_ERROR_RATE = 1.0


def load(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def tier_of(path: str) -> int:
    return int(re.search(r"u(\d+)_stats", os.path.basename(path)).group(1))


def aggregate(rows: list[dict]) -> dict:
    """按请求数把各接口加权成一行；locust 的 Aggregated 行不要传进来。"""
    total = sum(int(r["Request Count"]) for r in rows)
    fails = sum(int(r["Failure Count"]) for r in rows)
    weight = max(total, 1)

    def weighted(col: str) -> float:
        return sum(float(r[col]) * int(r["Request Count"]) for r in rows) / weight

    slowest = max(rows, key=lambda r: float(r["95%"]))
    return {
        "requests": total,
        "failures": fails,
        "rps": sum(float(r["Requests/s"]) for r in rows),
        "p50": weighted("50%"),
        "p95": weighted("95%"),
        "p99": weighted("99%"),
        "error_rate": fails / weight * 100,
        "slowest": slowest["Name"],
    }


def signal_of(stats: dict) -> str:
    """这一档离拐点还有多远——超了就给出是谁超的。"""
    if stats["error_rate"] > KNEE_ERROR_RATE:
        return f"错误率超 1%（{stats['slowest']}）"
    if stats["p95"] > KNEE_P95_MS:
        return f"p95 超 200ms（{stats['slowest']}）"
    return ""


def knee_of(tiers: list[tuple[int, dict]]) -> int | None:
    """tiers 必须是按并发升序排好的 (并发, 统计)，返回首个越界的档位。"""
    for tier, stats in tiers:
        if signal_of(stats):
            return tier
    return None


def summarize(directory: str) -> tuple[list[tuple[int, dict]], int | None]:
    files = sorted(glob.glob(os.path.join(directory, "u*_stats.csv")), key=tier_of)
    tiers: list[tuple[int, dict]] = []
    for path in files:
        rows = [r for r in load(path) if r.get("Name") not in (None, "", "Aggregated")]
        if rows:
            tiers.append((tier_of(path), aggregate(rows)))
    return tiers, knee_of(tiers)


def render(tiers: list[tuple[int, dict]], knee: int | None, directory: str) -> str:
    lines = [
        f"结果目录：{directory}\n",
        "| 并发 | 请求数 | RPS | p50 | p95 | p99 | 错误率 | 瓶颈信号 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for tier, s in tiers:
        lines.append(
            f"| {tier} | {s['requests']} | {s['rps']:.1f} | {s['p50']:.0f} ms | "
            f"{s['p95']:.0f} ms | {s['p99']:.0f} ms | {s['error_rate']:.2f}% | "
            f"{signal_of(s) or '—'} |"
        )
    verdict = f"在 {knee} 并发" if knee else "本轮没压出来，需要更高档位"
    lines.append("")
    lines.append(f"拐点（首个 p95>200ms 或错误率>1% 的档位）：{verdict}")
    return "\n".join(lines)


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python analyze.py <结果目录>")
        return 2
    tiers, knee = summarize(sys.argv[1])
    print(render(tiers, knee, sys.argv[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
