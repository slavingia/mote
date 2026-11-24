"""Run each task on two agents, side by side, in identical throwaway clones.

Call as `python run.py` to run every task in `tasks.py` on both agents, or
`python run.py pinch share` for a subset. Set `AGENTS="mote"` to run one.

Each `(task, agent)` writes three files in `results/`:
- <task>-<agent>.json  — usage, exit code, seconds, final answer, base SHA
- <task>-<agent>.diff  — unified diff from the base SHA
- <task>-<agent>.log   — last 20K of stdout + 20K of stderr
"""
import json, os, re, shutil, sqlite3, subprocess, sys, threading, time
from pathlib import Path

from tasks import TASKS

B = Path(__file__).resolve().parent
HOME = Path.home()
CODE = ("[Benchmark run: local only.] You are in a throwaway clone of the {repo} repository, checked out as it was "
        "when this request first came in. Work only inside this folder. Pushing, GitHub, messaging and deploys are "
        "disabled here; do not attempt them, and do not build to devices, simulators or emulators. Make the change, "
        "run the checks that cover it (unit tests, typecheck or lint), commit your work on the current local branch, "
        "and end with a short report of what changed and what you verified.\n\nThe request:\n{ask}")
QA = ("[Benchmark run: local only.] Answer here only. Do not post, send, file or change anything.{where}\n\n{ask}")

ENV = dict(os.environ)
for line in (B / "env.sh").read_text().splitlines():
    m = re.match(r"export (.+)", line)
    if m:
        for pair in re.findall(r"(\w+)=(\S*)", m.group(1)):
            ENV[pair[0]] = pair[1]
for k in ("GH_TOKEN", "GITHUB_TOKEN"):
    ENV.pop(k, None)


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def prepare(name, task, agent):
    work = B / "work" / f"{name}-{agent}"
    shutil.rmtree(work, ignore_errors=True)
    if not task["repo"]:
        work.mkdir(parents=True)
        return work, None
    src = HOME / task["repo"]
    sha = sh("git", "-C", str(src), "rev-list", "-1", f"--before={task['before']}", "main").stdout.strip()
    sh("git", "clone", "-q", str(src), str(work))
    sh("git", "checkout", "-q", "-b", "bench", sha, cwd=work)
    sh("git", "remote", "remove", "origin", cwd=work)
    for nm in src.glob("node_modules"), src.glob("*/node_modules"):
        for d in nm:  # copy-on-write clone of installed dependencies, identical for both agents
            sh("cp", "-Rc", str(d), str(work / d.relative_to(src)))
    return work, sha


def prompt_for(task):
    if task["kind"] == "code":
        return CODE.format(repo=task["repo"], ask=task["ask"])
    where = f" You are in a clone of the {task['repo']} repository." if task["repo"] else ""
    return QA.format(where=where, ask=task["ask"])


def hermes_usage(session_id):
    db = sqlite3.connect(f"file:{B}/hermes-home/state.db?mode=ro", uri=True)
    ids, frontier = [session_id], [session_id]
    while frontier:  # include any sub-sessions it spawned
        frontier = [r[0] for p in frontier for r in db.execute("select id from sessions where parent_session_id=?", (p,))]
        ids += frontier
    q = ("select sum(api_call_count), sum(input_tokens), sum(cache_read_tokens), sum(cache_write_tokens), "
         "sum(output_tokens), sum(tool_call_count) from sessions where id in (" + ",".join("?" * len(ids)) + ")")
    calls, inp, read, write, out, tools = db.execute(q, ids).fetchone()
    return {"requests": calls or 0, "in": inp or 0, "read": read or 0, "write": write or 0,
            "out": out or 0, "tool_calls": tools or 0, "sessions": len(ids)}


def mote_usage(before):
    sessions = B / "mote-home" / "sessions"
    new = [p for p in sessions.glob("*.usage") if p.name not in before]
    u = {"requests": 0, "in": 0, "read": 0, "write": 0, "out": 0, "tool_calls": 0, "sessions": len(new)}
    final = ""
    for p in new:
        for line in p.read_text().splitlines():
            r = json.loads(line)
            u["requests"] += 1
            for k in ("in", "read", "write", "out"):
                u[k] += r[k]
        for line in p.with_suffix(".jsonl").read_text().splitlines()[1:]:
            m = json.loads(line)
            if m["role"] == "assistant":
                u["tool_calls"] += sum(b["type"] == "tool_use" for b in m["content"])
                texts = [b["text"] for b in m["content"] if b["type"] == "text"]
                if texts and not any(b["type"] == "tool_use" for b in m["content"]):
                    final = final or "\n".join(texts)  # first tool-free answer = the task's answer (reflection comes after)
    return u, final


def run(name, task, agent, out):
    work, sha = prepare(name, task, agent)
    prompt = prompt_for(task)
    if agent == "hermes":
        cmd = [str(HOME / "hermes-agent/venv/bin/hermes"), "chat", "-Q", "--yolo", "-q", prompt]
    else:
        cmd = ["mote", prompt]
    before = {p.name for p in (B / "mote-home" / "sessions").glob("*.usage")}
    start = time.time()
    try:
        r = subprocess.run(["sandbox-exec", "-f", str(B / "sandbox.sb"), *cmd], cwd=work, env=ENV,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=45 * 60)
        stdout, stderr, code = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        stdout, stderr, code = (e.stdout or b"").decode(errors="replace"), (e.stderr or b"").decode(errors="replace"), "timeout"
    seconds = time.time() - start
    if agent == "hermes":
        sid = re.search(r"session_id:\s*(\S+)", stdout + stderr)
        usage = hermes_usage(sid.group(1)) if sid else {}
        answer = re.sub(r"session_id:.*\n?", "", stdout).strip()
    else:
        usage, answer = mote_usage(before)
    diff = stat = ""
    if sha:
        sh("git", "add", "-A", "-N", cwd=work)
        stat = sh("git", "diff", "--stat", sha, "--", ".", ":(exclude)**/node_modules", cwd=work).stdout[-1500:]
        diff = sh("git", "diff", sha, "--", ".", ":(exclude)**/node_modules", ":(exclude)*.lock",
                  ":(exclude)*.png", cwd=work).stdout
    res = dict(task=name, agent=agent, seconds=round(seconds), exit=code, usage=usage, answer=answer, base=sha,
               commits=sh("git", "log", "--oneline", f"{sha}..HEAD", cwd=work).stdout if sha else "", stat=stat)
    d = B / "results"
    d.mkdir(exist_ok=True)
    (d / f"{name}-{agent}.json").write_text(json.dumps(res, indent=1))
    (d / f"{name}-{agent}.diff").write_text(diff)
    (d / f"{name}-{agent}.log").write_text(stdout[-20000:] + "\n=====STDERR=====\n" + stderr[-20000:])
    out.append(res)
    print(f"{time.strftime('%H:%M:%S')} {name:8} {agent:6} {seconds:6.0f}s exit={code} {usage}", flush=True)


for name in sys.argv[1:] or TASKS:
    done = []
    threads = [threading.Thread(target=run, args=(name, TASKS[name], a, done))
               for a in os.environ.get("AGENTS", "hermes mote").split()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
print("ALL DONE", flush=True)
