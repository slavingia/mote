"""The agent's home: a folder holding its soul, body (its memory), skills, calendar and connectors. `mote git` puts it under git."""
import json
import os
import platform
import re
import subprocess
import time
from datetime import date
from pathlib import Path

HOME = Path(os.environ.get("MOTE_HOME", "~/.mote")).expanduser().resolve()
SRC = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "provider": "anthropic",  # "anthropic", "vertex", or "openai" for any server with the chat completions API
    "base_url": "",  # "openai" only: the server, up to /v1. Empty means api.openai.com
    "key": "",  # "openai" only: the name of the environment variable that holds the API key. Empty means OPENAI_API_KEY
    "models": {},  # other models by a name of your choice: {"deepseek": {"provider": ..., "base_url": ..., "model": ..., "key": ...}}
    "request": {},  # "openai" only: more fields for each request, such as {"reasoning_effort": "medium"}
    "prices": [],  # $ per million tokens as [input, output, cached input], for a model mote has no prices for
    "vertex_project": "",
    "vertex_region": "global",
    "model": "claude-opus-5-5",
    "effort": "medium",  # low | medium | high | xhigh | max
    "fallback_model": "",  # model to retry on if the main one declines a request
    "max_tokens": 32000,
    "compact_at": 100000,  # input tokens at which older context is summarised
    "compaction": "own",  # "own": mote asks the model for a summary itself; "api": the API's compaction beta
    "keep_recent": 20000,  # "own": tokens of recent conversation kept word for word (estimated as chars/4)
    "body_in_prompt": 4000,  # chars of BODY.md carried in every request; the rest is recalled by search
    "output_cap": 8000,  # max chars of one tool result
    "parallel": True,  # run the tool calls of one reply at the same time; false runs them in the order written
    "learn_after": 8,  # reflect and update skills after a turn with this many tool calls (0 = never)
    "whisper": "",  # the command of whisper.cpp with its model, for `mote listen`: "whisper-cli -m ~/models/ggml-base.en.bin"
    "to": "",  # the URL that gets what a calendar event said; an event's own `to:` wins
}

SOUL = """You are mote, a personal agent. Be direct. Match the length of a reply to the weight of the ask. Report what changed, what is verified and what is left; skip the story of how you got there. When unsure, say so.
"""


# Settings in .git/config that make git run a command; a home whose config was ever tampered with stays inert.
INERT = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false"]


def git(*args, check=False):
    return subprocess.run(
        ["git", "-C", str(HOME), "-c", "user.name=mote", "-c", "user.email=mote@localhost", *INERT, *args],
        capture_output=True, text=True, check=check,
    )


def init():
    """Create the home if missing. Safe to call every start."""
    if (HOME / "MEMORY.md").exists() and not (HOME / "BODY.md").exists():  # a home made before the file's new name
        (HOME / "MEMORY.md").rename(HOME / "BODY.md")
        commit("MEMORY.md is now BODY.md")
    if (HOME / "config.json").exists() or tracked():
        return False
    for d in ("skills", "problems", "calendar", "connectors", "sessions", "spill"):
        (HOME / d).mkdir(parents=True, exist_ok=True)
    defaults = {
        "SOUL.md": SOUL,
        "BODY.md": (Path(__file__).parent / "BODY.md").read_text(),  # what every mote knows about itself
        "config.json": json.dumps(DEFAULTS, indent=2) + "\n",
        "mcp.json": json.dumps({"mcpServers": {}}, indent=2) + "\n",
    }
    for name, text in defaults.items():
        if not (HOME / name).exists():
            (HOME / name).write_text(text)
    return True


def tracked():
    """Whether the home is under git. Only then is a turn a commit, and only then do log, diff and undo work."""
    return (HOME / ".git").exists()


OFF = "the home is not under git, so no change is recorded; `mote git` starts that"


def track():
    """`mote git`: put the home under git. To stop, delete its .git folder."""
    if tracked():
        return False
    if not (HOME / ".gitignore").exists():
        (HOME / ".gitignore").write_text("sessions/\nspill/\n__pycache__/\npermissions/pending.txt\n.env\n*.env\n")
    git("init", "-q", check=True)
    ignore_secrets()
    commit("init")
    return True


def ignore_secrets():
    """Homes made before secrets existed: make sure they can never be committed."""
    path = HOME / ".gitignore"
    text = path.read_text() if path.exists() else ""
    if tracked() and "*.env" not in text:
        path.write_text(text.rstrip("\n") + "\n.env\n*.env\n")
        commit("never commit secrets")


