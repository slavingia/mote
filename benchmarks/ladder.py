"""One table per arm: tokens, requests, seconds, dollars and grade, over the tasks that ran.

    python benchmarks/ladder.py            # markdown, for a pull request or a workflow summary
    python benchmarks/ladder.py --write    # also save it as results/ladder.md

An arm is a label in the result file name (`vat-haiku-1.json` is the task vat, the arm haiku, run 1), so the same
harness on several models lands in one table. Grades come from `grade.py --solo`, which scores each submission
against the reference diff carried in its own result file.
"""
import json
import re
import sys
from pathlib import Path

from report import PRICES

B = Path(__file__).resolve().parent
R = B / "results"
SOLO_DIR = R / "grading" / "solo"  # one file per arm when the arms run as separate jobs


def arms():
    rows = {}
    for f in sorted(R.glob("*.json")):
        r = json.loads(f.read_text())
        head = f.stem.rsplit("-", 1)[0]
        label = head[len(r["task"]) + 1:] if head.startswith(r["task"] + "-") else r["agent"]
        u = r["usage"]
        tok = sum(u.get(k, 0) for k in ("in", "read", "write"))
        price = PRICES.get(r.get("model") or "")
        dollars = None
        if price:
            i, o, read = price
            dollars = (u.get("in", 0) * i + u.get("write", 0) * i * 1.25 + u.get("read", 0) * read
                       + u.get("out", 0) * o) / 1e6
        row = rows.setdefault(label, dict(model=r.get("model", "?"), tasks={}, tok=0, req=0, sec=0, dollars=0.0,
                                          grades=[], missing=0))
        row["tok"] += tok
        row["req"] += u.get("requests", 0)
        row["sec"] += r.get("seconds", 0)
        row["dollars"] += dollars or 0.0
        row["tasks"][r["task"]] = tok
        if dollars is None:
            row["missing"] += 1
    for f in sorted(SOLO_DIR.glob("grades*.json")):
        for key, got in json.loads(f.read_text()).items():
            m = re.fullmatch(r"(.+)-([a-z0-9]+)-(\d+)", key)
            if m and isinstance(got.get("score"), int) and m.group(2) in rows:
                rows[m.group(2)]["grades"].append(got["score"])
    return rows


def money(v):
    return "$%.2f" % v


def main():
    rows = arms()
    if not rows:
        print("no results yet: run benchmarks/run.py first")
        return 1
    order = sorted(rows, key=lambda k: rows[k]["dollars"])
    out = ["| arm | model | tokens | requests | seconds | dollars | grade |", "|---|---|---:|---:|---:|---:|---:|"]
    for label in order:
        r = rows[label]
        grade = "%.2f" % (sum(r["grades"]) / len(r["grades"])) if r["grades"] else "—"
        out.append("| %s | %s | %s | %d | %d | %s | %s |"
                   % (label, r["model"], f"{r['tok']:,}", r["req"], r["sec"], money(r["dollars"]), grade))
    tasks = sorted({t for r in rows.values() for t in r["tasks"]})
    if len(rows) > 1 and tasks:
        out += ["", "| task | " + " | ".join(order) + " |", "|---|" + "---:|" * len(order)]
        for t in tasks:
            out.append("| %s | %s |" % (t, " | ".join(f"{rows[a]['tasks'].get(t, 0):,}" for a in order)))
    text = "\n".join(out)
    print(text)
    if "--write" in sys.argv:
        (R / "ladder.md").write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
