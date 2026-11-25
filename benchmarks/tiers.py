"""The ladder as lines against the model: grade, tokens, dollars and seconds as the model gets smarter, one line per
harness. This is the picture of the claim that a smarter model helps one harness and not the other.

    python benchmarks/tiers.py            # results/tiers.svg
    python benchmarks/tiers.py --open     # and open it

Every point is one harness on one model, summed over the tasks that ran. The x axis is the tier (haiku, sonnet, opus,
fable), so a line that climbs means the model is doing the work and a line that is flat means it is not the model.
"""
import sys
from pathlib import Path

from ladder import points

B = Path(__file__).resolve().parent
OUT = B / "results" / "tiers.svg"
TIERS = ["haiku", "sonnet", "opus", "fable"]
W, H, PAD = 620, 300, 64
MOTE, HERMES = "#1f6feb", "#d29922"
PANELS = [("grade", "mean grade", lambda v: "%.2f" % v), ("tokens", "tokens sent", None),
          ("dollars", "dollars", lambda v: "$%.2f" % v), ("seconds", "seconds", lambda v: "%ds" % v)]


def tier_of(arm):
    return next((t for t in TIERS if t in arm), None)


def by_tier(rows):
    """{(agent, tier): {tokens, dollars, seconds, grades}} over the tasks that ran."""
    out = {}
    for p in rows:
        tier = tier_of(p["arm"])
        if not tier:
            continue
        got = out.setdefault((p["agent"], tier), dict(tokens=0, dollars=0.0, seconds=0, requests=0, grades=[]))
        got["tokens"] += p["tokens"]
        got["dollars"] += p["dollars"] or 0.0
        got["seconds"] += p["seconds"]
        got["requests"] += p["requests"]
        if p["grade"] is not None:
            got["grades"].append(p["grade"])
    for got in out.values():
        got["grade"] = sum(got["grades"]) / len(got["grades"]) if got["grades"] else None
    return out


def value(got, key):
    return got.get(key)


def panel(y, key, title, fmt):
    out = [f'<text x="{PAD}" y="{y + 20}" class="title">{title}</text>']
    series = []
    for agent, color in (("mote", MOTE), ("hermes", HERMES)):
        pts = [(i, data[(agent, t)].get(key)) for i, t in enumerate(TIERS)
               if (agent, t) in data and data[(agent, t)].get(key) is not None]
        if pts:
            series.append((agent, color, pts))
    if not series:
        return out
    vals = [v for _, _, pts in series for _, v in pts]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        hi = lo + 1
    lo = 0 if key in ("dollars", "tokens", "seconds") else max(0, lo - 0.3)
    hi = hi * 1.15
    at = lambda i: PAD + i / (len(TIERS) - 1) * (W - 2 * PAD)
    ay = lambda v: y + H - PAD - (v - lo) / (hi - lo) * (H - 2 * PAD)
    for i, t in enumerate(TIERS):
        out.append(f'<text x="{at(i):.0f}" y="{y + H - PAD + 16}" class="tick" text-anchor="middle">{t}</text>')
    for k in range(4):
        v = lo + (hi - lo) * k / 3
        label = fmt(v) if fmt else ("%.1fM" % (v / 1e6) if v >= 1e6 else "%.0fK" % (v / 1e3) if v >= 1e3 else "%d" % v)
        out.append(f'<line x1="{PAD}" y1="{ay(v):.0f}" x2="{W - PAD}" y2="{ay(v):.0f}" class="grid"/>')
        out.append(f'<text x="{PAD - 8}" y="{ay(v) + 4:.0f}" class="tick" text-anchor="end">{label}</text>')
    for agent, color, pts in series:
        out.append(f'<polyline points="{" ".join(f"{at(i):.0f},{ay(v):.0f}" for i, v in pts)}" fill="none"'
                   f' stroke="{color}" stroke-width="2.5"/>')
        for i, v in pts:
            out.append(f'<circle cx="{at(i):.0f}" cy="{ay(v):.0f}" r="5" fill="{color}"/>')
            label = fmt(v) if fmt else ("%.1fM" % (v / 1e6) if v >= 1e6 else "%.0fK" % (v / 1e3) if v >= 1e3 else "%d" % v)
            out.append(f'<text x="{at(i):.0f}" y="{ay(v) - 10:.0f}" class="label" text-anchor="middle">{label}</text>')
    return out


def main():
    global data
    rows = points()
    data = by_tier(rows)
    if not data:
        print("no results yet: run benchmarks/run.py, grade.py, then this")
        return 1
    h = H * len(PANELS)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}"',
             ' font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
             "<style>.title{font-size:14px;font-weight:600;fill:#1f2328}.tick{font-size:10px;fill:#57606a}"
             ".label{font-size:10px;fill:#1f2328}.grid{stroke:#e6eaef;stroke-width:1}</style>",
             f'<rect width="{W}" height="{h}" fill="#ffffff"/>',
             f'<text x="{PAD}" y="18" class="title">The same tasks as the model gets smarter</text>',
             f'<text x="{W - PAD - 160}" y="18" class="label">'
             f'<tspan fill="{MOTE}">&#9679; mote</tspan>  <tspan fill="{HERMES}">&#9679; Hermes</tspan></text>']
    for i, (key, title, fmt) in enumerate(PANELS):
        parts += panel(28 + i * H, key, title, fmt)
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
