#!/usr/bin/env python3
"""The line budget: `mote/` has to stay small enough that one person can read all of it.

The number is 2,700 and it is enforced, not discussed. What counts is the lines a reader has to
understand: blank lines and whole-line comments are free, docstrings are not (they are prose inside the
code, and a harness that explains itself in 900 lines of docstrings is not small).

    python3 scripts/loc.py              # the table, the total, and the headroom
    python3 scripts/loc.py --physical   # physical lines instead
    python3 scripts/loc.py --quiet      # just the number

Exits 1 over budget, which is what CI runs. Budget applies to `mote/` only: an app's home (soul, skills,
calendar) and its adapter live in the app's repo, and that is what lets every app fit in a fixed
harness.
"""
import argparse
import json
import pathlib
import sys

BUDGET = 2700
PACKAGE = "mote"


def count_lines(path):
    """(lines a reader has to understand, physical lines) for one file."""
    physical = code = 0
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            physical += 1
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                code += 1
    return code, physical


def table(root=None):
    """[(relative path, code lines, physical lines)] for every module in the package, largest first."""
    root = pathlib.Path(root or pathlib.Path(__file__).resolve().parent.parent)
    rows = []
    for path in sorted((root / PACKAGE).rglob("*.py")):
        code, physical = count_lines(path)
        rows.append((str(path.relative_to(root)), code, physical))
    return sorted(rows, key=lambda row: (-row[1], row[0]))


def total(root=None, physical=False):
    column = 2 if physical else 1
    return sum(row[column] for row in table(root))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Count mote and compare it with the budget.")
    parser.add_argument("--physical", action="store_true", help="count physical lines instead")
    parser.add_argument("--quiet", action="store_true", help="print the number only")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--root", default=None, help="repository root (default: this script's repo)")
    args = parser.parse_args(argv)

    rows = table(args.root)
    column = 2 if args.physical else 1
    counted = sum(row[column] for row in rows)
    headroom = BUDGET - counted
    unit = "physical lines" if args.physical else "lines"

    if args.json:
        print(json.dumps({"budget": BUDGET, "counted": counted, "headroom": headroom,
                          "files": [{"path": r[0], "lines": r[column]} for r in rows]}, indent=2))
    elif args.quiet:
        print(counted)
    else:
        width = max((len(r[0]) for r in rows), default=0)
        print(f"{'file'.ljust(width)}  {unit:>14}")
        print(f"{'-' * width}  {'-' * 14}")
        for path, code, physical in rows:
            print(f"{path.ljust(width)}  {str(code if column == 1 else physical):>14}")
        print(f"{'-' * width}  {'-' * 14}")
        print(f"{'total'.ljust(width)}  {str(counted):>14}")
        print(f"{'budget'.ljust(width)}  {str(BUDGET):>14}")
        print(f"{'headroom'.ljust(width)}  {str(headroom):>14}")

    if counted > BUDGET:
        print(f"\nOver budget by {counted - BUDGET} {unit}. Delete something before adding something.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
