"""The ladder as a picture: grade against cost on the left, grade against time on the right, one point per arm.

    python benchmarks/chart.py            # results/ladder.svg
    python benchmarks/chart.py --open     # and open it

Each point is an arm summed over the tasks that ran: dollars on one axis, seconds on the other, and the mean grade
up the side. Points are coloured by which harness ran (mote or Hermes), so the same model can be read twice.
Cost is on a log scale because cheap arms are cents and dear ones are dollars.
"""
import math
import sys
from pathlib import Path

from ladder import arms, points

B = Path(__file__).resolve().parent
OUT = B / "results" / "ladder.svg"
W, H, PAD = 460, 330, 46
COLORS = {"mote": "#1f6feb", "hermes": "#d29922"}


def sx(dollars):
    return max(0.002, dollars)


def fmt_money(v):
    return "$%.2f" % v if v >= 0.01 else "$%.3f" % v


def panel(x, y, title, xs, rows, order, xlabel, money):
    """One frame with labelled points."""
    lo, hi = min(xs), max(xs)
    if money:  # log so a cent and a dollar both fit
        lo, hi = math.log10(sx(lo)), math.log10(sx(hi) * 1.25)
        at = lambda v: x + PAD + (math.log10(sx(v)) - lo) / (hi - lo) * (W - 2 * PAD)
        ticks = [0.01, 0.03, 0.1, 0.3, 1, 3, 10]
    else:
        hi = max(hi * 1.15, 1)
        at = lambda v: x + PAD + (v - lo) / (hi - lo) * (W - 2 * PAD)
        step = 100 if hi > 400 else 50
        ticks = list(range(0, int(hi) + 1, step))
    gy = lambda g: y + H - PAD - (g - 1) / 4 * (H - 2 * PAD)
    out = [f'<text x="{x + PAD}" y="{y + 18}" class="title">{title}</text>']
    for t in ticks:
        if t <= 0 or (money and (t < lo or t > hi)) or (not money and t > hi):
            continue
        px = at(t)
        out.append(f'<line x1="{px:.0f}" y1="{y + PAD - 12}" x2="{px:.0f}" y2="{y + H - PAD}" class="grid"/>')
        out.append(f'<text x="{px:.0f}" y="{y + H - PAD + 16}" class="tick" text-anchor="middle">'
                   f'{fmt_money(t) if money else f"{t}s"}</text>')
    for g in (1, 2, 3, 4, 5):
        py = gy(g)
        out.append(f'<line x1="{x + PAD}" y1="{py:.0f}" x2="{x + W - PAD}" y2="{py:.0f}" class="grid"/>')
        out.append(f'<text x="{x + PAD - 8}" y="{py + 4:.0f}" class="tick" text-anchor="end">{g}</text>')
    out.append(f'<text x="{x + W / 2:.0f}" y="{y + H - 8}" class="axis" text-anchor="middle">{xlabel}</text>')
    out.append(f'<text x="{x + 12}" y="{y + H / 2:.0f}" class="axis" transform="rotate(-90 {x + 12} {y + H / 2:.0f})"'
               f' text-anchor="middle">grade</text>')
    for label in order:
        a = rows[label]
        if not a["grades"]:
            continue
        v = a["dollars"] if money else a["seconds"]
        gx, gy_ = at(max(v, 0.002) if money else v), gy(sum(a["grades"]) / len(a["grades"]))
        color = COLORS.get(a["agent"], "#57606a")
        out.append(f'<circle cx="{gx:.0f}" cy="{gy_:.0f}" r="5" fill="{color}" fill-opacity="0.85"/>')
        out.append(f'<text x="{gx + 8:.0f}" y="{gy_ + 4:.0f}" class="label">{label}</text>')
    return out


def main():
    rows = arms(points())
    if not rows:
        print("no results yet: run benchmarks/run.py, grade.py, then this")
        return 1
    order = sorted(rows, key=lambda k: rows[k]["dollars"])
    plotted = [l for l in order if rows[l]["grades"]]
    if not plotted:
        print("no grades yet: run benchmarks/grade.py --solo first, then this")
        return 1
    xs = [max(rows[l]["dollars"], 0.002) for l in plotted]
    secs = [rows[l]["seconds"] for l in plotted]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{2 * W}" height="{H}" viewBox="0 0 {2 * W} {H}"',
             ' font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
             "<style>.title{font-size:14px;font-weight:600;fill:#1f2328}.tick{font-size:10px;fill:#57606a}"
             ".axis{font-size:11px;fill:#57606a}.label{font-size:10px;fill:#1f2328}"
             ".grid{stroke:#d8dee4;stroke-width:1}</style>",
             f'<rect width="{2 * W}" height="{H}" fill="#ffffff"/>']
    parts += panel(0, 0, "grade against cost", xs, rows, order, "total dollars, log scale", True)
    parts += panel(W, 0, "grade against time", secs, rows, order, "total seconds", False)
    parts.append('<text x="16" y="' + str(H - 16) + '" class="tick">'
                 '<tspan fill="#1f6feb">&#9679; mote</tspan>  <tspan fill="#d29922">&#9679; Hermes</tspan></text>')
    parts.append("</svg>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(parts))
    print(OUT)
    if "--open" in sys.argv:
        import subprocess
        subprocess.run(["open", str(OUT)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
