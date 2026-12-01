"""ci_check.py 的阈值测试：加权口径、三条阈值各自能拦、边界不算越界、缺文件返回 2。"""

from __future__ import annotations

import ci_check


def row(name: str, count: int, p95: float, fails: int = 0, rps: float = 1.0) -> dict:
    return {
        "Name": name,
        "Request Count": str(count),
        "Failure Count": str(fails),
        "Requests/s": str(rps),
        "95%": str(p95),
    }


def test_measure_weights_p95_by_request_count():
    stats = ci_check.measure([row("GET a", 300, p95=100), row("POST b", 100, p95=500)])
    assert stats["requests"] == 400
    assert stats["p95"] == 200.0


def test_ci_scenario_passes():
    stats = ci_check.measure([row("GET a", 582, p95=34, rps=9.73)])
    assert ci_check.breaches(stats, max_p95=500, max_error_rate=1) == []


def test_slow_p95_is_caught():
    stats = ci_check.measure([row("GET a", 100, p95=650, rps=9)])
    breaches = ci_check.breaches(stats, max_p95=500, max_error_rate=1)
    assert len(breaches) == 1 and "p95" in breaches[0]


def test_error_rate_is_caught():
    stats = ci_check.measure([row("POST create", 100, p95=40, fails=3, rps=9)])
    breaches = ci_check.breaches(stats, max_p95=500, max_error_rate=1)
    assert len(breaches) == 1 and "错误率" in breaches[0]


def test_low_throughput_is_caught_only_when_a_floor_is_set():
    stats = ci_check.measure([row("GET a", 100, p95=40, rps=4)])
    assert ci_check.breaches(stats, max_p95=500, max_error_rate=1) == []
    assert ci_check.breaches(stats, max_p95=500, max_error_rate=1, min_rps=8)


def test_threshold_is_inclusive():
    # 恰好等于上限不算越界，否则会把刚好达标的 run 判红
    stats = ci_check.measure([row("GET a", 100, p95=500, fails=1, rps=9)])
    assert ci_check.breaches(stats, max_p95=500, max_error_rate=1) == []


def test_cli_returns_2_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["ci_check.py", str(tmp_path / "nope_stats.csv")])
    assert ci_check.main() == 2


def test_cli_returns_0_on_passing_file(tmp_path, monkeypatch):
    path = tmp_path / "u10_stats.csv"
    path.write_text(
        "Type,Name,Requests/s,Request Count,Failure Count,50%,95%,99%\n"
        'GET,"GET /api/tickets",9.7,582,0,11,34,83\n'
        ',"Aggregated",9.7,582,0,11,34,83\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("sys.argv", ["ci_check.py", str(path), "--max-p95", "500"])
    assert ci_check.main() == 0
