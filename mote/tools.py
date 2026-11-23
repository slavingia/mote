"""The whole tool surface: bash, read, edit, mcp. Descriptions are short on purpose;
every word here is paid for on every request."""
import base64
import os
import shlex
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import mcp, secrets
from .home import HOME
from . import perms
from .perms import Perms


def _schema(name, description, required, **props):
    return {"name": name, "description": description,
            "input_schema": {"type": "object", "properties": props, "required": required}}


S, I, O = {"type": "string"}, {"type": "integer"}, {"type": "object"}

SCHEMAS = [
    _schema("bash", "Run a shell command. The working directory persists between calls. "
            "Long output is cut in the middle and saved in full to a file. "
            "Start long-running processes with nohup and a log file.",
            ["cmd"], cmd=S, timeout={**I, "description": "seconds, default 120"}),
    _schema("read", "Read a text file (300 lines from `offset` unless `limit` is given) or view an image.",
            ["path"], path=S, offset={**I, "description": "first line, 1-based"}, limit=I),
    _schema("edit", "Replace `old`, which must occur exactly once, with `new`. "
            "Without `old`, write `new` as the whole file.",
            ["path", "new"], path=S, old=S, new=S),
    _schema("mcp", "Use a connector. With only `server`, list its tools. "
            "With `tool` and `args`, call one.",
            [], server=S, tool=S, args=O),
]

IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
          ".gif": "image/gif", ".webp": "image/webp"}


MAGIC = {"image/png": b"\x89PNG", "image/jpeg": b"\xff\xd8", "image/gif": b"GIF8", "image/webp": b"RIFF"}


@dataclass
class Ctx:
    cwd: str
    cfg: dict
    perms: Perms = field(default_factory=Perms)
    vault: object = None
    spills: int = 0

    def __post_init__(self):
        self.vault = self.vault or secrets.Secrets(self.perms)


def clip(text, ctx):
    """Mask secrets, then keep the head and tail of long output and park the rest on disk."""
    text = ctx.vault.scrub(text)
    cap = ctx.cfg["output_cap"]
    if len(text) <= cap:
        return text
    ctx.spills += 1
    path = HOME / "spill" / f"{os.getpid()}-{ctx.spills}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o600)
    head, tail = cap * 2 // 5, cap * 3 // 5
    return f"{text[:head]}\n[... {len(text) - cap} chars cut. Full output: {path} ...]\n{text[-tail:]}"


def _path(p, ctx):
    return (Path(ctx.cwd) / Path(p).expanduser()).resolve()


