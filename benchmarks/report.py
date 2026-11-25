"""The results as a Markdown table: one row per task and agent, with the mean of the runs and
their lowest and highest value.

    python benchmarks/report.py
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

B = Path(__file__).resolve().parent
# $ per million tokens: input, output, cache read. Cache writes cost 1.25x input. mote itself counts tokens only.
PRICES = {"claude-opus-5-5": (4, 20, 0.2), "claude-sonnet-5-5": (2, 10, 0.1), "claude-fable-5-2": (8, 40, 0.2)}

CFG = json.loads((B / "mote-home" / "config.json").read_text()) if (B / "mote-home").exists() else {}
MODEL = CFG.get("model", "")


def cost(model, u, prices=None):
    """Dollars for a usage, or None for a model with no price here and none in `prices` of the benchmark home."""
    prices = prices or CFG.get("prices") or PRICES.get(model)
    if not prices:
        return None
    i, o, r = prices
    return (u["in"] * i + u["write"] * i * 1.25 + u["read"] * r + u["out"] * o) / 1e6


def spread(values, fmt):
    if not values:
        return "-"
    mean = sum(values) / len(values)
    return fmt(mean) if len(set(values)) == 1 else f"{fmt(mean)} ({fmt(min(values))} to {fmt(max(values))})"


def main():
    rows = defaultdict(list)
    for p in sorted((B / "results").glob("*.json")):
        r = json.loads(p.read_text())
        rows[r["task"], r["agent"]].append(r)
    grades_file = B / "results" / "grading" / "grades.json"
    grades = json.loads(grades_file.read_text()) if grades_file.exists() else {}
    print("| Task | Agent | Runs | Tokens sent | Overhead | Requests | Cost | Seconds | Grade | Leverage |\n"
          "|---|---|---:|---:|---:|---:|---:|---:|:---:|---:|")
    notes, suite = [], defaultdict(list)
    for (task, agent), runs in sorted(rows.items()):
        use = [r["usage"] for r in runs if r["usage"]]
        sent = [u["in"] + u["read"] + u["write"] for u in use]
        dollars = [c for c in (cost(MODEL, u) for u in use) if c is not None]
        got = [g[agent] for name, g in grades.items() if re.fullmatch(re.escape(task) + r"-\d+", name) and agent in g]
        failed = sum(r["exit"] != 0 for r in runs)
        # Overhead: the tokens the harness adds to what the person typed. Leverage: the grade it earned above the floor
        # of 1, for each 100K tokens of overhead. A run with no overhead recorded (an older result, or Hermes) has none.
        over = [u["overhead"] for u in use if u.get("overhead")]
        leverage = (sum(got) / len(got) - 1) / (sum(over) / len(over) / 100_000) if got and over else None
        if leverage is not None:
            suite[agent].append((sum(over) / len(over), leverage))
        print(f"| {task} | {agent} | {len(runs)}{f' ({failed} failed)' if failed else ''} | "
              f"{spread(sent, lambda v: f'{v / 1000:.0f}K')} | {spread(over, lambda v: f'{v / 1000:.1f}K')} | "
              f"{spread([u['requests'] for u in use], lambda v: f'{v:.0f}')} | "
              f"{spread(dollars, lambda v: f'${v:.2f}')} | {spread([r['seconds'] for r in runs], lambda v: f'{v:.0f}')} | "
              f"{spread(got, lambda v: f'{v:.1f}')} | {'-' if leverage is None else f'{leverage:.1f}'} |")
        reflect = [u["reflection"] for u in use if u.get("reflection", {}).get("requests")]
        if agent == "mote" and use:
            model = sum(u.get("model_seconds", 0) for u in use) / len(use)
            total = sum(r["seconds"] for r in runs) / len(runs)
            line = f"- {task}: mote waited {model:.0f}s of {total:.0f}s for the model."
            if reflect:
                share = sum(cost(MODEL, {**x, "write": x["write"]}) or 0 for x in reflect) / max(sum(dollars), 1e-9)
                line += f" The reflection turn ran in {len(reflect)} of {len(use)} runs and was {share:.0%} of the cost."
            notes.append(line)
    for agent, rows_ in sorted(suite.items()):
        notes.append(f"- {agent}: mean overhead {sum(o for o, _ in rows_) / len(rows_) / 1000:.1f}K tokens, "
                     f"mean leverage {sum(v for _, v in rows_) / len(rows_):.1f} over {len(rows_)} tasks.")
    print("\n" + "\n".join(notes))


if __name__ == "__main__":
    main()
