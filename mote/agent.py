"""The loop: one model, one conversation, append-only."""
import json
import os
import sys
import time
from collections import Counter
from datetime import date

from . import home, mcp, providers, state, tools

# $ per million tokens: input, output, cache read. Cache writes cost 1.25x input.
PRICES = {
    "claude-opus-5-5": (4, 20, 0.2),
    "claude-sonnet-5-5": (2, 10, 0.1),
    "claude-fable-5-2": (8, 40, 0.2),
}


def cost(model, u, prices=None):
    if model not in PRICES and not prices:
        return None
    i, o, r = prices or PRICES[model]
    return (u["in"] * i + u["write"] * i * 1.25 + u["read"] * r + u["out"] * o) / 1e6


def fmt(n):
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


SUMMARISE = ("Do not call any tool now. The conversation above is about to be cut down to a summary and its most "
             "recent part, so write the summary you will continue the work from.{update} Use these headings: "
             "## Goal (the user's requests, word for word where short), ## Constraints, ## Progress (done, in "
             "progress, blocked), ## Key decisions, ## Next steps, ## Critical context (facts, values, names and "
             "answers found so far that later work needs), ## Files (read; changed). Be terse but keep exact "
             "values. Reply with the summary only.")
UPDATE = (" The summary at the start of the conversation covers what came before it: write one new summary that "
          "covers both. Replace it, do not append to it, and keep what still matters from it.")
SHOWN = 2000  # chars of a tool result that a --json client is sent
GROWTH = 1.1  # after a compaction attempt, the next one waits until the context is this much larger
SUMMARY = ("The earlier conversation was compacted. Its full text is in {path}: grep it for a detail the "
           "summary lacks. The summary:\n\n")


def summary_message(text, path):
    return {"role": "user", "content": SUMMARY.format(path=path) + text}


def is_prompt(m):
    """A user message that answers no tool call: history can be cut just before it without splitting a pair."""
    return m["role"] == "user" and not (isinstance(m["content"], list)
                                        and any(b.get("type") == "tool_result" for b in m["content"]))


def tail(messages, budget, start=0):
    """How many of the last messages to keep word for word: within budget tokens (chars/4), from a clean cut."""
    keep, size = 0, 0
    for i in range(len(messages) - 1, start - 1, -1):
        size += len(json.dumps(messages[i]["content"])) // 4
        if size > budget:
            break
        if is_prompt(messages[i]):
            keep = len(messages) - i
    return keep


def view(lines, path):
    """The history the model sees, from a session file's lines: a marker swaps older messages for a summary."""
    messages, summary = [], None
    for line in lines:
        if "compacted" in line:
            summary = line["compacted"]
            messages = [summary_message(summary, path)] + (messages[-line["keep"]:] if line["keep"] else [])
        else:
            messages.append(line)
    return messages, summary


