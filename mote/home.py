"""The agent's home: a folder holding its soul, body (its memory), skills, calendar and connectors. `mote git` puts it under git."""
import json
import os
import re
import subprocess
import time
from collections import Counter
from datetime import date
from math import log
from pathlib import Path

HOME = Path(os.environ.get("MOTE_HOME", "~/.mote")).expanduser().resolve()
SRC = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "learn_after": 8,  # after a turn with this many tool calls, one more turn to put what was learned in skills and memory (0 = never)
    "provider": "anthropic",  # "anthropic", "vertex", or "openai" for any server with the chat completions API
    "base_url": "",  # "openai" only: the server, up to /v1. Empty means api.openai.com
    "key": "",  # "openai" only: the name of the environment variable that holds the API key. Empty means OPENAI_API_KEY
    "models": {},  # other models by a name of your choice: {"deepseek": {"provider": ..., "base_url": ..., "model": ..., "key": ...}}
    "request": {},  # "openai" only: more fields for each request, such as {"reasoning_effort": "medium"}
    "vertex_project": "",
    "vertex_region": "global",
    "model": "claude-opus-5-5",
    "effort": "medium",  # low | medium | high | xhigh | max
    "max_tokens": 32000,
    "compact_at": 100000,  # input tokens at which mote asks the model for a summary of the older context
    "keep_recent": 20000,  # tokens of recent conversation kept word for word (estimated as chars/4)
    "output_cap": 8000,  # max chars of one tool result
    "parallel": True,  # run the tool calls of one reply at the same time; false runs them in the order written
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
    if (HOME / "config.json").exists() or tracked():
        return False
    for d in ("skills", "problems", "calendar", "connectors", "sessions", "spill"):
        (HOME / d).mkdir(parents=True, exist_ok=True)
    defaults = {
        "SOUL.md": SOUL,
        "BODY.md": (Path(__file__).parent / "BODY.md").read_text(),  # empty: what every mote knows about itself is in HARNESS.md
        "config.json": json.dumps(DEFAULTS, indent=2) + "\n",
        "mcp.json": json.dumps({"mcpServers": {}}, indent=2) + "\n",
    }
    for name, text in defaults.items():
        if not (HOME / name).exists():
            (HOME / name).write_text(text)
    return True


def tracked():
    """Whether the home is under git. Only then is a turn a commit."""
    return (HOME / ".git").exists()


def track():
    """`mote git`: put the home under git. To stop, delete its .git folder."""
    if tracked():
        return False
    if not (HOME / ".gitignore").exists():
        (HOME / ".gitignore").write_text("sessions/\nspill/\n__pycache__/\n.env\n*.env\n")
    git("init", "-q", check=True)
    commit("init")
    return True


def config():
    try:
        stored = json.loads((HOME / "config.json").read_text())
    except FileNotFoundError:
        return dict(DEFAULTS)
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






STOP = {"the", "and", "for", "with", "that", "this", "from", "into", "not", "are", "was", "you", "but", "all", "can",
        "how", "what", "when", "why", "who", "its", "our", "your", "them", "then", "than", "has", "have", "does", "did"}


def words(text):
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 and w not in STOP}


def named():
    """[(folder name, the one-line description)] for every skill in skills/, from its frontmatter."""
    out = []
    for path in sorted((HOME / "skills").glob("*/SKILL.md")):
        try:
            head = path.read_text(errors="replace")[:2000]
        except OSError:
            continue
        found = re.search(r"^description:\s*(.+)$", head, re.M)
        out.append((path.parent.name, (found.group(1).strip().strip("\"'") if found else "")[:140]))
    return out


def match(text, k=3):
    """The skills whose name, or failing that description, shares a telling word with this text: the harness names them
    under the message, so no session lists the tree or greps it for names. A word most skills have is not telling, so
    "github" on its own names nothing while "puma" names the puma skill. Nothing when nothing fits, as with most asks."""
    asked, skills = words(text), named()
    if not asked or not skills:
        return []
    in_name = Counter(w for name, _ in skills for w in asked & words(name))
    in_description = Counter(w for _, description in skills for w in asked & words(description))
    rare = len(skills) // 20 + 1  # a word in a twentieth of the skills, or fewer, is worth naming one for
    telling = {w for w in asked if in_name[w] <= rare or in_description[w] <= rare * 3}
    weight = {w: log(1 + len(skills) / (1 + in_name[w] + in_description[w] / 3)) for w in telling}
    scored = []
    for name, description in skills:
        hit = 3 * sum(weight[w] for w in telling & words(name)) + sum(weight[w] for w in telling & words(description))
        if hit:
            scored.append((hit, name))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [name for _, name in scored[:k]]


def with_skills(text):
    """The message as the model sees it, plus the skills that may cover it. Named by the harness because a session that
    had to find them would list the skills or grep them, which is the index this prompt stopped carrying by another road."""
    names = match(text) if text else []
    return f"{text}\n\n(skills that may cover this: {', '.join(names)})" if names else text


def read(name, cap=None):
    try:
        text = (HOME / name).read_text(errors="replace").strip()
    except FileNotFoundError:
        return ""
    return text[:cap] if cap else text


def system_prompt(cwd):
    """The soul, and where to read more. Built once per session and then frozen, so the prompt cache holds. Nothing
    else is here: an ask that needs no tool costs these lines, and one that does reads the first part of HARNESS.md,
    which names the next thing to read. A session grows from almost nothing to what its task needs."""
    first = (SRC / "mote" / "HARNESS.md").read_text().split("\n## ")[0].count("\n")
    return f"""{read("SOUL.md")}

You run in mote. Home {HOME} · cwd {cwd} · {date.today().isoformat()}.
Answer from what you know when that is enough. Before the first tool call of any other task, read the first {first} lines of {SRC}/mote/HARNESS.md: they say how your tools, memory and skills work and what to read next.
"""


def new_session_path():
    return HOME / "sessions" / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}.jsonl"


def last_session():
    paths = sorted((HOME / "sessions").glob("*-*.jsonl"))  # a session has a time and a mark; calendar.jsonl is not one
    return paths[-1] if paths else None


def sweep_spill(days=7):
    cutoff = time.time() - days * 86400
    for p in (HOME / "spill").glob("*"):
        if p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