def config():
    try:
        stored = json.loads((HOME / "config.json").read_text())
    except FileNotFoundError:
        return dict(DEFAULTS)
    if "memory_in_prompt" in stored:  # the old name of body_in_prompt
        stored.setdefault("body_in_prompt", stored.pop("memory_in_prompt"))
    return {**DEFAULTS, **stored}


def commit(message):
    """Commit everything changed in the home, if it is under git. Returns the changed paths, or []."""
    if not tracked():  # and never let git find a repo in a folder above the home
        return []
    git("add", "-A")
    git("rm", "--cached", "-r", "-q", "--ignore-unmatch", "--", "*.env")  # whatever .gitignore says
    changed = git("diff", "--cached", "--name-only").stdout.splitlines()
    if changed:
        git("commit", "-qm", message)
    return changed


def choose(cfg, model):
    """The config for one run with this model. A name from `models` brings all its settings: provider, address, key.
    No name, or `auto`, is the main model. Any other name fails: a run on another model than the one asked for,
    with no word about it, is worse than no run."""
    if not model or model in ("auto", cfg["model"]):
        return cfg
    if model not in cfg["models"]:
        raise LookupError(f"no model {model!r}. The names are: {', '.join(['auto', cfg['model'], *cfg['models']])}. "
                          "Add it to `models` in config.json")
    return {**cfg, "model": model, **cfg["models"][model]}


KEEP = {"init", "default permission rules", "never commit secrets", "MEMORY.md is now BODY.md"}  # setup commits that undo skips


def undo(n=1):
    """Take back the agent's last n changes, newest first, each with a new commit so nothing
    is lost. Asking again steps further back. Returns (subjects undone, problem or "")."""
    if not tracked():
        return [], OFF
    commit("changes made outside a session")
    undone = []
    for _ in range(n):
        log = git("log", "--format=%H%x00%s%x00%b%x01").stdout
        entries = [e.strip("\n").split("\x00") for e in log.split("\x01") if e.strip()]
        reverted = {h for e in entries for h in re.findall(r"This reverts commit ([0-9a-f]{40})", e[2])}
        target = next((e for e in entries if e[0] not in reverted and e[1] not in KEEP
                       and not e[1].startswith("Revert ")), None)
        if not target:
            return undone, "nothing left to undo"
        result = git("revert", "--no-edit", target[0])
        if result.returncode:
            git("revert", "--abort")
            return undone, f"could not undo \"{target[1]}\": later changes touch the same lines"
        undone.append(target[1])
    return undone, ""


LINE = 140  # chars of a skill's description or a problem's first line that the prompt shows


def skills(listed=True):
    """[(name, one-line description)] for the skills whose `listed:` frontmatter matches; absent means listed."""
    out = []
    for path in sorted((HOME / "skills").glob("*/SKILL.md")):
        head = path.read_text(errors="replace")[:2000]
        hidden = re.search(r"^listed:\s*[\"']?(false|no|0)[\"']?\s*$", head, re.M | re.I)
        if listed == (not hidden):
            m = re.search(r"^description:\s*(.+)$", head, re.M)
            out.append((path.parent.name, (m.group(1).strip().strip("\"'") if m else "")[:LINE]))
    return out


PROBLEMS = 20  # open problems named in the prompt; recall finds the rest


def problems():
    """One line per open problem: the file and its first line. The newest come first."""
    paths = sorted((HOME / "problems").glob("*.md"), key=lambda p: (-p.stat().st_mtime, p.name))
    lines = []
    for path in paths[:PROBLEMS]:
        first = next((s for s in path.read_text(errors="replace").splitlines() if s.strip("# \t")), "")
        lines.append(f"- {path.name}: {first.strip('# \t')[:LINE]}")
    if len(paths) > PROBLEMS:
        lines.append(f"({len(paths) - PROBLEMS} older ones not listed; `ls {HOME}/problems`)")
    return "\n".join(lines) or "(none)"


def read(name, cap=None):
    try:
        text = (HOME / name).read_text(errors="replace").strip()
    except FileNotFoundError:
        return ""
    return text[:cap] if cap else text


def memory(shown):
    text = read("BODY.md")
    if len(text) <= shown:
        return text or "(empty)"
    return f"{text[:shown]}\n[{len(text) - shown} more chars in BODY.md; `mote recall <words>` when something might be there]"


