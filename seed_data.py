"""向工单库灌入压测用的存量数据。

为什么要灌：空表上压接口，取数走不到索引与回表，量出来的是网络往返而不是数据库成本。
按 2 万张单（约等于一个中型企业半年的工单量）铺满 120 天、4 个报单人、5 种状态，
LIST / 关键字 / 分页 COUNT 才有真实的代价。

用法：
    python seed_data.py --count 20000
    python seed_data.py --clean          # 只清压测数据，不动业务数据
"""

from __future__ import annotations

import argparse
import os
import random
import sys
from datetime import datetime, timedelta

import pymysql

# 本地默认按 docker-compose 的 3307；CI 里用 MYSQL service 的 3306，靠环境变量覆盖。
DB = dict(
    host=os.getenv("DB_HOST", "127.0.0.1"),
    port=int(os.getenv("DB_PORT", "3307")),
    user=os.getenv("DB_USERNAME", os.getenv("DB_USER", "kit")),
    password=os.getenv("DB_PASSWORD", "kit1234"),
    database=os.getenv("DB_NAME", "workorder"),
    charset="utf8mb4",
)

PREFIX = "PERF-"
REQUESTERS = (2, 3, 4, 5)  # agent1 / agent2 / employee1 / employee2
STATUSES = ("PENDING", "PENDING", "IN_PROGRESS", "IN_PROGRESS", "RESOLVED", "CLOSED", "CANCELLED")
PRIORITIES = ("LOW", "MEDIUM", "MEDIUM", "HIGH", "URGENT")
CATEGORIES = ("HARDWARE", "SOFTWARE", "SOFTWARE", "NETWORK", "ACCOUNT", "OTHER")
NOUNS = ("打印机", "VPN", "邮箱", "会议室投影", "工位显示器", "门禁卡", "内网盘", "摄像头")


def connect() -> pymysql.connections.Connection:
    return pymysql.connect(**DB)


def clean(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM ticket_activity WHERE ticket_id IN (SELECT id FROM ticket WHERE title LIKE %s)", (PREFIX + "%",))
        cur.execute("DELETE FROM ticket WHERE title LIKE %s", (PREFIX + "%",))
        deleted = cur.rowcount
    conn.commit()
    return deleted


def seed(conn, count: int) -> int:
    now = datetime.now()
    rows = []
    for i in range(1, count + 1):
        day = random.randint(1, 120)
        created = now - timedelta(days=day, seconds=random.randint(0, 86_399))
        status = random.choice(STATUSES)
        assignee = random.choice(REQUESTERS[:2]) if status != "PENDING" else None
        rows.append(
            (
                f"WO-SEED-{i:06d}",
                f"{PREFIX}{random.choice(NOUNS)}无法使用 #{i:06d}",
                f"第 {i} 号压测样本：故障描述填充文本，用于让 description 也有体积，避免整行只占几十字节。",
                status,
                random.choice(PRIORITIES),
                random.choice(CATEGORIES),
                1,
                random.choice(REQUESTERS),
                assignee,
                0,
                created,
                created,
            )
        )

    sql = (
        "INSERT INTO ticket (ticket_no, title, description, status, priority, category, customer_id,"
        " requester_id, assignee_id, version, created_at, updated_at)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    )
    inserted = 0
    with conn.cursor() as cur:
        batch = 500
        for start in range(0, len(rows), batch):
            cur.executemany(sql, rows[start:start + batch])
            inserted += len(rows[start:start + batch])
            print(f"  {inserted}/{len(rows)}", flush=True)
    conn.commit()
    return inserted


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=20_000)
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args()

    conn = connect()
    try:
        if args.clean:
            print(f"清理 {clean(conn)} 行")
            return 0
        # 幂等：先清掉上一次的样本，避免重复灌
        clean(conn)
        print(f"灌入 {args.count} 行 ...")
        total = seed(conn, args.count)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM ticket")
            print(f"完成：本次 {total} 行，表内共 {cur.fetchone()[0]} 行")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
