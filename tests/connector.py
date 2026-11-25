"""A small MCP server for the tests of the MCP client: a few lines make a server.

    from connector import tool, run

    @tool
    def add(a: int, b: int = 0) -> int:
        "Add two numbers."
        return a + b

    run()

Type hints become the input schema, the docstring becomes the description, and
parameters without a default are required. Speaks MCP over stdio, so any MCP
client can use the result, not only mote.
"""
import inspect
import json
import sys
import typing

_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}
_tools = {}


def tool(fn):
    hints = typing.get_type_hints(fn)
    props, required = {}, []
    for name, p in inspect.signature(fn).parameters.items():
        hint = typing.get_origin(hints.get(name)) or hints.get(name)
        props[name] = {"type": _TYPES.get(hint, "string")}
        if p.default is p.empty:
            required.append(name)
    _tools[fn.__name__] = (fn, {
        "name": fn.__name__,
        "description": inspect.getdoc(fn) or "",
        "inputSchema": {"type": "object", "properties": props, "required": required},
    })
    return fn


def _handle(method, params):
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": sys.argv[0].rsplit("/", 1)[-1], "version": "1"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [spec for _, spec in _tools.values()]}
    if method == "tools/call":
        if params.get("name") not in _tools:
            raise LookupError(f"no tool named {params.get('name')}")
        try:
            out = _tools[params["name"]][0](**(params.get("arguments") or {}))
            text = out if isinstance(out, str) else json.dumps(out, default=str)
            return {"content": [{"type": "text", "text": text}]}
        except Exception as e:  # a tool failure is a result, not a protocol error
            return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
    raise LookupError(f"unsupported method {method}")


def run():
    wire, sys.stdout = sys.stdout, sys.stderr  # stray prints must not corrupt the protocol
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "id" not in msg:  # notification
            continue
        try:
            reply = {"result": _handle(msg.get("method"), msg.get("params") or {})}
        except LookupError as e:
            reply = {"error": {"code": -32601, "message": str(e)}}
        wire.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], **reply}) + "\n")
        wire.flush()
