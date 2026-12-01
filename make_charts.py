"""给报告和 README 生成两张图，数据全部来自 results/ 里已跑出来的 CSV。

    python make_charts.py              # 写到 docs/img/*.svg

只用标准库，不引入 matplotlib —— 两张图不值得为它挂 30MB 的依赖，CI 里也少装一层。
输出 SVG 而不是 PNG：README 里放大不糊、diff 能看到改了什么、重跑不会多出二进制垃圾。

图 1  paired-200.svg  200 并发下的配对复测：池 10 / 池 30 各三次，点=单次，横线=中位数
图 2  ladder.svg      阶梯曲线：并发 vs p95 / 吞吐，改动前后各一条

刻意不做的：不画误差阴影、不把吞吐和延迟叠一张图、不做跨条件乘法。
这台机器单次 200 并发的 p95 能差 2–3 倍，图画得越平滑越像在骗人。
"""

from __future__ import annotations

import argparse
import csv
import math
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"

C10 = "#B4796A"   # 池 10 / 改动前：暖灰红，问题态
C30 = "#3B6EA5"   # 池 30 / 改动后：蓝
INK = "#1F2328"
MUTED = "#6E7781"
GRID = "#E7EBF0"
AXIS = "#CFD6DD"

PAIRED = (("pool 10", "ab3-pool10", C10), ("pool 30", "ab3-pool30", C30))
LADDER = (
    ("before · pool 10", "20261201-112659-before", C10),
    ("after · pool 30", "20261201-122405-after", C30),
)

FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,"
        "'PingFang SC','Microsoft YaHei',sans-serif")

W, H = 880, 400
PAD_L, PAD_R, PAD_T, PAD_B = 78, 22, 56, 72
PANEL_GAP = 46


def load_rows(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r.get("Name") not in (None, "", "Aggregated")]


def aggregate(path: Path) -> dict:
    """按请求数加权，和 analyze.py / ci_check.py 同一口径。"""
    rows = load_rows(path)
    total = sum(int(r["Request Count"]) for r in rows) or 1
    return {
        "total": total,
        "rps": sum(float(r["Requests/s"]) for r in rows),
        "p50": sum(float(r["50%"]) * int(r["Request Count"]) for r in rows) / total,
        "p95": sum(float(r["95%"]) * int(r["Request Count"]) for r in rows) / total,
        "p99": sum(float(r["99%"]) * int(r["Request Count"]) for r in rows) / total,
        "rate": sum(int(r["Failure Count"]) for r in rows) / total * 100,
    }


def tier_of(path: Path) -> int:
    return int(re.search(r"u(\d+)_stats", path.name).group(1))


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x: float, y: float, s: str, size: float = 11, fill: str = INK,
         anchor: str = "start", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" '
            f'fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{esc(s)}</text>')


def axis_scale(vmax: float, lo: int = 3, hi: int = 5) -> tuple[float, list[float]]:
    """取一个好看的轴：1/2/2.5/5×10^n 的步长，让刻度落在 lo–hi 格之间。返回 (轴顶, 刻度列表)。"""
    if vmax <= 0:
        return 1.0, [0.0]
    mag = 10 ** (math.floor(math.log10(vmax)) - 1)
    step = mag
    for mult in (1, 2, 2.5, 5, 10, 20, 25, 50):
        step = mag * mult
        n = math.ceil(vmax / step)
        if lo <= n <= hi:
            break
    else:
        step = mag * 10 ** math.ceil(math.log10(max(vmax / (mag * hi), 1)))
    top = step * math.ceil(vmax / step)
    ticks = [round(step * i, 4) for i in range(int(round(top / step)) + 1)]
    return top, ticks


def panel_frame(parts: list[str], x0: float, x1: float, y0: float, y1: float) -> None:
    parts.append(f'<line x1="{x0:.1f}" y1="{y1:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" '
                 f'stroke="{AXIS}" stroke-width="1"/>')


def y_grid(parts: list[str], x0: float, x1: float, y0: float, y1: float,
           top: float, ticks: list[float]) -> None:
    for t in ticks:
        yy = y1 - (t / top) * (y1 - y0)
        parts.append(f'<line x1="{x0:.1f}" y1="{yy:.1f}" x2="{x1:.1f}" y2="{yy:.1f}" '
                     f'stroke="{GRID}" stroke-width="1"/>')
        parts.append(text(x0 - 9, yy + 3.6, f"{t:g}", 10, MUTED, "end"))


