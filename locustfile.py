"""工单系统的负载脚本。

压的是两条真实链路：
  读 —— 列表（默认分页 / 状态过滤 / 关键字模糊），走 AGENT 视角，数据边界最宽；
  写 —— 建单，每次生成唯一标题，绕开 60 秒幂等窗口，压完由 cleanup 脚本按前缀清掉。

比例 读:写 ≈ 10:1，贴近坐席「翻单为主、偶尔提单」的用法。

    locust -f locustfile.py --headless -u 50 -r 50 -t 2m --host http://127.0.0.1:8080
"""

from __future__ import annotations

import os
import random
import uuid

from locust import HttpUser, between, task

HOST = os.getenv("API_BASE_URL", "http://127.0.0.1:8080")
USERNAME = os.getenv("PERF_USER", "agent1")
PASSWORD = os.getenv("PERF_PASSWORD", "Agent@123")
CUSTOMER_ID = int(os.getenv("PERF_CUSTOMER_ID", "1"))
SIZE = 20
KEYWORD = os.getenv("PERF_KEYWORD", "打印机")  # 半选择性关键词：约占存量 1/8，COUNT 必须扫全表


def _sample_ticket_ids(limit: int = 300) -> list[int]:
    """详情链路要打真实存在的单号，否则 404 会把错误率算脏。"""
    try:
        import pymysql

        conn = pymysql.connect(host=os.getenv("DB_HOST", "127.0.0.1"),
                               port=int(os.getenv("DB_PORT", "3307")),
                               user=os.getenv("DB_USERNAME", os.getenv("DB_USER", "kit")),
                               password=os.getenv("DB_PASSWORD", "kit1234"),
                               database=os.getenv("DB_NAME", "workorder"), charset="utf8mb4")
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM ticket ORDER BY RAND() LIMIT %s", (limit,))
            ids = [row[0] for row in cur.fetchall()]
        conn.close()
        return ids or [1]
    except Exception:  # 没装 pymysql 或连不上库时退化成随机 id
        return list(range(1, 500))


TICKET_IDS = _sample_ticket_ids()


class TicketUser(HttpUser):
    host = HOST
    wait_time = between(0.5, 1.5)

    token: str = ""

    def on_start(self) -> None:
        resp = self.client.post(
            "/api/auth/login",
            json={"username": USERNAME, "password": PASSWORD},
            name="/api/auth/login",
        )
        resp.raise_for_status()
        self.token = resp.json()["data"]["token"]

    @property
    def auth(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    @task(4)
    def list_default(self) -> None:
        page = random.randint(1, 20)
        self.client.get(
            "/api/tickets",
            params={"page": page, "size": SIZE},
            headers=self.auth,
            name="GET /api/tickets [默认分页]",
        )

    @task(3)
    def list_by_status(self) -> None:
        self.client.get(
            "/api/tickets",
            params={"status": random.choice(["PENDING", "IN_PROGRESS", "RESOLVED"]), "size": SIZE},
            headers=self.auth,
            name="GET /api/tickets [状态过滤]",
        )

    @task(2)
    def list_by_keyword(self) -> None:
        self.client.get(
            "/api/tickets",
            params={"keyword": KEYWORD, "size": SIZE},
            headers=self.auth,
            name="GET /api/tickets [关键字]",
        )

    @task(1)
    def detail(self) -> None:
        ticket_id = random.choice(TICKET_IDS)
        self.client.get(
            f"/api/tickets/{ticket_id}",
            headers=self.auth,
            name="GET /api/tickets/{id}",
        )

    @task(1)
    def create(self) -> None:
        payload = {
            "title": f"PERF-写链路-{uuid.uuid4().hex[:12]}",
            "description": "压测自动生成，压完由 cleanup_perf_data.py 按前缀清理。",
            "priority": "MEDIUM",
            "category": "SOFTWARE",
            "customerId": CUSTOMER_ID,
        }
        self.client.post(
            "/api/tickets",
            json=payload,
            headers={**self.auth, "Idempotency-Key": str(uuid.uuid4())},
            name="POST /api/tickets",
        )
