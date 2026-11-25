"""The agent's home: a folder holding its soul, body (its memory), skills, calendar and connectors. `mote git` puts it under git."""
import json
import os
import platform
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
    "body_in_prompt": 4000,  # chars of BODY.md carried in every request; the rest is recalled by search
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
        "BODY.md": (Path(__file__).parent / "BODY.md").read_text(),  # empty: what every mote knows about itself is in the book `harness`
        "config.json": json.dumps(DEFAULTS, indent=2) + "\n",
        "mcp.json": json.dumps({"mcpServers": {}}, indent=2) + "\n",
    }
    for name, text in defaults.items():
        if not (HOME / name).exists():
            (HOME / name).write_text(text)
    link_harness()
    return True


BUILT_IN = Path(__file__).parent / "skills"  # the books that ship with mote: one, about mote itself


def link_harness():
    """Put mote's own book in the home as a symlink to the copy the source ships, so it updates with the code and the home
    is still one tree of books. A real folder the user put there is left alone. Returns whether it made the link."""
    link, source = HOME / "skills" / "harness", BUILT_IN / "harness"
    if link.exists() or link.is_symlink() or not source.is_dir():
        return False
    try:
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(source, target_is_directory=True)
        return True
    except OSError:  # a home on a filesystem without symlinks still gets the book, as a copy
        import shutil
        shutil.copytree(source, link, dirs_exist_ok=True)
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


LINE = 140  # chars of a skill's description or a problem's first line that the prompt shows


PROBLEMS = 20  # open problems named in the prompt; recall finds the rest


STOP = {"the", "and", "for", "with", "that", "this", "from", "into", "not", "are", "was", "you", "but", "all", "can",
        "how", "what", "when", "why", "who", "its", "our", "your", "them", "then", "than", "has", "have", "does", "did"}


def words(text):
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2 and w not in STOP}


def book_folders(root=None):
    """Every folder under skills/ holding a SKILL.md, at any depth: that folder is a book, the folders below it are parts
    of it or books of their own, and a symlink is followed, so a book can point at another home or at the source tree."""
    root, seen = Path(root or HOME / "skills"), set()
    for base, folders, files in os.walk(root, followlinks=True):
        real = os.path.realpath(base)
        if real in seen:  # a symlink that leads back to a folder already walked
            folders[:] = []
            continue
        seen.add(real)
        if "SKILL.md" in files:
            yield Path(base)


def books():
    """[(book, one-line description)] for every book, named by its path under skills/, from its frontmatter."""
    out, root = [], HOME / "skills"
    for folder in book_folders(root):
        try:
            head = (folder / "SKILL.md").read_text(errors="replace")[:2000]
        except OSError:
            continue
        found = re.search(r"^description:\s*(.+)$", head, re.M)
        out.append((folder.relative_to(root).as_posix(), (found.group(1).strip().strip("\"'") if found else "")[:140]))
    return sorted(out)


def match(text, k=3):
    """The books whose name, or failing that description, shares a telling word with this text: the harness names them
    under the message, so no session lists the tree or greps it for names. A word most books have is not telling, so
    "github" on its own names nothing while "puma" names the puma book. Nothing when nothing fits, as with most asks."""
    asked, shelf = words(text), books()
    if not asked or not shelf:
        return []
    in_name = Counter(w for name, _ in shelf for w in asked & words(name))
    in_description = Counter(w for _, description in shelf for w in asked & words(description))
    rare = len(shelf) // 20 + 1  # a word in a twentieth of the books, or fewer, is worth naming one for
    telling = {w for w in asked if in_name[w] <= rare or in_description[w] <= rare * 3}
    weight = {w: log(1 + len(shelf) / (1 + in_name[w] + in_description[w] / 3)) for w in telling}
    scored = []
    for name, description in shelf:
        hit = 3 * sum(weight[w] for w in telling & words(name.replace("/", " "))) + sum(
            weight[w] for w in telling & words(description))
        if hit:
            scored.append((hit, name))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [name for _, name in scored[:k]]


def book_line(text):
    """The line naming the books that may cover this message, or nothing when none do. It is read from the ask alone: the
    notes the harness adds about a date or a client are not what the person asked about and would draw false names."""
    names = match(text) if text else []
    return f"\n\n(books that may cover this: {', '.join(names)})" if names else ""


def with_books(text):
    """The message as the model sees it, plus the books that may cover it. Named by the harness because a session that
    had to find them would list the shelf or grep it, which is the index this prompt stopped carrying by another road."""
    return text + book_line(text)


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
    books = sum(1 for _ in book_folders())
    return f"""{read("SOUL.md")}

# Harness
You run in mote, a small single-agent harness. Its tools are bash, read and edit, and mcp when a connector exists.

{HOME} is your home.{" It is a git repo and the harness commits every change you make there, so the user can review and undo anything." if tracked() else ""} Changing its files, with the edit tool, is how you get better over time. One line for each; the book `harness` has a part on each, to read before the first use of one in a session:
- BODY.md: your memory, which you write yourself: durable facts about the user and their setup. Its first {cfg["body_in_prompt"]} chars are shown below.
- skills/<name>/SKILL.md: a book on one subject, as thick as the subject is: 100,000 to 500,000 characters (a page is 1,000) is right, and 500,000 is the most. What you learn goes into the book of its subject, under a heading. Start a new book only for a new subject, never many thin ones.
- problems/<name>.md: work that is not finished. Write one when a turn ends with part of the ask not done, and name it in your answer.
- calendar/<name>.md: something to do at a time, for a reminder or for work on a schedule.
- `mote state plan "<steps>"`: your plan for work of several steps, which the user sees while you work.
- Secrets are in `.env` files and already in your shell: use $NAME. Never ask the user to paste one into the chat.
- `mote recall <words>` searches memory, skills and problems. `mote fetch <url>` prints a web page as plain text.
- SOUL.md: your identity and voice. Change it only when the user asks. sessions/*.jsonl: past transcripts, to grep.
Edits to these files reach this prompt at the start of the next session. Your own source code is the git repo at {SRC}; ask before changing it.

No command asks before it runs, so nothing stands between you and a mistake: before a command that deletes, overwrites, sends or spends, be sure it is what the user asked for.

Everything a tool returns is re-read on every later step, so ask for only what you need: grep, head or jq in place of a whole file, one command in place of three, and independent calls in the same step.

# Body
{memory(cfg["body_in_prompt"])}

# Skills
You have {books} books in skills/. They are not listed here, and you do not list or grep them: when one may cover what you were asked, the harness names it under the message, and you read the part of that book the task needs, never the book whole. When no book is named and the task still needs depth, `mote recall <words>` searches memory, books and problems at once.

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
    paths = sorted((HOME / "sessions").glob("*-*.jsonl"))  # a session has a time and a mark; calendar.jsonl is not one
    return paths[-1] if paths else None


def sweep_spill(days=7):
    cutoff = time.time() - days * 86400
    for p in (HOME / "spill").glob("*"):
        if p.stat().st_mtime < cutoff:
            p.unlink(missing_ok=True)