def header(parts: list[str], title: str, subtitle: str, callout: str = "") -> None:
    parts.append(text(PAD_L - 2, 24, title, 13, INK, "start", "600"))
    parts.append(text(PAD_L - 2, 42, subtitle, 10.5, MUTED))
    if callout:
        parts.append(text(W - PAD_R, 24, callout, 10.5, INK, "end", "600"))


def legend(parts: list[str], items: tuple, x_right: float, y: float) -> None:
    """右对齐的横排图例：线段 + 空心点 + 文字。"""
    widths = [26 + 6 + len(name) * 5.9 for name, _, _ in items]
    x = x_right - sum(widths) - 18 * (len(items) - 1)
    for (name, _, color), w in zip(items, widths):
        parts.append(f'<line x1="{x:.1f}" y1="{y}" x2="{x + 18:.1f}" y2="{y}" '
                     f'stroke="{color}" stroke-width="2.4"/>')
        parts.append(f'<circle cx="{x + 9:.1f}" cy="{y}" r="4" fill="white" '
                     f'stroke="{color}" stroke-width="2"/>')
        parts.append(text(x + 24, y + 3.8, name, 10.5, INK))
        x += w + 18


def svg_open() -> list[str]:
    return [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
            f'width="{W}" height="{H}" role="img">',
            f'<rect width="{W}" height="{H}" fill="white"/>']


