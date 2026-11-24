"""mote serve: the agent behind the API it speaks itself. One process answers
POST /v1/messages (as Claude does) and POST /v1/chat/completions (as OpenAI does): the last user message
is the prompt, and the answer of the turn is the reply. So any client of those APIs can talk to the agent,
and a calendar event can send what it said to this or another mote.

The agent keeps its own history: requests with the same `user` (OpenAI) or `metadata.user_id` (Claude)
are one session, and earlier messages in a request are not read. One request runs at a time and nothing
streams; `mote --json` is the way to follow a turn as it happens. Every request needs the key in MOTE_KEY."""
import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import home


def session(user):
    """The session file of one sender: the same sender continues the same chat."""
    if not user:
        return home.new_session_path()
    mark = hashlib.sha256(str(user).encode()).hexdigest()[:12]
    found = sorted((home.HOME / "sessions").glob(f"*-{mark}.jsonl"))
    return found[-1] if found else home.HOME / "sessions" / f"{time.strftime('%Y%m%d-%H%M%S')}-{mark}.jsonl"


def prompt(body):
    """The text of the last user message of a Claude or an OpenAI request."""
    last = next((m for m in reversed(body.get("messages") or []) if isinstance(m, dict) and m.get("role") == "user"), {})
    content = last.get("content") or ""
    if isinstance(content, list):
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content).strip()


def answer(text, user, role, provider=None):
    """One turn. Returns (ok, the answer or the reason it failed, the agent)."""
    from .agent import Agent
    from .cli import run_turn
    path, notes = session(user), []
    agent = Agent(home.config(), resume=path if path.exists() else None, interactive=False, role=role, provider=provider)
    agent.path = path
    agent.sink = lambda event: notes.append(event["text"]) if event["type"] == "note" else None
    ok = run_turn(agent, text) == 0
    return ok, agent.answer if ok else (notes[-1] if notes else "the turn failed"), agent


def reply(claude, agent, text):
    used, model = agent.total, agent.cfg["model"]
    read = used["in"] + used["read"] + used["write"]
    if claude:
        return {"id": f"msg_{agent.path.stem}", "type": "message", "role": "assistant", "model": model,
                "content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": read, "output_tokens": used["out"]}}
    return {"id": f"chatcmpl-{agent.path.stem}", "object": "chat.completion", "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": read, "completion_tokens": used["out"], "total_tokens": read + used["out"]}}


def handler(key, role, provider=None):
    class Handler(BaseHTTPRequestHandler):
        def send(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def fail(self, status, kind, message):
            self.send(status, {"type": "error", "error": {"type": kind, "message": message}})

        def do_POST(self):
            given = self.headers.get("x-api-key") or self.headers.get("Authorization", "").removeprefix("Bearer ")
            if not hmac.compare_digest(given.encode(), key.encode()):
                return self.fail(401, "authentication_error", "wrong or missing key")
            path = self.path.split("?")[0].rstrip("/")
            claude = path.endswith("/messages")
            if not claude and not path.endswith("/chat/completions"):
                return self.fail(404, "not_found_error", "POST /v1/messages or /v1/chat/completions")
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                text = prompt(body)
            except (ValueError, AttributeError):
                return self.fail(400, "invalid_request_error", "the body is not a JSON object")
            if body.get("stream"):
                return self.fail(400, "invalid_request_error", "mote serve does not stream; send \"stream\": false")
            if not text:
                return self.fail(400, "invalid_request_error", "no user message with text")
            user = body.get("user") or (body.get("metadata") or {}).get("user_id")
            ok, said, agent = answer(text, user, role, provider)
            if not ok:
                return self.fail(502, "api_error", said)
            self.send(200, reply(claude, agent, said))

        def log_message(self, *args):  # no line per request on stderr
            pass

    return Handler


def serve(address="127.0.0.1:8642", role="owner"):
    key = os.environ.get("MOTE_KEY", "")
    if len(key) < 16:  # without a key, any page in a browser on this machine could give the agent a prompt
        raise SystemExit("mote serve: set MOTE_KEY to a secret of 16 or more characters; clients send it as the API key")
    host, _, port = address.rpartition(":")
    server = HTTPServer((host or "127.0.0.1", int(port)), handler(key, role))
    print(f"mote serve: http://{server.server_address[0]}:{server.server_address[1]}/v1 · role {role}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
