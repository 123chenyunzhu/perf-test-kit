"""阶梯加压：按 5 / 20 / 50 / 100 / 200 并发各跑一轮，把 CSV 收进同一个目录。

    python run_ladder.py --label before            # 全档
    python run_ladder.py --tiers 5 20              # 只跑前两档
    python run_ladder.py --ramp 20 --warmup 45     # 指定爬坡速率与预热时长

每档结束会打印一行汇总（RPS / p95 / 错误率），跑完再用 analyze.py 出总表。

爬坡速率单独参数化的原因：早期版本用 -r <并发数>（200 并发就是 1 秒内起 200 个用户），
200 个 on_start 登录（bcrypt，约 100 ms CPU）会一起压上来，把 200 档的第一个 30 秒打穿，
测出来的是「登录风暴」而不是稳态。现在默认 20 用户/秒，并在首档前先预热一次。
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import subprocess
import sys
from datetime import datetime

STEPS = (5, 20, 50, 100, 200)
DURATION = "2m"
RAMP = 20
WARMUP_SECONDS = 45
OUT_ROOT = "results"


def locust(args: list[str]) -> None:
    cmd = [sys.executable, "-m", "locust", "-f", "locustfile.py", "--headless",
           "--host", os.getenv("API_BASE_URL", "http://127.0.0.1:8080"),
           "--only-summary", "--loglevel", "WARNING", "--exit-code-on-error", "0"]
    subprocess.run(cmd + args, check=True)


def warmup(seconds: int) -> None:
    """先用小压力把 JIT / 连接池 / 页缓存焐热，否则首档的数字全是编译开销。"""
    print(f"预热 {seconds}s（20 用户，爬坡 5/s）", flush=True)
    locust(["-u", "20", "-r", "5", "-t", f"{seconds}s"])


def run_tier(tier: int, out_dir: str, ramp: int) -> None:
    locust(["-u", str(tier), "-r", str(ramp), "-t", DURATION,
            "--csv", os.path.join(out_dir, f"u{tier}")])


def summarize(out_dir: str, tier: int) -> str:
    path = os.path.join(out_dir, f"u{tier}_stats.csv")
    if not os.path.exists(path):
        return f"{tier:>4} 并发  —— 没有产出 CSV"
    with open(path, newline="", encoding="utf-8") as fh:
        all_rows = list(csv.DictReader(fh))
    rows = [r for r in all_rows if r.get("Name") != "Aggregated"]
    agg = [r for r in all_rows if r.get("Name") == "Aggregated"]
    if not rows:
        return f"{tier:>4} 并发  —— 空结果"
    rps = sum(float(r["Requests/s"]) for r in rows)
    total = sum(int(r["Request Count"]) for r in rows)
    fails = sum(int(r["Failure Count"]) for r in rows)
    p95_weighted = sum(float(r["95%"]) * int(r["Request Count"]) for r in rows) / max(total, 1)
    rate = fails / total * 100 if total else 0
    agg_line = f"（聚合 p95 {float(agg[0]['95%']):.0f} ms）" if agg else ""
    return f"{tier:>4} 并发  RPS {rps:6.1f}  加权 p95 {p95_weighted:6.0f} ms  错误率 {rate:5.2f}%{agg_line}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tiers", nargs="*", type=int, default=list(STEPS))
    parser.add_argument("--label", default=None, help="结果目录后缀，比如 before / after")
    parser.add_argument("--ramp", type=int, default=RAMP, help="爬坡速率，用户/秒")
    parser.add_argument("--warmup", type=int, default=WARMUP_SECONDS, help="首档前预热秒数，0 关闭")
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.join(OUT_ROOT, f"{stamp}-{args.label}" if args.label else stamp)
    os.makedirs(out_dir, exist_ok=True)
    shutil.copy("locustfile.py", out_dir)

    print(f"结果目录：{out_dir}")
    if args.warmup:
        warmup(args.warmup)
    for tier in args.tiers:
        print(f"\n=== {tier} 并发 ===", flush=True)
        run_tier(tier, out_dir, args.ramp)
        print(summarize(out_dir, tier), flush=True)
    print(f"\n全部完成：python analyze.py {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