def fig_paired(out: Path) -> Path:
    runs = {}
    for name, folder, _ in PAIRED:
        runs[name] = [aggregate(f) for f in sorted((RESULTS / folder).glob("r*_stats.csv"))]

    med10_p95 = statistics.median(r["p95"] for r in runs["pool 10"])
    med30_p95 = statistics.median(r["p95"] for r in runs["pool 30"])
    med10_rps = statistics.median(r["rps"] for r in runs["pool 10"])
    med30_rps = statistics.median(r["rps"] for r in runs["pool 30"])
    drop = (med30_p95 - med10_p95) / med10_p95 * 100
    gain = (med30_rps - med10_rps) / med10_rps * 100

    parts = svg_open()
    header(parts, "Paired re-measurement at 200 concurrent users",
           "3 runs per pool on the same machine · dot = one run · bar = median",
           callout=f"p95 {med10_p95:.0f} → {med30_p95:.0f} ms ({drop:+.0f}%)   ·   "
                   f"RPS {med10_rps:.0f} → {med30_rps:.0f} ({gain:+.1f}%)")

    pw = (W - PAD_L - PAD_R - PANEL_GAP) / 2
    panels = (
        ("p95", "p95 latency (ms)", "lower is better"),
        ("rps", "Throughput (RPS)", "higher is better"),
    )

    for i, (key, title, hint) in enumerate(panels):
        x0 = PAD_L + i * (pw + PANEL_GAP)
        x1 = x0 + pw
        y0, y1 = PAD_T + 18, H - PAD_B   # 让出副标题那一行，否则面板标题压在副标题上
        vmax = max(r[key] for name in runs for r in runs[name])
        top, ticks = axis_scale(vmax * 1.12)

        y_grid(parts, x0, x1, y0, y1, top, ticks)
        panel_frame(parts, x0, x1, y0, y1)
        parts.append(text(x0, y0 - 14, title, 12, INK, "start", "600"))
        parts.append(text(x1, y0 - 14, hint, 10, MUTED, "end"))

        def yp(v: float) -> float:
            return y1 - (v / top) * (y1 - y0)

        for j, (name, folder, color) in enumerate(PAIRED):
            vals = [r[key] for r in runs[name]]
            cx = x0 + (0.30 if j == 0 else 0.70) * pw
            med = statistics.median(vals)
            parts.append(text(cx, y1 + 22, name, 11.5, color, "middle", "600"))

            # 先画中位数横线，再把单次点盖在上面 —— 否则中间那个点会被线遮住
            parts.append(f'<line x1="{cx - 30:.1f}" y1="{yp(med):.1f}" x2="{cx + 30:.1f}" '
                         f'y2="{yp(med):.1f}" stroke="{color}" stroke-width="3.2" '
                         f'stroke-linecap="round" opacity="0.75"/>')
            for k, v in enumerate(sorted(vals)):
                ox = (k - (len(vals) - 1) / 2) * 24
                parts.append(f'<circle cx="{cx + ox:.1f}" cy="{yp(v):.1f}" r="4.4" '
                             f'fill="{color}" stroke="white" stroke-width="1"/>')
            parts.append(text(cx + 36, yp(med) + 4, f"{med:.0f}", 11.5, color, "start", "700"))

    parts.append(text(2, H - 10, "Source: results/ab3-pool10 · results/ab3-pool30 · regenerate with make_charts.py",
                      9, MUTED))
    parts.append("</svg>")
    path = out / "paired-200.svg"
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def fig_ladder(out: Path) -> Path:
    parts = svg_open()
    header(parts, "Step-load ladder on one machine", "")

    series = {}
    for name, folder, color in LADDER:
        files = sorted((RESULTS / folder).glob("u*_stats.csv"), key=tier_of)
        series[name] = [(tier_of(f), aggregate(f)) for f in files]

    tiers = [5, 20, 50, 100, 200]
    pw = (W - PAD_L - PAD_R - PANEL_GAP) / 2
    panels = (("p95", "p95 latency (ms)"), ("rps", "Throughput (RPS)"))

    for i, (key, title) in enumerate(panels):
        x0 = PAD_L + i * (pw + PANEL_GAP)
        x1 = x0 + pw
        y0, y1 = PAD_T + 18, H - PAD_B
        vmax = max(v[key] for s in series.values() for _, v in s)
        top, ticks = axis_scale(vmax * 1.1)

        y_grid(parts, x0, x1, y0, y1, top, ticks)
        parts.append(text(x0, y0 - 14, title, 12, INK, "start", "600"))

        def xp(t: int) -> float:
            lo, hi = math.log10(5), math.log10(200)
            return x0 + (math.log10(t) - lo) / (hi - lo) * pw

        def yp(v: float) -> float:
            return y1 - (v / top) * (y1 - y0)

        for t in tiers:
            parts.append(text(xp(t), y1 + 18, str(t), 10, MUTED, "middle"))

        if key == "p95":
            ky = yp(200)
            parts.append(f'<line x1="{x0:.1f}" y1="{ky:.1f}" x2="{x1:.1f}" y2="{ky:.1f}" '
                         f'stroke="{MUTED}" stroke-width="1" stroke-dasharray="5 4"/>')
            parts.append(text(x0 + 4, ky - 6, "knee threshold 200 ms", 9, MUTED))

        # 末端数字：高的一支标在点上方、低的一支标在点下方；带白色描边，压在线上也读得清
        ends = {name: series[name][-1][1][key] for name, _, _ in LADDER}
        hi_name = max(ends, key=ends.get)
        labels = []
        for name, folder, color in LADDER:
            pts = [(xp(t), yp(v[key])) for t, v in series[name]]
            d = "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)
            parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2.2" '
                         f'stroke-linejoin="round"/>')
            for px, py in pts:
                parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="white" '
                             f'stroke="{color}" stroke-width="2"/>')
            dy = -10 if name == hi_name else 26
            labels.append(
                f'<text x="{xp(200) - 10:.1f}" y="{yp(ends[name]) + dy:.1f}" '
                f'font-family="{FONT}" font-size="10.5" fill="{color}" text-anchor="end" '
                f'font-weight="700" paint-order="stroke" stroke="white" stroke-width="3.2">'
                f'{ends[name]:.0f}</text>')
        parts.extend(labels)

        panel_frame(parts, x0, x1, y0, y1)

    parts.append(text(W / 2, H - PAD_B + 40, "concurrent users (log scale) · 2 min per step · 30 s cooldown between steps", 10, MUTED, "middle"))
    legend(parts, LADDER, W - PAD_R, 24)
    parts.append(text(W - PAD_R, H - 10,
                      "Source: results/20261201-112659-before · results/20261201-122405-after",
                      9, MUTED, "end"))
    parts.append("</svg>")
    path = out / "ladder.svg"
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "docs" / "img"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for maker in (fig_paired, fig_ladder):
        p = maker(out)
        print(f"{p.relative_to(ROOT)}  {p.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


