"""mote acp: the agent for a client of the Agent Client Protocol (https://agentclientprotocol.com), version 1.

JSON-RPC 2.0 on stdin and stdout, one message on each line. A session is a mote session, and its id is the name of
its file, so session/load continues a session of `mote --json` too. A turn sends its text, its thought and its tool
calls as session/update, and session/cancel stops it as Ctrl-C does. mote asks for no permission and uses no tool of
the client: every command runs here. ACP has no field for the tokens of a turn, so they are in the `_meta` of the
answer to session/prompt. The MCP servers that a client names join those of mcp.json for the rest of the process.
One turn runs at a time, also across sessions."""
import json
import os
import queue
import signal
import sys
import threading

from . import mcp, providers, state, tools
from .agent import Agent
from .home import HOME

CAPABILITIES = {"loadSession": True, "promptCapabilities": {"image": True, "embeddedContext": True},
                "mcpCapabilities": {"http": True}}


def servers(given):
    """The MCP servers of session/new or session/load, as entries of mcp.json."""
    pairs = lambda items: {item["name"]: item["value"] for item in items or []}
    return {s["name"]: {"url": s["url"], "headers": pairs(s.get("headers"))} if "url" in s else
            {"command": s["command"], "args": s.get("args", []), "env": pairs(s.get("env"))} for s in given or []}


def content(blocks):
    """The text and the pictures of a prompt. A resource the client attached is text in the prompt."""
    texts, images = [], []
    for b in blocks:
        if b.get("type") == "text":
            texts.append(b["text"])
        elif b.get("type") == "image":
            images.append(providers.image(f"data:{b['mimeType']};base64,{b['data']}" if b.get("data") else b["uri"]))
        elif b.get("type") == "resource_link":
            texts.append(f"[{b.get('name') or b['uri']}]({b['uri']})")
        elif b.get("type") == "resource" and "text" in b.get("resource", {}):
            texts.append(f"{b['resource']['uri']}:\n{b['resource']['text']}")
    return "\n\n".join(texts), images


def serve(cfg, lines=None, out=None):
    out = out or (lambda message: print(json.dumps(message), flush=True))
    writing, sessions, thoughts, jobs, busy, running = threading.Lock(), {}, {}, queue.Queue(), threading.Event(), [None]

    def send(**message):
        with writing:  # a turn and the reader both write
            out({"jsonrpc": "2.0", **message})

    def update(sid, **change):
        send(method="session/update", params={"sessionId": sid, "update": change})

    def call(sid, cid, name, args, status):
        title = tools.summary(name, args).split(" ", 1)[-1]
        update(sid, sessionUpdate="tool_call", toolCallId=cid, title=title, kind=state.kind(name, args), status=status)

    def event(sid, e):
        """One event of the loop (agent.sink), as session/update. A note is for a person at a terminal: it goes nowhere."""
        if e["type"] == "text":
            update(sid, sessionUpdate="agent_message_chunk", content={"type": "text", "text": e["text"]})
        if e["type"] != "state":
            return
        for cid, c in (e["patch"].get("tool_calls") or {}).items():
            status = {"cancelled": "failed"}.get(c.get("status"), c.get("status")) if isinstance(c, dict) else None
            if status and "kind" in c:
                update(sid, sessionUpdate="tool_call", toolCallId=cid, title=c["title"], kind=c["kind"], status=status)
            elif status:
                update(sid, sessionUpdate="tool_call_update", toolCallId=cid, status=status)
        if "thought" in e["patch"]:  # the state has the whole thought each time; ACP wants the new part
            was, new = thoughts.get(sid, ""), e["patch"]["thought"]
            thoughts[sid] = now = new.get("text", was) if new else ""
            if now and now != was:
                update(sid, sessionUpdate="agent_thought_chunk", content={"type": "text", "text": now[len(was):] if now.startswith(was) else now})

    def open_session(p, resume=None):
        mcp.session.update(servers(p.get("mcpServers")))
        agent = Agent(cfg, resume=resume, cwd=p.get("cwd"))
        sid = agent.path.stem
        agent.sink, sessions[sid] = (lambda e: event(sid, e)), agent
        return sid, agent

    def replay(sid, agent):
        failed = {b["tool_use_id"] for m in agent.messages if isinstance(m["content"], list)
                  for b in m["content"] if b.get("type") == "tool_result" and b.get("is_error")}
        for m in agent.messages:
            for b in m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]:
                if b.get("type") == "text":
                    kind = "user_message_chunk" if m["role"] == "user" else "agent_message_chunk"
                    update(sid, sessionUpdate=kind, content={"type": "text", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    call(sid, b["id"], b["name"], b["input"], "failed" if b["id"] in failed else "completed")

    def handle(m):
        method, p, rid = m.get("method"), m.get("params") or {}, m.get("id")
        if method == "initialize":
            return {"protocolVersion": 1, "agentCapabilities": CAPABILITIES, "authMethods": [],
                    "agentInfo": {"name": "mote", "version": "0.1.0"}}
        if method == "authenticate":
            return {}
        if method == "session/new":
            return {"sessionId": open_session(p)[0]}
        if method == "session/load":
            path = HOME / "sessions" / f"{p.get('sessionId')}.jsonl"
            if "/" in str(p.get("sessionId")) or not path.is_file():
                raise LookupError(f"no session {p.get('sessionId')}")
            replay(*open_session(p, resume=path))
            return {}
        if method == "session/prompt":
            if p.get("sessionId") not in sessions:
                raise LookupError(f"no session {p.get('sessionId')}")
            jobs.put((rid, sessions[p["sessionId"]], *content(p.get("prompt") or [])))
            return None  # the answer comes at the end of the turn
        if method == "session/cancel":
            if busy.is_set() and running[0] is sessions.get(p.get("sessionId")):
                os.kill(os.getpid(), signal.SIGINT)  # a real Ctrl-C: it also wakes a wait on a shell command
            return None
        raise NotImplementedError(method)

    def read():
        for line in lines or sys.stdin:
            m = None
            try:
                m = json.loads(line)
                if not isinstance(m, dict) or "method" not in m:
                    continue  # an answer to a request mote never makes
                result = handle(m)
                if "id" in m and result is not None:
                    send(id=m["id"], result=result)
            except NotImplementedError as e:
                if "id" in m:
                    send(id=m["id"], error={"code": -32601, "message": f"method not found: {e}"})
            except (LookupError, ValueError, TypeError, AttributeError) as e:
                send(id=m.get("id") if isinstance(m, dict) else None, error={"code": -32602, "message": str(e)})
        jobs.put(None)

    def prompt(rid, agent, text, images):
        result, error = {"stopReason": "cancelled"}, None
        try:
            busy.set()
            running[0] = agent
            spent = agent.turn(text, images=images)
            result = {"stopReason": state.read(agent.path).get("stop"),
                      "_meta": {"mote": {"model": agent.cfg["model"], "usage": dict(spent), "context": agent.context}}}
        except KeyboardInterrupt:
            pass
        except Exception as e:  # no key, no network, a provider's error: the turn failed, and the next one can run
            error = {"code": -32603, "message": f"{type(e).__name__}: {e}"}
        finally:
            busy.clear()
            send(id=rid, **({"error": error} if error else {"result": result}))

    threading.Thread(target=read, daemon=True).start()
    while True:
        try:
            job = jobs.get()
            if job is None:
                break
            prompt(*job)
        except KeyboardInterrupt:  # a cancel that came just as the turn ended
            pass
