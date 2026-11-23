"""A scripted stand-in for the Anthropic client: it plays back replies in order and records
every request, so the loop can be tested end to end with no API. Blocks and usage are the
SDK's own types, so `to_dict` behaves exactly as it does on a real reply."""
import copy
import itertools
from types import SimpleNamespace

from anthropic.types.beta import BetaTextBlock, BetaToolUseBlock, BetaUsage

_ids = itertools.count(1)


def text(s):
    return BetaTextBlock(type="text", text=s)


def call(name, args, id=None):
    return BetaToolUseBlock(type="tool_use", id=id or f"toolu_fake{next(_ids)}", name=name, input=args)


def reply(*blocks, stop=None, usage=(10, 5, 0, 0)):
    """One model reply. usage is (input, output, cache read, cache write)."""
    stop = stop or ("tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")
    i, o, r, w = usage
    return SimpleNamespace(content=list(blocks), stop_reason=stop, usage=BetaUsage(
        input_tokens=i, output_tokens=o, cache_read_input_tokens=r, cache_creation_input_tokens=w))


class _Stream:
    def __init__(self, msg):
        self.msg = msg
        self.text_stream = iter([b.text for b in msg.content if b.type == "text"])

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))  # the loop keeps appending to the same list
        if not self.script:
            raise AssertionError(f"the script ran out: request {len(self.requests)} has no reply")
        return _Stream(self.script.pop(0))
