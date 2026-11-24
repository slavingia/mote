"""The loop: one model, one conversation, append-only."""
import json
import os
import sys
from collections import Counter

from . import home, mcp, providers, tools
from .perms import Perms

# $ per million tokens: input, output, cache read. Cache writes cost 1.25x input.
PRICES = {
    "claude-opus-5-5": (4, 20, 0.2),
    "claude-sonnet-5-5": (2, 10, 0.1),
    "claude-fable-5-2": (8, 40, 0.2),
}


def cost(model, u):
    if model not in PRICES:
        return None
    i, o, r = PRICES[model]
    return (u["in"] * i + u["write"] * i * 1.25 + u["read"] * r + u["out"] * o) / 1e6


def fmt(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


class Agent:
    def __init__(self, cfg, resume=None, interactive=True, yolo=False, role="owner", provider=None):
        self.cfg = cfg
        self.provider = provider or providers.get(cfg)  # tests pass a scripted fake
        self.ctx = tools.Ctx(cwd=os.getcwd(), cfg=cfg, perms=Perms(role, interactive, yolo))
        self.total = Counter()
        self.start_cwd = self.ctx.cwd
        self.context = 0  # tokens the model read on the latest request
        if resume:
            # Reuse the stored prompt byte for byte: history is only ever appended to.
            lines = [json.loads(line) for line in resume.read_text().splitlines()]
            self.path, self.system, self.messages = resume, lines[0]["system"], lines[1:]
            if lines[0].get("provider", self.provider.name) != self.provider.name:
                self.messages = providers.portable(self.messages)  # its opaque blocks mean nothing to this one
            if os.path.isdir(lines[0].get("cwd", "")):
                self.ctx.cwd = lines[0]["cwd"]  # the prompt names this folder, so keep working in it
            last = self.messages[-1] if self.messages else {}
            if last.get("role") == "assistant":  # killed between a tool call and its result
                dangling = [b["id"] for b in last["content"] if b.get("type") == "tool_use"]
                if dangling:
                    self._add({"role": "user", "content": [
                        {"type": "tool_result", "tool_use_id": i, "content": "Not run: the session ended first.",
                         "is_error": True} for i in dangling]})
        else:
            self.path = home.new_session_path()
            self.system = home.system_prompt(cfg, self.ctx.cwd, list(mcp.specs()))
            self.messages = []

    def note(self, text):
        print(f"\033[2m{text}\033[0m", file=sys.stderr, flush=True)

    def _started(self, name, args):
        self.calls += 1
        self.note(f"  {tools.summary(name, args)}")

    def _add(self, message):
        self.messages.append(message)
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"system": self.system, "model": self.cfg["model"],
                                             "provider": self.provider.name, "cwd": self.start_cwd}) + "\n")
        with self.path.open("a") as f:
            f.write(json.dumps(message) + "\n")

    def _request(self):
        wrote = []

        def on_text(text):
            print(text, end="", flush=True)
            wrote.append(True)

        reply = self.provider.request(self.system, self.messages, tools.SCHEMAS, self.cfg, on_text)
        if wrote:
            print(flush=True)
        used = reply.usage
        self.total.update(used)
        with self.path.with_suffix(".usage").open("a") as f:  # one line per request, for cost accounting
            f.write(json.dumps(used) + "\n")
        self.context = used["in"] + used["read"] + used["write"]
        return reply

    def turn(self, text, label=None):
        """Run one user message to completion. Returns the usage of this turn."""
        spent = Counter()
        self.calls = 0
        self._add({"role": "user", "content": text})
        try:
            while True:
                reply = self._request()
                spent.update(reply.usage)
                if reply.content:
                    self._add({"role": "assistant", "content": reply.content})
                calls = [b for b in reply.content if b["type"] == "tool_use"]
                if reply.stop == "pause":
                    continue
                if reply.stop == "refusal":
                    self.note("  the model declined this request")
                if reply.stop == "max_tokens":
                    self.note("  reply hit max_tokens")
                if not calls:
                    break
                results = []
                try:
                    if reply.stop != "tool_use":  # cut off mid-call: the input can't be trusted
                        outs = [("Not run: the reply was cut off before this call was complete.", True)] * len(calls)
                    else:
                        outs = tools.batch([(c["name"], c["input"]) for c in calls], self.ctx, self._started)
                    for call, (out, err) in zip(calls, outs):
                        results.append({"type": "tool_result", "tool_use_id": call["id"],
                                        "content": out, "is_error": err})
                finally:  # every call gets an answer, even on Ctrl-C, or the history is invalid
                    for call in calls[len(results):]:
                        results.append({"type": "tool_result", "tool_use_id": call["id"],
                                        "content": "Interrupted by the user.", "is_error": True})
                    self._add({"role": "user", "content": results})
                if reply.stop == "refusal":
                    break
        finally:
            changed = home.commit(label or " ".join(text.split())[:72] or "session")
            if changed:
                more = f" and {len(changed) - 5} more" if len(changed) > 5 else ""
                self.note(f"  committed to {home.HOME}: {', '.join(changed[:5])}{more}")
        return spent

    def report(self, u):
        dollars = cost(self.cfg["model"], u)
        price = f" · ${dollars:.3f}" if dollars is not None else ""
        return (f"in {fmt(u['in'] + u['write'])} · cached {fmt(u['read'])} · out {fmt(u['out'])}"
                f"{price} · context {fmt(self.context)}")
