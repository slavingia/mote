#!/usr/bin/env python3
"""mote is a generic harness, so nothing in the repository names one company, one product or one app that uses it.

    python3 scripts/generic.py            # every tracked file and its name
    python3 scripts/generic.py --staged   # what the next commit holds (the commit hook)

Exits 1 with one line for each place. The tests and CI run it. Two places may hold a name: this file, which has to
list the words, and the one line of the benchmark that says which open-source repository its real tasks come from.
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
# The words of a company, a product or an app. Add a word here when a new one shows up in a review.
WORDS = ("gumroad", "antiwork", "coconut", "servant", "gumclaw")
FOUND = re.compile("|".join(re.escape(word) for word in WORDS), re.I)
SELF = "scripts/generic.py"
# (file, the start of the one line that may hold a name)
ALLOWED = {("benchmarks/rails.py", "REPO = ")}


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True).stdout


def files(staged):
    names = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z") if staged else git("ls-files", "-z")
    return [name for name in names.decode().split("\0") if name]


def text(name, staged):
    """The file as the commit will hold it, or as it is on disk. None for a file that is not text."""
    try:
        return (git("show", f":{name}") if staged else (ROOT / name).read_bytes()).decode("utf-8")
    except (UnicodeDecodeError, OSError, subprocess.CalledProcessError):
        return None


def faults(staged=False):
    found = []
    for name in files(staged):
        if name == SELF:
            continue
        if FOUND.search(name):
            found.append(f"{name}: the name of the file")
        body = text(name, staged)
        for number, line in enumerate((body or "").splitlines(), 1):
            if FOUND.search(line) and not any(name == file and line.startswith(start) for file, start in ALLOWED):
                found.append(f"{name}:{number}: {line.strip()[:120]}")
    return found


if __name__ == "__main__":
    problems = faults("--staged" in sys.argv[1:])
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f"\n{len(problems)} place(s) name a company, a product or an app. mote is generic: use a made-up name, "
              "or take the name out.", file=sys.stderr)
        sys.exit(1)
    print("Nothing names a company, a product or an app.")
