"""mote usage [days]: what the agent used, counted from what every session already leaves on disk. Nothing is
written for this and nothing costs a token: the transcripts and the `.usage` lines beside them are the record.

It answers which parts of mote are worth their lines: how often each tool, each `mote` command in the agent's
shell and each MCP server was used, beside the sessions, turns, model calls and tokens."""
import json
import re
import time
from collections import Counter

from . import home

SHELL = re.compile(r"(?:^|[\s;&|(])mote (\w+)")  # `mote see ...` anywhere in a shell command of the agent


def lines(path):
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        try:
            yield json.loads(line)
        except ValueError:
            continue  # a line cut off by a crash


def usage(days=0):
    since = time.strftime("%Y%m%d", time.localtime(time.time() - days * 86400)) if days else ""
    n, tokens, tools, commands, servers, models = Counter(), Counter(), Counter(), Counter(), Counter(), Counter()
    for path in sorted(home.sessions().glob("*-*.jsonl")):
        if path.name[:8] < since:  # the name of a session starts with its day
            continue
        calls = list(lines(path.with_suffix(".usage")))
        n.update(sessions=1, model_calls=len(calls))
        for call in calls:
            tokens.update({k: v for k, v in call.items() if k != "secs"})
            n["seconds_with_the_model"] += round(call.get("secs", 0))
        for m in lines(path):
            blocks = m.get("content") if isinstance(m.get("content"), list) else []
            models.update([m["model"]] if "system" in m and m.get("model") else [])
            n["turns"] += m.get("role") == "user" and not any(b.get("type") == "tool_result" for b in blocks)
            for b in (b for b in blocks if b.get("type") == "tool_use"):
                args = b.get("input") or {}
                tools[b["name"]] += 1
                commands.update(SHELL.findall(str(args.get("cmd", ""))) if b["name"] == "bash" else [])
                servers.update([args["server"]] if b["name"] == "mcp" and args.get("server") else [])
    return {"days": days or "all", **n, "tokens": dict(tokens), "tools": dict(tools), "commands": dict(commands),
            "servers": dict(servers), "sessions_by_model": dict(models)}


def parts(message, calls):
    """(part, characters) for each block of one message of a transcript. A result is named after the call it answers:
    `result/bash/grep`, `result/bash/mote recall`, `result/read`."""
    blocks = message["content"] if isinstance(message["content"], list) else [{"type": "text", "text": message["content"]}]
    for b in blocks:
        kind = b.get("type")
        if kind == "tool_use":
            cmd = str((b.get("input") or {}).get("cmd", "")).split()
            calls[b.get("id")] = "/".join([b["name"], *([" ".join(cmd[:2 if cmd[0] == "mote" else 1])] if cmd else [])])
        name = {"tool_use": f"call/{calls.get(b.get('id'), '?')}", "tool_result": f"result/{calls.get(b.get('tool_use_id'), '?')}",
                "text": f"{message['role']}/text"}.get(kind, f"{message['role']}/{kind}")
        yield name, len(json.dumps(b))


def profile(sample=20, paths=None):
    """Where the tokens of a request go, from a random sample of sessions: every request sends the prompt, the tools
    and all of the conversation before it again, so a part costs its size times the requests it was in. Replayed from
    the transcripts, so no session is logged for this and none costs more."""
    import random

    from . import tools
    from .agent import shown
    cap = home.config()["output_cap"]  # a result is whole in the file, and it was sent cut
    paths = paths or sorted(home.sessions().glob("*-*.jsonl"))
    sent, once, requests, tokens = Counter(), Counter(), 0, 0
    for path in random.sample(paths, min(sample, len(paths))):
        fixed, live, calls = [("tools", len(json.dumps(tools.SCHEMAS)))], [], {}
        for m in map(lambda m: shown(m, cap, 0), lines(path)):
            if "system" in m:
                for section in re.split(r"\n(?=# )", m["system"]):
                    fixed.append((f"prompt/{section.split(chr(10))[0].lstrip('# ')[:30]}", len(section)))
            elif "compacted" in m:
                live = [[("summary", len(m["compacted"]))]] + (live[-m["keep"]:] if m["keep"] else [])
                once["summary"] += len(m["compacted"])
            elif "role" in m:
                if m["role"] == "assistant":  # one request was made for this answer, with all that is before it
                    requests += 1
                    sent.update(dict_sum(fixed + [p for msg in live for p in msg]))
                live.append(list(parts(m, calls)))
                once.update(dict_sum(live[-1]))
        once.update(dict_sum(fixed))
        tokens += sum(v for call in lines(path.with_suffix(".usage")) for k, v in call.items() if k in ("in", "read", "write"))
    total = sum(sent.values()) or 1
    rows = [f"{len(paths)} sessions, {min(sample, len(paths))} sampled: {requests} requests, {tokens:,} tokens sent, "
            f"{total:,} characters sent ({total / (tokens or 1):.1f} per token)", "",
            f"{'share':>6} {'tokens':>10} {'sent x':>7}  part"]
    for part, n in sent.most_common():
        rows.append(f"{n / total:>6.1%} {round(n / total * tokens):>10,} {n / (once[part] or 1):>7.1f}  "
                    f"{'#' * round(40 * n / total)} {part}")
    return "\n".join(rows)


def dict_sum(pairs):
    out = Counter()
    for k, v in pairs:
        out[k] += v
    return out
