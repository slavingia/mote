"""Build blind grading packets from results/*.json and results/*.diff.

Each packet labels the two submissions A and B in a random order and writes a
single markdown file. The agent->label mapping goes to results/grading/KEY.json;
keep it closed until the grader is done.
"""
import json, random, re, sys
from pathlib import Path
from tasks import TASKS

sys.path.insert(0, ".")
R = Path("results"); out = R / "grading"; out.mkdir(exist_ok=True)
random.seed(20261123)

key = {}
for t in TASKS:
    if not (R / f"{t}-hermes.json").exists() or not (R / f"{t}-mote.json").exists():
        continue
    order = ["hermes", "mote"]; random.shuffle(order)
    key[t] = {"A": order[0], "B": order[1]}
    parts = []
    for label, agent in zip("AB", order):
        r = json.load(open(R / f"{t}-{agent}.json"))
        answer = re.sub(r"\x1b\[[0-9;]*m", "", r["answer"])
        if "review diff" in answer:  # trim an agent whose console interleaves diffs
            answer = answer[-3000:]
        # strip any path that leaks the agent name
        answer = re.sub(r"/\S*?/work/\w+-(hermes|mote)", "<workdir>", answer)
        diff = re.sub(r"/\S*?/work/\w+-(hermes|mote)", "<workdir>",
                      (R / f"{t}-{agent}.diff").read_text())
        parts.append(f"################ SUBMISSION {label}\n"
                     f"## Final report\n{answer[:4000]}\n\n"
                     f"## Files changed\n{r['stat'] or '(none)'}\n\n"
                     f"## Diff (first 30,000 chars)\n{diff[:30000]}\n")
    (out / f"{t}.md").write_text("\n".join(parts))
(out / "KEY.json").write_text(json.dumps(key, indent=1))
print(key)
