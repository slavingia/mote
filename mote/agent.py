"""The loop: one model, one conversation, append-only."""
import contextlib
import json
import os
import sys
from collections import Counter

import anthropic

from . import home, mcp, tools
from .perms import Perms

# $ per million tokens: input, output, cache read. Cache writes cost 1.25x input.
PRICES = {
    "claude-opus-5-5": (4, 20, 0.2),
    "claude-sonnet-5-5": (2, 10, 0.1),
    "claude-fable-5-2": (8, 40, 0.2),
}


def make_client(cfg):
    kw = {}
    if cfg["fallback_model"]:
        kw["middleware"] = [anthropic.BetaRefusalFallbackMiddleware([{"model": cfg["fallback_model"]}])]
    if cfg["provider"] == "vertex":
        return anthropic.AnthropicVertex(project_id=cfg["vertex_project"], region=cfg["vertex_region"], **kw)
    return anthropic.Anthropic(**kw)


def cost(model, u):
    if model not in PRICES:
        return None
    i, o, r = PRICES[model]
    return (u["in"] * i + u["write"] * i * 1.25 + u["read"] * r + u["out"] * o) / 1e6


def fmt(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


class Agent:
    def __init__(self, cfg, resume=None, interactive=True, yolo=False, role="owner", client=None):
        self.cfg = cfg
        self.client = client or make_client(cfg)  # tests pass a scripted fake
        self.fallback = anthropic.BetaFallbackState() if cfg["fallback_model"] else contextlib.nullcontext()
        self.ctx = tools.Ctx(cwd=os.getcwd(), cfg=cfg, perms=Perms(role, interactive, yolo))
        self.total = Counter()
        self.start_cwd = self.ctx.cwd
        self.context = 0  # tokens the model read on the latest request
        if resume:
            # Reuse the stored prompt byte for byte: history is only ever appended to.
            lines = [json.loads(line) for line in resume.read_text().splitlines()]
            self.path, self.system, self.messages = resume, lines[0]["system"], lines[1:]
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
            self.path.write_text(json.dumps({"system": self.system, "model": self.cfg["model"], "cwd": self.start_cwd}) + "\n")
        with self.path.open("a") as f:
            f.write(json.dumps(message) + "\n")

    def _request(self):
        cfg = self.cfg
        with self.fallback, self.client.beta.messages.stream(
            model=cfg["model"],
            max_tokens=cfg["max_tokens"],
            system=[{"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}],
            tools=tools.SCHEMAS,
            messages=self.messages,
            cache_control={"type": "ephemeral"},  # moves the cache point to the end of the conversation
            thinking={"type": "adaptive"},
            output_config={"effort": cfg["effort"]},
            betas=["compact-2026-01-12"],
            context_management={"edits": [{
                "type": "compact_20260112",
                "trigger": {"type": "input_tokens", "value": cfg["compact_at"]},
            }]},
        ) as stream:
            wrote = False
            for text in stream.text_stream:
                print(text, end="", flush=True)
                wrote = True
            if wrote:
                print(flush=True)
            msg = stream.get_final_message()
        u = msg.usage
        used = {"in": u.input_tokens, "out": u.output_tokens,
                "read": u.cache_read_input_tokens or 0, "write": u.cache_creation_input_tokens or 0}
        self.total.update(used)
        with self.path.with_suffix(".usage").open("a") as f:  # one line per request, for cost accounting
            f.write(json.dumps(used) + "\n")
        self.context = used["in"] + used["read"] + used["write"]
        return msg, used

    def turn(self, text, label=None):
        """Run one user message to completion. Returns the usage of this turn."""
        spent = Counter()
        self.calls = 0
        self._add({"role": "user", "content": text})
        try:
            while True:
                msg, used = self._request()
                spent.update(used)
                content = [b.to_dict(mode="json", exclude_none=True) for b in msg.content]
                if content:
                    self._add({"role": "assistant", "content": content})
                calls = [b for b in msg.content if b.type == "tool_use"]
                if msg.stop_reason == "pause_turn":
                    continue
                if msg.stop_reason == "refusal":
                    self.note("  the model declined this request")
                if msg.stop_reason == "max_tokens":
                    self.note("  reply hit max_tokens")
                if not calls:
                    break
                results = []
                try:
                    if msg.stop_reason != "tool_use":  # cut off mid-call: the input can't be trusted
                        outs = [("Not run: the reply was cut off before this call was complete.", True)] * len(calls)
                    else:
                        outs = tools.batch([(c.name, c.input) for c in calls], self.ctx, self._started)
                    for call, (out, err) in zip(calls, outs):
                        results.append({"type": "tool_result", "tool_use_id": call.id,
                                        "content": out, "is_error": err})
                finally:  # every call gets an answer, even on Ctrl-C, or the history is invalid
                    for call in calls[len(results):]:
                        results.append({"type": "tool_result", "tool_use_id": call.id,
                                        "content": "Interrupted by the user.", "is_error": True})
                    self._add({"role": "user", "content": results})
                if msg.stop_reason == "refusal":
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