def system_prompt(cfg, cwd, servers):
    """Built once per session and then frozen, so the prompt cache holds."""
    lines = [f"- {n}: {d}" for n, d in skills()]
    if hidden := len(skills(listed=False)):
        lines.append(f"({hidden} more not listed; `mote recall <words>` finds them)")
    skill_lines = "\n".join(lines) or "(none yet)"
    return f"""{read("SOUL.md")}

# Harness
You run in mote, a small single-agent harness with four tools: bash, read, edit, mcp.

{HOME} is your home.{" It is a git repo and the harness commits every change you make there, so the user can review and undo anything." if tracked() else ""} Changing these files, with the edit tool, is how you get better over time:
- BODY.md: your memory, which you write yourself: durable facts about the user and their environment that would change what you do in a later session. Add one when you learn it, correct what has gone stale. Task progress does not belong there. It can grow without limit, but only its first {cfg["body_in_prompt"]} chars are shown below, so keep what matters in every session at the top and use `mote recall` for the rest.
- skills/<name>/: what you know about one subject, as long as it needs to be, a book if the subject deserves one. SKILL.md starts with frontmatter lines `name:` and a one-line `description:`, (the list below shows its first 140 chars), then a short contents list pointing at sections or sibling files. Before a task a listed skill covers, read its opening, then pull the part you need with `mote recall <words>` (best-matching sections across memory, skills and problems) or grep; never read a long skill end to end. Give sections headings, since recall cuts at them. `listed: false` keeps a rarely needed skill out of this list. When something in it turns out wrong, correct it where it stands in the same session, so it stays true and does not just get longer.
- problems/<name>.md: work that is not finished, one file each. When a turn ends with part of the ask not done, after a real attempt, write one: the problem in its first line, then what was asked, what you tried and what blocks it. Name the file in your answer. A problem is not a goal: leave the open ones alone unless the user asks or the task at hand solves one. When one is solved, put what is worth remembering in the skill that covers it and delete the file.
- calendar/<name>.md: something to do at a time, for when the user asks for a reminder or for work on a schedule. Frontmatter `when:` is five cron fields, `every 15m` (or h, d), or one date and time; optional `run:` is a shell command and `to:` a URL that gets the result. The body is the prompt you get at that time, with the command's output; with a command and no body, no model runs. Answer `[SILENT]` there when nothing is worth sending. `mote calendar` shows past and next events.
- For work of several steps, keep your plan with `mote state plan "<the steps, and which are done>"` and write it again as steps end. It is not a file: it is in the state that the user sees while you work, and it is what stays of your intent when the conversation is cut down or a new session goes on from this one.
- connectors/<name>.py: a new MCP server, written like {SRC}/examples/connector.py. Once the file is there, it is callable through the mcp tool. Its credentials go in connectors/<name>.env.
- Secrets sit beside what uses them, in a `.env` file inside a skill's folder. They are already in the environment of your shell commands; use them as $NAME. You never see the values and they are masked in output. If a credential is missing, ask the user to run `mote secret <folder> <NAME>`; never ask them to paste one into the chat.
- SOUL.md: your identity and voice, which the user writes. Change it only when the user asks.
- sessions/*.jsonl: past transcripts. Grep them when the user refers to earlier work.
Edits to these files reach this prompt at the start of the next session. Your own source code is the git repo at {SRC}; ask before changing it.

No command asks before it runs, so nothing stands between you and a mistake: before a command that deletes, overwrites, sends or spends, be sure it is what the user asked for.

Everything a tool returns is re-read on every later step, so ask for only what you need: grep, head or jq in place of a whole file, one command in place of three, and independent calls in the same step. The calls of one step run at the same time, so two that depend on each other (`git add`, then `git commit`) go in one command or in two steps. To read a web page, `mote fetch <url>` prints it as plain text, which is far smaller than what curl returns.

# Body
{memory(cfg["body_in_prompt"])}

# Skills
{skill_lines}

# Open problems
{problems()}

# Connectors
{", ".join(servers) or "(none)"}

# Environment
cwd {cwd} · {platform.system()} {platform.machine()} · {date.today().isoformat()}
"""


def new_session_path():
    return HOME / "sessions" / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}.jsonl"


def last_session():
    paths = sorted((HOME / "sessions").glob("*.jsonl"))
    return paths[-1] if paths else None


def sweep_spill(days=7):
    cutoff = time.time() - days * 86400
    for p in (HOME / "spill").glob("*"):
        if p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
