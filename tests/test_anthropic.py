"""The Anthropic provider's translation, against a stub client that returns the SDK's own types. No network."""
import copy
import unittest
from types import SimpleNamespace

import anthropic
import httpx2 as httpx  # the HTTP library this SDK version ships with
from anthropic.types.beta import BetaMessage

from mote import providers
from mote.providers.anthropic import Provider

CFG = {"provider": "anthropic", "model": "claude-opus-5-5", "max_tokens": 32000, "effort": "medium",
       "compact_at": 100000, "fallback_model": "", "compaction": "api"}


class _Stream:
    def __init__(self, msg, error):
        self.msg, self.error = msg, error
        self.text_stream = iter([b.text for b in msg.content if b.type == "text"])

    def __enter__(self):
        if self.error:
            raise self.error
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.msg


class StubClient:
    def __init__(self, msg, error=None):
        self.msg, self.error, self.requests = msg, error, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        return _Stream(self.msg, self.error)


# A real usage object of a request in which the API compacted: the top level counts the final pass only.
COMPACTED = {"input_tokens": 2, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 57496, "output_tokens": 190,
             "iterations": [
                 {"type": "compaction", "input_tokens": 46, "cache_creation_input_tokens": 11546,
                  "cache_read_input_tokens": 45950, "output_tokens": 928},
                 {"type": "message", "input_tokens": 2, "cache_creation_input_tokens": 0,
                  "cache_read_input_tokens": 57496, "output_tokens": 190}]}


def message(stop="tool_use", usage=None):
    return BetaMessage.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "stop_reason": stop, "stop_sequence": None,
        "content": [
            {"type": "thinking", "thinking": "look first", "signature": "c2ln"},
            {"type": "text", "text": "Reading it."},
            {"type": "tool_use", "id": "toolu_1", "name": "read", "input": {"path": "pyproject.toml"}},
        ],
        "usage": usage or {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 30,
                           "cache_creation_input_tokens": None},
    })


def response(status):
    return httpx.Response(status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


class AnthropicProvider(unittest.TestCase):
    def request(self, msg=None, error=None, cfg=CFG):
        self.client = StubClient(msg or message(), error)
        streamed = []
        r = Provider(cfg, client=self.client).request(
            "the prompt", [{"role": "user", "content": "hi"}], [{"name": "read"}], cfg, streamed.append)
        return r, streamed

    def test_request_arguments_are_unchanged(self):
        self.request()
        self.assertEqual(self.client.requests, [{
            "model": "claude-opus-5-5",
            "max_tokens": 32000,
            "system": [{"type": "text", "text": "the prompt", "cache_control": {"type": "ephemeral"}}],
            "tools": [{"name": "read"}],
            "messages": [{"role": "user", "content": "hi"}],
            "cache_control": {"type": "ephemeral"},
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "medium"},
            "betas": ["compact-2026-01-12"],
            "context_management": {"edits": [{"type": "compact_20260112",
                                               "trigger": {"type": "input_tokens", "value": 100000}}]},
        }])

    def test_own_compaction_sends_no_compaction_beta(self):
        self.request(cfg={**CFG, "compaction": "own"})
        self.assertNotIn("betas", self.client.requests[0])
        self.assertNotIn("context_management", self.client.requests[0])

    def test_reply_becomes_plain_blocks(self):
        msg = message()
        r, streamed = self.request(msg)
        expected = [{"type": "thinking", "thinking": "look first", "signature": "c2ln"},
                    {"type": "text", "text": "Reading it."},
                    {"type": "tool_use", "id": "toolu_1", "name": "read", "input": {"path": "pyproject.toml"}}]
        self.assertEqual(r.content, expected)
        self.assertEqual(r.content, [b.to_dict(mode="json", exclude_none=True) for b in msg.content])
        self.assertEqual((r.stop, r.usage), ("tool_use", {"in": 100, "out": 20, "read": 30, "write": 0}))
        self.assertEqual(r.context, 130)
        self.assertEqual(streamed, ["Reading it."])

    def test_usage_counts_the_compaction_pass(self):
        msg = message(usage=COMPACTED)
        self.assertEqual([i.type for i in msg.usage.iterations], ["compaction", "message"])  # the SDK keeps them
        r = self.request(msg)[0]
        self.assertEqual(r.usage, {"in": 48, "write": 11546, "read": 103446, "out": 1118})
        self.assertEqual(r.context, 57498)  # the final pass, not the billed sum

    def test_usage_with_one_message_iteration_is_the_top_level(self):
        msg = message(usage={**COMPACTED, "iterations": COMPACTED["iterations"][1:]})
        r = self.request(msg)[0]
        self.assertEqual((r.usage, r.context), ({"in": 2, "write": 0, "read": 57496, "out": 190}, 57498))

    def test_stop_reasons(self):
        for sdk, plain in (("end_turn", "end"), ("stop_sequence", "end"), ("tool_use", "tool_use"),
                           ("max_tokens", "max_tokens"), ("refusal", "refusal"), ("pause_turn", "pause"),
                           ("model_context_window_exceeded", "end")):
            self.assertEqual(self.request(message(sdk))[0].stop, plain, sdk)

    def test_errors_become_mote_errors(self):
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        for error, kind in ((anthropic.AuthenticationError("bad key", response=response(401), body=None), providers.AuthError),
                            (anthropic.RateLimitError("slow down", response=response(429), body=None), providers.RateLimited),
                            (anthropic.InternalServerError("boom", response=response(500), body=None), providers.StatusError),
                            (anthropic.APIConnectionError(request=req), providers.Unreachable)):
            with self.assertRaises(kind) as e:
                self.request(error=error)
            self.assertEqual(e.exception.message, error.message)
            if kind is providers.StatusError:
                self.assertEqual(e.exception.status, 500)

    def test_fallback_state_wraps_requests_when_configured(self):
        cfg = {**CFG, "fallback_model": "claude-sonnet-5-5"}
        self.assertIsInstance(Provider(cfg, client=StubClient(message())).fallback, anthropic.BetaFallbackState)
        self.assertEqual(self.request(cfg=cfg)[0].stop, "tool_use")


if __name__ == "__main__":
    unittest.main()
