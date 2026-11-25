"""The ladder as a picture: grade against cost on the left, grade against time on the right, one point per arm.

    python benchmarks/chart.py            # results/ladder.svg
    python benchmarks/chart.py --open     # and open it

Each point is an arm summed over the tasks that ran: dollars on one axis, seconds on the other, and the mean grade
up the side. Points are coloured by which harness ran (mote or Hermes) and named by their model, so the same model
can be read twice. Cost is on a log scale because cheap arms are cents and dear ones are dollars; the grade axis
covers the grades that were actually scored, padded, instead of the whole 1 to 5, so the arms separate.
"""
import math
import sys
from pathlib import Path

from ladder import arms, points

B = Path(__file__).resolve().parent
OUT = B / "results" / "ladder.svg"
W, H, PAD = 540, 380, 58
MOTE, HERMES = "#1f6feb", "#d29922"


def money_ticks(lo, hi):
    """Powers and halves of ten between two dollar amounts."""
    out = []
    for e in range(-3, 3):
        for m in (1, 3):
            v = m * 10.0 ** e
            if lo <= math.log10(v) <= hi:
                out.append(v)
    return out


def panel(x, title, values, rows, order, xlabel, money, legend):
    grades = [sum(rows[l]["grades"]) / len(rows[l]["grades"]) for l in order]
    ylo, yhi = min(grades) - 0.12, max(grades) + 0.12
    if yhi - ylo < 0.6:  # a tight cluster would otherwise be one flat line
        mid = (yhi + ylo) / 2
        ylo, yhi = mid - 0.3, mid + 0.3
    ylo, yhi = max(1, ylo), min(5, yhi)
    gy = lambda g: H - PAD - (g - ylo) / (yhi - ylo) * (H - 2 * PAD)

    if money:  # log, so a cent and a dollar both fit
        lo, hi = math.log10(max(0.002, min(values))), math.log10(max(values) * 1.3)
        at = lambda v: x + PAD + (math.log10(max(0.002, v)) - lo) / (hi - lo) * (W - 2 * PAD)
        ticks = money_ticks(lo, hi)
        shown = lambda t: "$%.2f" % t if t >= 0.01 else "$%.3f" % t
    else:
        lo, hi = 0, max(values) * 1.15
        at = lambda v: x + PAD + (v - lo) / (hi - lo) * (W - 2 * PAD)
        step = max(50, int(hi / 4 / 50) * 50)
        ticks = [step * i for i in range(1, 5)]
        shown = lambda t: "%ds" % t

    out = [f'<text x="{x + PAD}" y="26" class="title">{title}</text>']
    for t in ticks:
        px = at(t)
        out.append(f'<line x1="{px:.0f}" y1="{PAD - 14}" x2="{px:.0f}" y2="{H - PAD}" class="grid"/>')
        out.append(f'<text x="{px:.0f}" y="{H - PAD + 16}" class="tick" text-anchor="middle">{shown(t)}</text>')
    for i in range(4):
        g = ylo + (yhi - ylo) * i / 3
        out.append(f'<line x1="{x + PAD}" y1="{gy(g):.0f}" x2="{x + W - PAD}" y2="{gy(g):.0f}" class="grid"/>')
        out.append(f'<text x="{x + PAD - 8}" y="{gy(g) + 4:.0f}" class="tick" text-anchor="end">{g:.2f}</text>')
    out.append(f'<text x="{x + W / 2:.0f}" y="{H - 10}" class="axis" text-anchor="middle">{xlabel}</text>')
    out.append(f'<text x="{x + 14}" y="{H / 2:.0f}" class="axis" transform="rotate(-90 {x + 14} {H / 2:.0f})"'
               f' text-anchor="middle">mean grade</text>')

    placed = []  # label boxes already taken, so a crowd of arms still reads
    for l, g in sorted(zip(order, grades), key=lambda lg: at(values[order.index(lg[0])])):
        gx, gyy = at(values[order.index(l)]), gy(g)
        color = HERMES if rows[l]["agent"] == "hermes" else MOTE
        out.append(f'<circle cx="{gx:.0f}" cy="{gyy:.0f}" r="5" fill="{color}" fill-opacity="0.9"/>')
        w = 5.6 * len(l)
        left = gx + 8 + w > x + W - PAD - 2  # no room on the right: put the name on the left instead
        press = [gx - 8 - w if left else gx + 8, gyy + 4]
        for _ in range(6):
            if all(press[0] > bx + bw or press[0] + w < bx or press[1] > by + 14 or press[1] + 14 < by
                   for bx, by, bw in placed):
                break
            press[1] += 15
        placed.append((press[0], press[1] - 4, w))
        anchor = ' text-anchor="end"' if left else ""  # outside the f-string: 3.9 forbids a backslash there
        out.append(f'<text x="{press[0]:.0f}" y="{press[1]:.0f}" class="label"{anchor}>{l}</text>')
    if legend:
        out.append(f'<text x="{x + W - PAD - 150}" y="26" class="label">'
                   f'<tspan fill="{MOTE}">&#9679; mote</tspan>  <tspan fill="{HERMES}">&#9679; Hermes</tspan></text>')
    return out


def main():
    rows = arms(points())
    if not rows:
        print("no results yet: run benchmarks/run.py, grade.py, then this")
        return 1
    plotted = [l for l in sorted(rows, key=lambda k: rows[k]["dollars"]) if rows[l]["grades"]]
    if not plotted:
        print("no grades yet: run benchmarks/grade.py --solo first, then this")
        return 1
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{2 * W}" height="{H}" viewBox="0 0 {2 * W} {H}"',
             ' font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
             "<style>.title{font-size:14px;font-weight:600;fill:#1f2328}.tick{font-size:10px;fill:#57606a}"
             ".axis{font-size:11px;fill:#57606a}.label{font-size:10px;fill:#1f2328}"
             ".grid{stroke:#e6eaef;stroke-width:1}</style>",
             f'<rect width="{2 * W}" height="{H}" fill="#ffffff"/>']
    parts += panel(0, "grade against cost", [rows[l]["dollars"] for l in plotted], rows, plotted,
                   "total dollars, log scale", True, True)
    parts += panel(W, "grade against time", [rows[l]["seconds"] for l in plotted], rows, plotted,
                   "total seconds", False, False)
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