def bash(ctx, cmd, timeout=120):
    moved = ""
    while not os.path.isdir(ctx.cwd):  # the folder we were in was deleted
        ctx.cwd, moved = os.path.dirname(ctx.cwd), "\n[the working directory no longer exists; now in its parent]"
    marker = HOME / "spill" / f"cwd-{os.getpid()}"
    marker.parent.mkdir(parents=True, exist_ok=True)
    rules_before, may_change_rules = perms.snapshot(), ctx.perms.rules_edit_approved
    # The command travels in a variable and is eval'd, so nothing in it (an unclosed heredoc, say)
    # can swallow the lines that record where the shell ended up.
    runner = f'__c=$MOTE_CMD; unset MOTE_CMD; eval "$__c"\n__s=$?; pwd -P > {shlex.quote(str(marker))} 2>/dev/null; exit $__s'
    proc = subprocess.Popen(["/bin/bash", "-c", runner], cwd=ctx.cwd, stdin=subprocess.DEVNULL,
                            env={**ctx.vault.env(cmd), "MOTE_CMD": cmd},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", start_new_session=True)
    note = ""
    try:
        out, _ = proc.communicate(timeout=timeout)
        if proc.returncode:
            note = f"\n[exit {proc.returncode}]"
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as e:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        if isinstance(e, KeyboardInterrupt):
            raise
        note = f"\n[timed out after {timeout}s]"
    finally:
        # Whatever the command text looked like, the rules only change with the user's say-so.
        if not may_change_rules and perms.snapshot() != rules_before:
            perms.restore(rules_before)
            moved += "\n[the permission rules were changed by this command and have been put back]"
    if marker.exists():
        ctx.cwd = marker.read_text().strip() or ctx.cwd
    return clip(out.rstrip() + note + moved, ctx) or "(no output)", bool(note)


def read(ctx, path, offset=1, limit=300):
    p = _path(path, ctx)
    if p.name.endswith(".env") and HOME in p.parents:
        return secrets.masked(p), False
    kind = IMAGES.get(p.suffix.lower())
    if kind:
        data = p.read_bytes()
        if len(data) > 4_500_000:
            return "Image is over 4.5 MB. Shrink it first (sips -Z 1600 on macOS).", True
        if not data.startswith(MAGIC[kind]):
            return f"{p.name} is not a valid {kind.split('/')[1]} file.", True
        return [{"type": "image", "source": {"type": "base64", "media_type": kind,
                                             "data": base64.b64encode(data).decode()}}], False
    lines = ctx.vault.scrub(p.read_text(errors="replace")).splitlines()
    start = max(offset, 1) - 1
    if lines and start >= len(lines):
        return f"offset {offset} is past the end; the file has {len(lines)} lines.", True
    chunk, size = [], 0
    for line in lines[start:start + limit]:  # stop at the size budget on a line boundary, so paging loses nothing
        if chunk and size + len(line) + 1 > ctx.cfg["output_cap"]:
            break
        chunk.append(line)
        size += len(line) + 1
    text = "\n".join(chunk)
    if len(chunk) < len(lines):
        text += f"\n[lines {start + 1}-{start + len(chunk)} of {len(lines)}]"
    return clip(text, ctx) or "(empty file)", False


def edit(ctx, path, new, old=None):
    p = _path(path, ctx)
    if old:
        text = p.read_text()
        count = text.count(old)
        if count != 1:
            return f"`old` occurs {count} times in {p.name}; it must occur exactly once.", True
        new = text.replace(old, new)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(new)
    if p.name.endswith(".env"):
        p.chmod(0o600)
    return "ok", False


def run(name, args, ctx):
    """Execute one tool call. Returns (content, is_error); never raises on bad input."""
    out, err = _run(name, args, ctx)
    return ctx.vault.scrub(out), err


def _run(name, args, ctx):
    try:
        if name not in ("bash", "read", "edit", "mcp") or not isinstance(args, dict):
            return f"Unknown tool or malformed call: {name}.", True
        ok, why = ctx.perms.check(name, args, ctx.cwd)
        if not ok:
            return why, True
        if name == "bash":
            return bash(ctx, str(args["cmd"]), int(args.get("timeout") or 120))
        if name == "read":
            return read(ctx, str(args["path"]), int(args.get("offset") or 1), int(args.get("limit") or 300))
        if name == "edit":
            old = args.get("old")
            return edit(ctx, str(args["path"]), str(args["new"]), None if old is None else str(old))
        server, tool, call_args = args.get("server"), args.get("tool"), args.get("args")
        if not all(isinstance(v, (str, type(None))) for v in (server, tool)) or not isinstance(call_args, (dict, type(None))):
            return "`server` and `tool` are strings and `args` is an object.", True
        text, err = mcp.use(server, tool, call_args)
        return clip(text, ctx), err
    except KeyError as e:
        return f"Missing argument {e}.", True
    except Exception as e:  # a bad call is the model's problem to fix, never a crash
        return f"{type(e).__name__}: {e}", True


def summary(name, args):
    """One line shown to the user for a tool call."""
    if name == "mcp":
        text = " ".join(str(args.get(k)) for k in ("server", "tool") if args.get(k))
    else:
        text = str(args.get("cmd") or args.get("path") or "")
    text = " ".join(text.split())
    return f"{name} {text[:110]}{'…' if len(text) > 110 else ''}"
