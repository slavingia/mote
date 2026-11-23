"""Claude through the Anthropic API or Vertex. The only file that knows the SDK."""
import contextlib

import anthropic

from . import AuthError, RateLimited, Reply, StatusError, Unreachable

# Anything else (end_turn, stop_sequence, ...) ends the turn.
STOP = {"tool_use": "tool_use", "max_tokens": "max_tokens", "refusal": "refusal", "pause_turn": "pause"}


def make_client(cfg):
    kw = {}
    if cfg["fallback_model"]:
        kw["middleware"] = [anthropic.BetaRefusalFallbackMiddleware([{"model": cfg["fallback_model"]}])]
    if cfg["provider"] == "vertex":
        return anthropic.AnthropicVertex(project_id=cfg["vertex_project"], region=cfg["vertex_region"], **kw)
    return anthropic.Anthropic(**kw)


class Provider:
    name = "anthropic"  # Vertex too: same blocks, same signatures

    def __init__(self, cfg, client=None):
        self.client = client or make_client(cfg)  # tests pass a stub
        self.fallback = anthropic.BetaFallbackState() if cfg["fallback_model"] else contextlib.nullcontext()

    def request(self, system, messages, tools, cfg, on_text):
        compact = {} if cfg["compaction"] == "own" else {  # "own": the loop compacts, the API must not
            "betas": ["compact-2026-01-12"],
            "context_management": {"edits": [{
                "type": "compact_20260112",
                "trigger": {"type": "input_tokens", "value": cfg["compact_at"]},
            }]},
        }
        try:
            with self.fallback, self.client.beta.messages.stream(
                model=cfg["model"],
                max_tokens=cfg["max_tokens"],
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                tools=tools,
                messages=messages,
                cache_control={"type": "ephemeral"},  # moves the cache point to the end of the conversation
                thinking={"type": "adaptive"},
                output_config={"effort": cfg["effort"]},
                **compact,
            ) as stream:
                for text in stream.text_stream:
                    on_text(text)
                msg = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise AuthError(e.message) from e
        except anthropic.RateLimitError as e:
            raise RateLimited(e.message) from e
        except anthropic.APIStatusError as e:
            raise StatusError(e.status_code, e.message) from e
        except anthropic.APIConnectionError as e:
            raise Unreachable(e.message) from e
        u = msg.usage
        return Reply([b.to_dict(mode="json", exclude_none=True) for b in msg.content], STOP.get(msg.stop_reason, "end"),
                     {"in": u.input_tokens, "out": u.output_tokens,
                      "read": u.cache_read_input_tokens or 0, "write": u.cache_creation_input_tokens or 0})
