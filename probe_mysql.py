"""压测期间采数据库侧的指标，用来判断瓶颈是不是在库上。

    python probe_mysql.py --seconds 120 --csv results/probe.csv

采的是 Threads_running（并发执行中的线程）与 Innodb_rows_read/Queries 的增量：
如果压测期间 rows_read 随并发线性涨、Threads_running 长时间顶在连接池上限，
那就是「库被问得太狠」而不是「应用算得慢」。
"""

from __future__ import annotations

import argparse
import csv
import os
import time
from datetime import datetime

import pymysql

KEYS = ("Threads_running", "Threads_connected", "Queries", "Com_select", "Com_insert", "Com_update", "Innodb_rows_read")


def snapshot(cur) -> dict:
    cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN (%s)" % ",".join(["%s"] * len(KEYS)), KEYS)
    return {name: int(value) for name, value in cur.fetchall()}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--csv", default=None)
    args = parser.parse_args()

    conn = pymysql.connect(host=os.getenv("DB_HOST", "127.0.0.1"),
                           port=int(os.getenv("DB_PORT", "3307")),
                           user=os.getenv("DB_USERNAME", os.getenv("DB_USER", "kit")),
                           password=os.getenv("DB_PASSWORD", "kit1234"),
                           database=os.getenv("DB_NAME", "workorder"),
                           charset="utf8mb4", autocommit=True)
    cur = conn.cursor()
    first = last = snapshot(cur)
    rows = []
    started = time.time()
    print(f"开始采样 {args.seconds}s（间隔 {args.interval}s）")
    try:
        while time.time() - started < args.seconds:
            time.sleep(args.interval)
            snap = snapshot(cur)
            rows.append({"ts": datetime.now().strftime("%H:%M:%S"), **snap})
            last = snap
        duration = time.time() - started
        qps = (last["Queries"] - first["Queries"]) / duration
        rows_per_sec = (last["Innodb_rows_read"] - first["Innodb_rows_read"]) / duration
        thread_values = [r["Threads_running"] for r in rows]
        conn_values = [r["Threads_connected"] for r in rows]
        print(f"时长 {duration:.0f}s")
        print(f"QPS(Queries/s)         : {qps:.1f}")
        print(f"Innodb_rows_read/s     : {rows_per_sec:.0f}")
        print(f"Threads_running  均值/峰值: {sum(thread_values)/len(thread_values):.1f} / {max(thread_values)}")
        print(f"Threads_connected 峰值   : {max(conn_values)}")
        print(f"SELECT/INSERT/UPDATE 增量: "
              f"{last['Com_select']-first['Com_select']} / {last['Com_insert']-first['Com_insert']} / "
              f"{last['Com_update']-first['Com_update']}")
        if args.csv:
            with open(args.csv, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            print(f"明细已写入 {args.csv}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
