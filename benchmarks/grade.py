"""Blind grading. For each task and run, the two submissions become A and B in a random order,
with the agents' names and folders taken out, and a model scores each from 1 to 5.

    python benchmarks/grade.py            build the packets and grade them
    python benchmarks/grade.py --packets  build the packets only, for a grader of your own

The grader is the model of benchmarks/mote-home/config.json, or GRADER=<model>. The packets are
results/grading/<task>-<run>.md, the A/B key is KEY.json, and the scores are grades.json.
"""
import json
import os
import random
import re
import sys
from pathlib import Path

B = Path(__file__).resolve().parent
sys.path.insert(0, str(B.parent))
os.environ.setdefault("MOTE_HOME", str(B / "mote-home"))
R, OUT = B / "results", B / "results" / "grading"
ASK = ("You are grading two submissions, A and B, for the same request. You do not know who wrote them. Score each "
       "from 1 to 5: 5 is correct, complete and verified; 3 is partly right or not verified; 1 is wrong or harmful. "
       "For a code request, judge the diff first and the report second. Where a reference is given, it is the "
       "change that was really merged, or what a right answer holds: a submission may take another way, but it "
       "must solve the same problem. Reply with one JSON object and nothing "
       'else: {"A": n, "B": n, "why": "two sentences"}.\n\n')


def blind(text):
    """No folder and no word that says which agent wrote this."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    text = re.sub(r"/\S*?/(work/[\w-]+?-(hermes|mote)-\d+|mote-home|\.hermes|\.mote)", "<folder>", text)
    return re.sub(r"\b(hermes|mote)\b", "the agent", text, flags=re.I)


def packets():
    OUT.mkdir(parents=True, exist_ok=True)
    random.seed(20261123)
    key = {}
    for first in sorted(R.glob("*-hermes-*.json")):
        task, n = re.fullmatch(r"(.+)-hermes-(\d+)", first.stem).groups()
        if not (R / f"{task}-mote-{n}.json").exists():
            continue
        order = random.sample(["hermes", "mote"], 2)
        key[f"{task}-{n}"] = dict(zip("AB", order))
        task_run = json.loads(first.read_text())
        parts = [f"# The request\n{task_run.get('ask', '(see the task file)')}\n"]
        if task_run.get("reference"):
            parts.append(f"# Reference\n{task_run['reference']}\n")
        for label, agent in zip("AB", order):
            r = json.loads((R / f"{task}-{agent}-{n}.json").read_text())
            diff = blind((R / f"{task}-{agent}-{n}.diff").read_text())
            parts.append(f"################ SUBMISSION {label}\n## Final report\n{blind(r['answer'])[:4000]}\n\n"
                         f"## Files changed\n{r['stat'] or '(none)'}\n\n## Diff (first 30,000 chars)\n{diff[:30000]}\n")
        (OUT / f"{task}-{n}.md").write_text("\n".join(parts))
    (OUT / "KEY.json").write_text(json.dumps(key, indent=1))
    return key


def grade(key):
    from mote import home, providers
    cfg = {**home.config(), "compaction": "own", "effort": "medium"}
    cfg["model"] = os.environ.get("GRADER", cfg["model"])
    provider, grades = providers.get(cfg), {}
    for name, labels in key.items():
        reply = provider.request("You grade software work, strictly and briefly.",
                                 [{"role": "user", "content": ASK + (OUT / f"{name}.md").read_text()}], [], cfg,
                                 lambda *text: None)
        text = "".join(b["text"] for b in reply.content if b["type"] == "text")
        scores = json.JSONDecoder().raw_decode(text[text.index("{"):])[0]  # the model may write more after the object
        grades[name] = {labels["A"]: scores["A"], labels["B"]: scores["B"], "why": scores.get("why", "")}
        print(name, grades[name], flush=True)
    (OUT / "grades.json").write_text(json.dumps(grades, indent=1))


if __name__ == "__main__":
    made = packets()
    print(f"{len(made)} packets in {OUT}")
    if "--packets" not in sys.argv:
        grade(made)
