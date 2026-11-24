"""Run the permission rules over real shell commands, to find the next parsing bug.

    python benchmarks/commands.py ~/.claude/projects ~/.mote/sessions

It reads every .jsonl file under the folders (Claude Code transcripts and mote sessions both hold the
commands an agent really ran), takes each distinct command, and asks the default owner rules about it.
Nothing is run. It prints the count of each verdict, every command that made the checker raise, and the
allowed commands that hold a word from RISKY, which is where a wrong "allow" would be.
"""
import collections
import json
import os
import re
import sys
import tempfile
from pathlib import Path

os.environ["MOTE_HOME"] = tempfile.mkdtemp(prefix="mote-corpus-")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mote import home, perms  # noqa: E402

RISKY = re.compile(r"\b(sudo|rm|mv|cp|dd|chmod|chown|curl|wget|ssh|scp|nc|kill|git (push|reset|checkout|clean|commit)|"
                   r"npm|pip|brew|python3?|node|ruby|perl|sh|bash|zsh|eval|exec|xargs|tee|sed -i)\b|>")
LIMIT = 4000  # chars; longer commands are scripts in a heredoc and tell little about the rules


def commands(folders):
    seen = {}
    for folder in folders:
        for path in Path(folder).expanduser().rglob("*.jsonl"):
            try:
                lines = path.read_text(errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if '"tool_use"' not in line:
                    continue
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                content = (m.get("message") or m).get("content")
                for b in content if isinstance(content, list) else []:
                    args = b.get("input") if isinstance(b, dict) and b.get("type") == "tool_use" else None
                    cmd = args.get("command") or args.get("cmd") if isinstance(args, dict) else None
                    if isinstance(cmd, str) and 0 < len(cmd) <= LIMIT:
                        seen.setdefault(cmd, None)
    return list(seen)


def main():
    home.init()
    perms.init()
    p = perms.Perms("owner", interactive=False)
    counts, raised, risky = collections.Counter(), [], []
    cmds = commands(sys.argv[1:] or ["~/.mote/sessions"])
    for cmd in cmds:
        try:
            ok, why = p.check("bash", {"cmd": cmd}, "/tmp")
        except Exception as e:  # the finding this script exists for
            raised.append((type(e).__name__, cmd))
            counts["raised"] += 1
            continue
        verdict = "allow" if ok else "deny" if "Denied" in why else "too deep" if "too deep" in why else "ask"
        counts[verdict] += 1
        if ok and RISKY.search(re.sub(r"\d*>&\d+|\d*>>?\s*/dev/null|&>\s*/dev/null", "", cmd)):
            risky.append(cmd)
    print(f"{len(cmds)} distinct commands: " + ", ".join(f"{k} {v}" for k, v in counts.most_common()))
    for title, rows in (("RAISED", [f"{name}: {cmd}" for name, cmd in raised]), ("ALLOWED, WITH A RISKY WORD", risky)):
        print(f"\n## {title} ({len(rows)})")
        for row in rows:
            print("  " + row.replace("\n", "\\n")[:300])


if __name__ == "__main__":
    main()
