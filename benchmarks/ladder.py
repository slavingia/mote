"""One table per arm: tokens, requests, seconds, dollars and grade, over the tasks that ran, and the same rows as a
CSV, so a graph can be drawn from them.

    python benchmarks/ladder.py            # markdown, for a pull request or a workflow summary
    python benchmarks/ladder.py --write    # also save results/ladder.md and results/ladder.csv

An arm is a label in the result file name (`vat-haiku-1.json` is the task vat, the arm haiku, run 1), so the same
harness on several models, or two harnesses on the same model, land in one table. Grades come from `grade.py --solo`,
which scores each submission against the reference diff carried in its own result file.
"""
import csv
import json
import sys
from pathlib import Path

from report import PRICES

B = Path(__file__).resolve().parent
R = B / "results"
SOLO_DIR = R / "grading" / "solo"  # one file per arm when the arms run as separate jobs


def scored():
    """Every score `grade.py --solo` wrote, keyed by task-arm-run."""
    got = {}
    for f in sorted(SOLO_DIR.glob("grades*.json")):
        got.update(json.loads(f.read_text()))
    return got


def points():
    """One row per result on disk: the arm, what it cost, how long it took, and how it scored."""
    got = scored()
    rows = []
    for f in sorted(R.glob("*.json")):
        r = json.loads(f.read_text())
        head = f.stem.rsplit("-", 1)[0]
        label = head[len(r["task"]) + 1:] if head.startswith(r["task"] + "-") else r["agent"]
        u = r["usage"]
        price = PRICES.get(r.get("model") or "")
        dollars = None
        if price:
            i, o, read = price
            dollars = (u.get("in", 0) * i + u.get("write", 0) * i * 1.25 + u.get("read", 0) * read
                       + u.get("out", 0) * o) / 1e6
        grade = got.get(f.stem, {}).get("score")
        rows.append(dict(arm=label, agent=r["agent"], model=r.get("model", "?"), task=r["task"],
                         tokens=sum(u.get(k, 0) for k in ("in", "read", "write")), requests=u.get("requests", 0),
                         seconds=r.get("seconds", 0), dollars=dollars, grade=grade if isinstance(grade, int) else None))
    return rows


def arms(rows):
    out = {}
    for p in rows:
        a = out.setdefault(p["arm"], dict(model=p["model"], agent=p["agent"], tokens=0, requests=0, seconds=0,
                                          dollars=0.0, grades=[], tasks={}))
        a["tokens"] += p["tokens"]
        a["requests"] += p["requests"]
        a["seconds"] += p["seconds"]
        a["dollars"] += p["dollars"] or 0.0
        a["tasks"][p["task"]] = p["tokens"]
        if p["grade"] is not None:
            a["grades"].append(p["grade"])
    return out


def table(rows):
    a = arms(rows)
    if not a:
        return "no results yet: run benchmarks/run.py first"
    order = sorted(a, key=lambda k: (a[k]["agent"], a[k]["dollars"]))
    out = ["| arm | agent | model | tokens | requests | seconds | dollars | grade |",
           "|---|---|---|---:|---:|---:|---:|---:|"]
    for label in order:
        x = a[label]
        grade = "%.2f" % (sum(x["grades"]) / len(x["grades"])) if x["grades"] else "—"
        out.append("| %s | %s | %s | %s | %d | %d | $%.2f | %s |"
                   % (label, x["agent"], x["model"], f"{x['tokens']:,}", x["requests"], x["seconds"],
                      x["dollars"], grade))
    tasks = sorted({t for x in a.values() for t in x["tasks"]})
    if len(a) > 1 and tasks:
        out += ["", "| task | " + " | ".join(order) + " |", "|---|" + "---:|" * len(order)]
        for t in tasks:
            out.append("| %s | %s |" % (t, " | ".join(f"{a[l]['tasks'].get(t, 0):,}" for l in order)))
    return "\n".join(out)


def main():
    rows = points()
    print(table(rows))
    if "--write" in sys.argv:
        (R / "ladder.md").write_text(table(rows) + "\n")
        with open(R / "ladder.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["arm", "agent", "model", "task", "tokens", "requests", "seconds",
                                              "dollars", "grade"])
            w.writeheader()
            for p in rows:
                w.writerow({**p, "dollars": "" if p["dollars"] is None else "%.4f" % p["dollars"]})
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
