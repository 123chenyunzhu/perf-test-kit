"""压测期间采应用侧指标（需后端放开 management.endpoints.web.exposure.include=health,info,metrics）。

    python probe_app.py --seconds 90 --csv results/probe_app.csv

看四个数：
  hikaricp.connections.pending        排队等连接的线程数（>0 且持续，说明池是瓶颈）
  hikaricp.connections.active         正在用的连接（贴着池上限就是打满）
  hikaricp.connections.acquire        取连接平均耗时（ms），纯排队时间
  http.server.requests.active         正在处理中的请求数
  jvm.threads.live                    JVM 活线程
"""

from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.error
import urllib.request
from datetime import datetime

BASE = "http://127.0.0.1:8080/actuator/metrics/"


def measure(name: str, statistic: str = "VALUE", scale: float = 1.0) -> float:
    """取一个指标；指标不存在就返回 0，不让采样脚本挂掉。"""
    try:
        with urllib.request.urlopen(BASE + name, timeout=5) as resp:
            payload = json.load(resp)
    except (urllib.error.URLError, urllib.error.HTTPError):
        return 0.0
    for item in payload.get("measurements", []):
        if item["statistic"] == statistic:
            return float(item["value"]) * scale
    return 0.0


def acquire_ms() -> float:
    total = measure("hikaricp.connections.acquire", "TOTAL_TIME", 1000.0)
    count = measure("hikaricp.connections.acquire", "COUNT")
    return total / count if count else 0.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--csv", default=None)
    args = parser.parse_args()

    rows = []
    started = time.time()
    print(f"开始采样应用指标 {args.seconds}s")
    while time.time() - started < args.seconds:
        rows.append({
            "ts": datetime.now().strftime("%H:%M:%S"),
            "pending": measure("hikaricp.connections.pending"),
            "active": measure("hikaricp.connections.active"),
            "idle": measure("hikaricp.connections.idle"),
            "acquire_ms": acquire_ms(),
            "in_flight": measure("http.server.requests.active"),
            "jvm_threads": measure("jvm.threads.live"),
        })
        time.sleep(args.interval)

    def avg(key: str) -> float:
        return sum(r[key] for r in rows) / len(rows)

    def peak(key: str) -> float:
        return max(r[key] for r in rows)

    print(f"hikaricp.pending  均值/峰值   : {avg('pending'):.1f} / {peak('pending'):.0f}")
    print(f"hikaricp.active   均值/峰值   : {avg('active'):.1f} / {peak('active'):.0f}")
    print(f"hikaricp.idle     均值        : {avg('idle'):.1f}")
    print(f"取连接平均耗时(ms)            : {avg('acquire_ms'):.2f}")
    print(f"处理中请求 均值/峰值          : {avg('in_flight'):.1f} / {peak('in_flight'):.0f}")
    print(f"JVM 活线程 均值/峰值          : {avg('jvm_threads'):.1f} / {peak('jvm_threads'):.0f}")
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        print(f"明细已写入 {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
