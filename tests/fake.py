"""A scripted stand-in for a model provider: it plays back plain replies in order and records
every request, so the loop can be tested end to end with no API."""
import copy
import itertools

from mote.providers import Reply

_ids = itertools.count(1)


def text(s):
    return {"type": "text", "text": s}


def call(name, args, id=None):
    return {"type": "tool_use", "id": id or f"toolu_fake{next(_ids)}", "name": name, "input": args}


def reply(*blocks, stop=None, usage=(10, 5, 0, 0), context=None):
    """One model reply. usage is (input, output, cache read, cache write)."""
    stop = stop or ("tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end")
    i, o, r, w = usage
    return Reply(list(blocks), stop, {"in": i, "out": o, "read": r, "write": w})


class FakeProvider:
    name = "fake"

    def __init__(self, script):
        self.script, self.requests = list(script), []

    def request(self, system, messages, tools, cfg, on_text, retry_after_text=False):
        # The loop keeps appending to the same list.
        self.requests.append(copy.deepcopy({"system": system, "messages": messages, "tools": tools}))
        if not self.script:
            raise AssertionError(f"the script ran out: request {len(self.requests)} has no reply")
        r = self.script.pop(0)
        if isinstance(r, Exception):  # what the server answers instead of a reply
            raise r
        for b in r.content:
            if b["type"] == "text":
                on_text(b["text"])
            elif b["type"] == "thinking":
                for word in b["thinking"].split(" "):  # in pieces, as a server sends it
                    on_text(word if word == b["thinking"].split(" ")[0] else " " + word, True)
        return r
