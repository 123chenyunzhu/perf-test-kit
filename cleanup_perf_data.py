"""压测数据清理：按标题前缀删掉压测建的单与它的时间线。

    python cleanup_perf_data.py            # 清 'PERF-' 前缀（写链路造的单 + 存量样本）
    python cleanup_perf_data.py --dry-run  # 只看会删多少
"""

from __future__ import annotations

import argparse
import sys

import pymysql

from seed_data import DB, PREFIX, connect


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--prefix", default=PREFIX)
    args = parser.parse_args()

    conn = connect()
    try:
        like = args.prefix + "%"
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM ticket WHERE title LIKE %s", (like,))
            tickets = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(*) FROM ticket_activity WHERE ticket_id IN (SELECT id FROM ticket WHERE title LIKE %s)",
                (like,),
            )
            activities = cur.fetchone()[0]
            print(f"将删除 ticket {tickets} 行、ticket_activity {activities} 行")
            if args.dry_run:
                return 0
            cur.execute(
                "DELETE FROM ticket_activity WHERE ticket_id IN (SELECT id FROM ticket WHERE title LIKE %s)",
                (like,),
            )
            cur.execute("DELETE FROM ticket WHERE title LIKE %s", (like,))
            cur.execute("SELECT COUNT(*) FROM ticket")
            print(f"完成，表内剩余 {cur.fetchone()[0]} 行")
        conn.commit()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