class Agent:
    def __init__(self, cfg, resume=None, provider=None, seed=""):
        self.cfg = cfg
        self.provider = provider or providers.get(cfg)  # tests pass a scripted fake
        self.ctx = tools.Ctx(cwd=os.getcwd(), cfg=cfg)
        self.total = Counter()
        self.sink = None  # --json: a function that takes each event, in place of printing
        self.secs = Counter()  # where the time went since the last report: waiting for the model, running tools
        self.start_cwd = self.ctx.cwd
        self.context = 0  # tokens the model read on the latest request
        self.summary = None  # the latest own compaction's summary
        self.retry_at = 0  # context size below which own compaction is not tried again
        self.answer = ""  # the text of the last reply to a prompt; a reflection does not change it
        self.seed, self.shown, self.ids = seed, {}, iter(())  # a plan to start from; the state as last sent; ids of the calls to come
        if resume:
            # Reuse the stored prompt byte for byte: history is only ever appended to.
            lines = [json.loads(line) for line in resume.read_text().splitlines()]
            self.path, self.system, self.day = resume, lines[0]["system"], lines[0].get("day", date.today().isoformat())
            self.messages, self.summary = view(lines[1:], resume)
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
            self.path, self.day = home.new_session_path(), date.today().isoformat()
            self.system = home.system_prompt(cfg, self.ctx.cwd, list(mcp.specs()))
            self.messages = []

    def note(self, text):
        if self.sink:
            self.sink({"type": "note", "text": text.strip()})
        else:
            print(f"\033[2m{text}\033[0m", file=sys.stderr, flush=True)

    def _state(self, replace=(), **patch):
        """Change the state of the session, and tell a client what changed."""
        new = state.change(self.path, patch, replace)
        changed, self.shown = state.diff(self.shown, new), new
        if self.sink and changed:
            self.sink({"type": "state", "patch": changed})

    def _started(self, name, args):
        self.calls += 1
        title = tools.summary(name, args).split(" ", 1)[-1]
        self._state(tool_calls={next(self.ids, f"call-{self.calls}"): {
            "kind": state.kind(name, args), "title": title, "status": "in_progress", "at": round(time.time(), 2)}})
        if self.sink:
            self.sink({"type": "tool", "name": name, "summary": tools.summary(name, args)})
        else:
            self.note(f"  {tools.summary(name, args)}")

    def _add(self, message):
        self.messages.append(message)
        self._write(message)

    def _write(self, line):
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"system": self.system, "model": self.cfg["model"],
                                             "provider": self.provider.name, "cwd": self.start_cwd,
                                             "day": self.day}) + "\n")
        with self.path.open("a") as f:
            f.write(json.dumps(line) + "\n")

    def _compact(self):
        """Ask for a summary on the cached conversation, then keep it and the recent tail. Returns the usage."""
        ask = SUMMARISE.format(update=UPDATE if self.summary else "")
        reply = self._request(self.messages + [{"role": "user", "content": ask}], quiet=True)
        summary = "\n".join(b["text"] for b in reply.content if b["type"] == "text").strip()
        # A cut-off or refused reply is no summary, and the calls of a summary reply are never run.
        if reply.stop != "end" or not summary or any(b["type"] == "tool_use" for b in reply.content):
            self.note("  compaction skipped: the reply was not a summary")
            return reply.usage
        keep = tail(self.messages, self.cfg["keep_recent"], start=1 if self.summary else 0)
        dropped = len(self.messages) - keep
        self.summary = summary
        if plan := state.read(self.path).get("plan"):  # the plan is not in the conversation: it must outlive the cut
            summary += f"\n\n## Plan (`mote state plan` changes it)\n{plan}"
        self.messages = [summary_message(summary, self.path)] + (self.messages[-keep:] if keep else [])
        self._write({"compacted": summary, "keep": keep})  # append-only: resume replays this marker
        self.note(f"  compacted {dropped} messages at {fmt(self.context)} context; kept {keep}")
        return reply.usage

    def _request(self, messages=None, quiet=False):
        wrote, thought = [], ["", "", 0]  # the thought so far, what the state has of it, and when it may be written next

        def think(now=False):  # a server that sends a thought word by word must not write the state for each word
            if thought[0] != thought[1] and (now or time.monotonic() >= thought[2]):
                thought[1:] = thought[0], time.monotonic() + 0.25
                self._state(thought={"text": thought[0], "at": round(time.time(), 2)})

        def on_text(text, thinking=False):
            if quiet:
                return
            if thinking:  # the newest thought only, and whole each time: a client shows it and forgets it
                thought[0] += text
                think()
            elif self.sink:
                self.sink({"type": "text", "text": text})
            else:
                print(text, end="", flush=True)
                wrote.append(True)

        started = time.monotonic()
        reply = self.provider.request(self.system, messages or self.messages, tools.SCHEMAS, self.cfg, on_text)
        think(now=True)
        took = time.monotonic() - started
        self.secs["model"] += took
        if wrote:
            print(flush=True)
        used = reply.usage
        self.total.update(used)
        with self.path.with_suffix(".usage").open("a") as f:  # one line per request, for cost accounting
            f.write(json.dumps({**used, "secs": round(took, 1)}) + "\n")
        self.context = used["in"] + used["read"] + used["write"] if reply.context is None else reply.context
        return reply

    def turn(self, text, label=None, images=()):
        """Run one user message, with its pictures (image blocks), to completion. Returns the usage of this turn."""
        spent = Counter()
        self.calls = 0
        if not label:
            self.answer = ""
        mine, label = not label, label or " ".join(text.split())[:72] or "session"
        if (today := date.today().isoformat()) != self.day:  # the prompt is frozen, with the date of the first day
            self.day, text = today, f"(The date is now {today}.)\n\n{text}"
        if self.seed:  # a session that starts from the plan of another
            self._state(plan=self.seed)
            text, self.seed = f"(This session goes on from another one. Its plan:\n{self.seed})\n\n{text}", ""
        self.ctx.session, stop, was = str(self.path), "error", state.read(self.path)
        client = was.get("client") if mine else was.get("seen")
        if client != was.get("seen"):  # the state is not in the conversation, so what the client set is said once, here
            text = f"(The client app, not the user, set `client` in the state: {json.dumps(client)[:2000]})\n\n{text}"
        self._state(("seen",), state="running", since=round(time.time(), 2), stop=None, session=self.path.stem, seen=client,
                    model=self.cfg["model"], tool_calls=None, thought=None, **({"messages": None} if mine else {}))
        self._add({"role": "user", "content": [*images, *([{"type": "text", "text": text}] if text else [])] if images else text})
        try:
            while True:
                compact = self.cfg["compaction"] == "own" and self.context >= max(self.cfg["compact_at"], self.retry_at)
                if compact:
                    spent.update(self._compact())
                reply = self._request()
                if compact:  # a skipped summary, or a tail that is still over the threshold, is not paid for on every step
                    self.retry_at = int(self.context * GROWTH)
                spent.update(reply.usage)
                if reply.content:
                    self._add({"role": "assistant", "content": reply.content})
                calls = [b for b in reply.content if b["type"] == "tool_use"]
                said = "\n".join(b["text"] for b in reply.content if b["type"] == "text").strip()
                if said and mine:
                    self._state(messages={f"msg-{len(self.messages)}": {"text": said, "at": round(time.time(), 2)}})
                if reply.stop == "pause":
                    continue
                if reply.stop == "refusal":
                    self.note("  the model declined this request")
                if reply.stop == "max_tokens":
                    self.note("  reply hit max_tokens")
                if not calls:
                    stop = {"end": "end_turn"}.get(reply.stop, reply.stop)
                    if mine:
                        self.answer = said
                    break
                self.ids = iter([c["id"] for c in calls])
                results, started = [], time.monotonic()
                try:
                    if reply.stop != "tool_use":  # cut off mid-call: the input can't be trusted
                        outs = [("Not run: the reply was cut off before this call was complete.", True)] * len(calls)
                    else:
                        outs = tools.batch([(c["name"], c["input"]) for c in calls], self.ctx, self._started)
                    for call, (out, err) in zip(calls, outs):
                        if self.sink:
                            self.sink({"type": "tool_result", "name": call["name"], "error": err, "output": str(out)[:SHOWN]})
                        results.append({"type": "tool_result", "tool_use_id": call["id"],
                                        "content": out, "is_error": err})
                        self._state(tool_calls={call["id"]: {"status": "failed" if err else "completed",
                                                             "ended": round(time.time(), 2)}})
                finally:  # every call gets an answer, even on Ctrl-C, or the history is invalid
                    self.secs["tools"] += time.monotonic() - started  # batch() hands the results out as they are read
                    for call in calls[len(results):]:
                        results.append({"type": "tool_result", "tool_use_id": call["id"],
                                        "content": "Interrupted by the user.", "is_error": True})
                        self._state(tool_calls={call["id"]: {"status": "cancelled", "ended": round(time.time(), 2)}})
                    self._add({"role": "user", "content": results})
                if reply.stop == "refusal":
                    stop = "refusal"
                    break
        except KeyboardInterrupt:
            stop = "cancelled"
            raise
        finally:
            self._state(state="idle", since=round(time.time(), 2), stop=stop, usage=dict(self.total), context=self.context,
                        problems=sorted(p.name for p in (home.HOME / "problems").glob("*.md")))
            changed = home.commit(label)
            if changed:
                more = f" and {len(changed) - 5} more" if len(changed) > 5 else ""
                self.note(f"  committed to {home.HOME}: {', '.join(changed[:5])}{more}")
        return spent

    def timing(self):
        """Seconds since the last call of this, split by who the harness waited for."""
        model, used = self.secs["model"], self.secs["tools"]
        self.secs.clear()
        return f"model {model:.0f}s · tools {used:.0f}s"

    def report(self, u):
        dollars = cost(self.cfg["model"], u, self.cfg.get("prices"))
        price = f" · ${dollars:.3f}" if dollars is not None else ""
        return (f"in {fmt(u['in'] + u['write'])} · cached {fmt(u['read'])} · out {fmt(u['out'])}"
                f"{price} · context {fmt(self.context)}")
