"""MCP server for Vibelton over stdio. Standard library only.

Start it with ``python3 scripts/vibelton_mcp.py``. It never opens a network port, loads ``.env.local`` or
queues a command. Its only file write is a request for a person to approve in the Vibelton app. It serves protocol 2026-07-28, which sends its version with each
request, and the earlier revisions that open with ``initialize``.
"""
from __future__ import annotations

import contextlib
import json
import math
import re
import sys
from typing import Any, TextIO

from . import mcp_tools

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18")
META = "io.modelcontextprotocol/"
SERVER_INFO = {"name": "vibelton", "title": "Vibelton", "version": "0.2.0"}
MAX_LINE = 1_000_000
INSTRUCTIONS = (
    "Vibelton and Ableton Live on this computer. Call live_status first. To change something, call preview_batch, then "
    "request_apply, then tell the person to open Vibelton and hold the approve button. Only they can approve, and only track pan "
    "and named controls on Ableton's own devices can be changed. For anything else, point them to the Vibelton app. Only call a change "
    "confirmed when job_status returns the result 'verified'. Mute, visible Live state and sound cannot be checked. "
    "Tool results go to the AI provider behind this client."
)


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code, self.data = code, data


# --- input checking: the JSON Schema keywords used in mcp_tools.json ----------------------------------

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float)}


def problem(value: Any, schema: dict[str, Any], root: dict[str, Any], where: str = "input") -> str | None:
    """Why ``value`` does not fit ``schema`` (None when it does). Never repeats the value."""
    if "$ref" in schema:
        schema = root["$defs"][schema["$ref"].rsplit("/", 1)[1]]
    if "oneOf" in schema:
        kind = value.get("type") if isinstance(value, dict) else None
        option = next((o for o in schema["oneOf"] if o["properties"]["type"]["const"] == kind), None)
        if option is None:
            return "%s.type must be one of: %s" % (where, ", ".join(o["properties"]["type"]["const"] for o in schema["oneOf"]))
        return problem(value, option, root, where)
    if "const" in schema:
        return None if value == schema["const"] else "%s must be %s" % (where, schema["const"])
    kind = schema["type"]
    if not isinstance(value, TYPES[kind]) or isinstance(value, bool) or (isinstance(value, float) and not math.isfinite(value)):
        return "%s must be a valid %s" % (where, kind)
    if "enum" in schema and value not in schema["enum"]:
        return "%s must be one of: %s" % (where, ", ".join(schema["enum"]))
    if kind == "string":
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", MAX_LINE):
            return "%s has the wrong length" % where
        if "pattern" in schema and not re.fullmatch(schema["pattern"].removeprefix("^").removesuffix("$"), value):
            return "%s has the wrong format" % where
    if kind in ("integer", "number") and not schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf):
        return "%s is out of range" % where
    if kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", math.inf):
            return "%s has the wrong number of items" % where
        return next((p for i, item in enumerate(value) if (p := problem(item, schema["items"], root, "%s[%d]" % (where, i)))), None)
    if kind == "object":
        known = schema.get("properties", {})
        missing = [k for k in schema.get("required", []) if k not in value]
        if missing:
            return "%s is missing: %s" % (where, ", ".join(missing))
        if set(value) - set(known):
            return "%s has unknown fields. Allowed: %s" % (where, ", ".join(known) or "none")
        return next((p for k, v in value.items() if (p := problem(v, known[k], root, "%s.%s" % (where, k)))), None)
    return None


# --- protocol -----------------------------------------------------------------------------------------

