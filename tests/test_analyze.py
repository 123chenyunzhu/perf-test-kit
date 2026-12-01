"""analyze.py 的规则测试：加权口径、拐点判定、空目录。

这些用例只碰纯函数，不读真实 results/，所以毫秒级跑完、不依赖机器性能。
"""

from __future__ import annotations

import analyze


def row(name: str, count: int, p95: float, fails: int = 0, rps: float = 1.0,
        p50: float = 1.0, p99: float = 1.0) -> dict:
    return {
        "Name": name,
        "Request Count": str(count),
        "Failure Count": str(fails),
        "Requests/s": str(rps),
        "50%": str(p50),
        "95%": str(p95),
        "99%": str(p99),
    }


def test_aggregate_weights_quartiles_by_request_count():
    rows = [row("GET a", 300, p95=100, rps=10), row("GET b", 100, p95=300, rps=5)]
    stats = analyze.aggregate(rows)

    assert stats["requests"] == 400
    assert stats["rps"] == 15
    # 加权 p95 = (100*300 + 300*100) / 400 = 150，不是两档的算术平均 200
    assert stats["p95"] == 150
    assert stats["error_rate"] == 0.0


def test_aggregate_reports_slowest_endpoint_and_error_rate():
    rows = [row("GET fast", 90, p95=20), row("POST slow", 10, p95=900, fails=5)]
    stats = analyze.aggregate(rows)

    assert stats["slowest"] == "POST slow"
    assert stats["error_rate"] == 5.0
    assert analyze.signal_of(stats).startswith("错误率超 1%")


def test_signal_ignores_the_fast_endpoint_when_average_is_fine():
    # 单看 slowest 会是 900ms，但加权 p95 只有 36ms，这一档不该判拐点
    rows = [row("GET fast", 995, p95=30), row("POST slow", 5, p95=900)]
    stats = analyze.aggregate(rows)

    assert stats["slowest"] == "POST slow"
    assert stats["p95"] < analyze.KNEE_P95_MS
    assert analyze.signal_of(stats) == ""


def test_knee_is_the_first_breaching_tier_not_the_worst():
    tiers = [
        (5, dict(p95=36, error_rate=0.0, slowest="GET a")),
        (20, dict(p95=51, error_rate=0.0, slowest="GET a")),
        (100, dict(p95=84, error_rate=0.0, slowest="GET a")),
        (200, dict(p95=946, error_rate=0.0, slowest="GET a")),
    ]
    assert analyze.knee_of(tiers) == 200


def test_knee_none_when_everything_is_under_threshold():
    tiers = [(5, dict(p95=36, error_rate=0.0, slowest="GET a")),
             (50, dict(p95=66, error_rate=0.4, slowest="GET a"))]
    assert analyze.knee_of(tiers) is None


def test_error_rate_alone_can_define_the_knee():
    tiers = [(50, dict(p95=40, error_rate=0.0, slowest="GET a")),
             (100, dict(p95=40, error_rate=2.5, slowest="POST create"))]
    assert analyze.knee_of(tiers) == 100


def test_empty_directory_is_not_an_error(tmp_path):
    tiers, knee = analyze.summarize(str(tmp_path))
    assert tiers == [] and knee is None
    assert "本轮没压出来" in analyze.render(tiers, knee, str(tmp_path))