class Server:
    def __init__(self) -> None:
        self.legacy = False
        self.tools = {tool["name"]: tool for tool in mcp_tools.TOOLS}

    def handle(self, message: Any) -> dict[str, Any] | None:
        """The reply to one JSON-RPC message, or None for a notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return self._error(None, -32600, "Invalid request")
        if "id" not in message:
            return None
        request_id = message["id"]
        if isinstance(request_id, bool) or not isinstance(request_id, (str, int)):
            return self._error(None, -32600, "Invalid request ID")
        try:
            return {"jsonrpc": "2.0", "id": request_id, "result": self._dispatch(message["method"], message.get("params", {}))}
        except RpcError as exc:
            return self._error(request_id, exc.code, str(exc), exc.data)
        except Exception as exc:   # never let an exception's text, which may quote names, reach the client
            print("vibelton-mcp: %s in %s" % (type(exc).__name__, message["method"][:60]), file=sys.stderr)
            return self._error(request_id, -32603, "Vibelton hit an internal problem")

    @staticmethod
    def _error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    def _dispatch(self, method: str, params: Any) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise RpcError(-32602, "params must be an object")
        if method == "initialize":
            wanted = params.get("protocolVersion")
            self.legacy = True
            return {"protocolVersion": wanted if wanted in LEGACY else LEGACY[0], "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        modern = META + "protocolVersion" in meta
        if modern:
            wanted = meta[META + "protocolVersion"]
            if wanted != MODERN:
                raise RpcError(-32022, "Unsupported protocol version",
                               {"supported": [MODERN, *LEGACY], "requested": wanted if isinstance(wanted, str) else None})
            if not isinstance(meta.get(META + "clientCapabilities"), dict):
                raise RpcError(-32602, "Missing client capabilities")
        elif not self.legacy:
            raise RpcError(-32602, "Send a protocol version with each request, or call initialize first")
        if method == "server/discover" and modern:
            return self._modern({"supportedVersions": [MODERN, *LEGACY], "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS}, True)
        if method == "ping" and not modern:
            return {}
        if method == "tools/list":
            result = {"tools": mcp_tools.TOOLS}
            return self._modern(result, True) if modern else result
        if method == "tools/call":
            result = self._call(params)
            return self._modern(result) if modern else result
        raise RpcError(-32601, "Method not found")

    @staticmethod
    def _modern(result: dict[str, Any], cacheable: bool = False) -> dict[str, Any]:
        cache = {"ttlMs": 300_000, "cacheScope": "private"} if cacheable else {}
        return {"resultType": "complete", **result, **cache, "_meta": {META + "serverInfo": SERVER_INFO}}

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        tool = self.tools.get(params["name"]) if isinstance(params.get("name"), str) else None
        if tool is None:
            raise RpcError(-32602, "Unknown tool")
        arguments = params.get("arguments", {})
        schema = tool["inputSchema"]
        wrong = problem(arguments, schema, schema)
        if wrong:
            return self._result({"error": {"code": "invalid_input", "message": wrong}}, True)
        try:
            return self._result(mcp_tools.HANDLERS[tool["name"]](**arguments))
        except mcp_tools.ToolError as exc:
            return self._result({"error": {"code": exc.code, "message": str(exc)}}, True)

    @staticmethod
    def _result(data: dict[str, Any], failed: bool = False) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": json.dumps(data, allow_nan=False, separators=(",", ":"))}],
                "structuredContent": data, "isError": failed}


def serve(source: TextIO, sink: TextIO) -> None:
    server = Server()
    while line := source.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            while line and not line.endswith("\n"):
                line = source.readline(MAX_LINE)
            reply = Server._error(None, -32600, "Message is too long")
        elif not line.strip():
            continue
        else:
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                reply = Server._error(None, -32700, "Parse error")
            else:
                reply = server.handle(message)
        if reply is not None:
            sink.write(json.dumps(reply, allow_nan=False, separators=(",", ":")) + "\n")
            sink.flush()


def main() -> None:
    mcp_tools.seal()
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sink = sys.stdout
    # Only protocol messages may reach stdout, so anything a module prints goes to stderr.
    with contextlib.redirect_stdout(sys.stderr), contextlib.suppress(KeyboardInterrupt, BrokenPipeError):
        serve(sys.stdin, sink)


if __name__ == "__main__":
    main()
