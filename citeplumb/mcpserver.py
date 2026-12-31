"""A small MCP server over stdio (tools only), and the project-folder guard. Standard library only.

Speaks the `initialize` handshake revisions of the protocol. Clients for 2026-07-28 probe with
`server/discover`, get "method not found", and fall back to the handshake, as the spec describes.
"""
import json
import os
import sys
from pathlib import Path

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


class ToolError(Exception):
    """A problem to hand back to the agent in plain words."""


class Project:
    """The one folder the tools may read from and write to."""

    def __init__(self, explicit=None, env=None):
        env = os.environ if env is None else env
        given = explicit or env.get("CLAUDE_PROJECT_DIR")    # Claude Code sets this for stdio servers
        root = Path(given or os.getcwd()).expanduser().resolve()
        self.root, self.problem = root, ""
        too_wide = not explicit and (root == Path(root.anchor) or (not given and root == Path.home().resolve()))
        if not root.is_dir():
            self.problem = f"the project folder does not exist: {root}"
        elif too_wide:
            self.problem = (f"no project folder was given and the server started in {root}. "
                            "Add `--root /path/to/your/project` to the server's arguments.")

    def contains(self, path):
        path = Path(path).resolve()
        return path == self.root or self.root in path.parents

    def path(self, value):
        """Resolve a path from the agent; refuse anything outside the project, symlinks included."""
        if self.problem:
            raise ToolError(self.problem)
        path = Path(value).expanduser()
        path = (path if path.is_absolute() else self.root / path).resolve()
        if not self.contains(path):
            raise ToolError(f"{value} is outside the project folder {self.root}")
        return path

    def relative(self, path):
        try:
            return Path(path).resolve().relative_to(self.root).as_posix() or "."
        except ValueError:
            return str(path)


_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list}


def _check_arguments(schema, args):
    if not isinstance(args, dict):
        raise ToolError("arguments must be an object")
    properties = schema.get("properties", {})
    for name in schema.get("required", []):
        if name not in args:
            raise ToolError(f"missing argument: {name}")
    for name, value in args.items():
        rule = properties.get(name)
        if rule is None:
            raise ToolError(f"unknown argument: {name}")
        kind = rule.get("type")
        if not isinstance(value, _TYPES[kind]) or (kind == "integer" and isinstance(value, bool)):
            raise ToolError(f"argument {name} must be of type {kind}")
        if "enum" in rule and value not in rule["enum"]:
            raise ToolError(f"argument {name} must be one of: {', '.join(rule['enum'])}")
        if "minimum" in rule and value < rule["minimum"]:
            raise ToolError(f"argument {name} must be at least {rule['minimum']}")


class Server:
    def __init__(self, name, version, instructions, tools):
        """tools: dicts with name, description, inputSchema, annotations and run(arguments) -> dict."""
        self.info = {"name": name, "version": version}
        self.instructions = instructions
        self.tools = {t["name"]: t for t in tools}

    def handle(self, message):
        """The response to one JSON-RPC message, or None if it takes no response."""
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            if isinstance(message, dict) and ("result" in message or "error" in message):
                return None
            return _error(None, -32600, "invalid request")
        if "id" not in message:
            return None                      # a notification
        ident, method = message["id"], message["method"]
        params = message.get("params") or {}
        if not isinstance(params, dict):
            return _error(ident, -32602, "params must be an object")
        if method == "initialize":
            asked = params.get("protocolVersion")
            result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[-1],
                      "capabilities": {"tools": {}}, "serverInfo": self.info,
                      "instructions": self.instructions}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [{k: v for k, v in t.items() if k != "run"} for t in self.tools.values()]}
        elif method == "tools/call":
            tool = self.tools.get(params.get("name"))
            if not tool:
                return _error(ident, -32602, f"unknown tool: {params.get('name')}")
            result = self._call(tool, params.get("arguments") or {})
        else:
            return _error(ident, -32601, f"method not found: {method}")
        return {"jsonrpc": "2.0", "id": ident, "result": result}

    def _call(self, tool, args):
        try:
            _check_arguments(tool["inputSchema"], args)
            data = tool["run"](args)
        except (ToolError, OSError, ValueError) as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except Exception as e:      # one bad input must not take the server down
            print(f"{tool['name']}: {type(e).__name__}: {e}", file=sys.stderr)
            return {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return {"content": [{"type": "text", "text": text}], "structuredContent": data, "isError": False}

    def serve(self, stdin=None, stdout=None):
        """One JSON message per line until stdin closes. stdout carries nothing else."""
        stdin = stdin or sys.stdin.buffer
        out = stdout or sys.stdout.buffer
        saved, sys.stdout = sys.stdout, sys.stderr      # a stray print must not corrupt the stream
        try:
            for line in stdin:
                if not line.strip():
                    continue
                try:
                    message = json.loads(line.decode("utf-8", "replace"))
                except (ValueError, RecursionError):
                    reply = _error(None, -32700, "parse error")
                else:
                    if isinstance(message, list):       # batches, allowed by 2025-03-26
                        reply = [r for r in map(self.handle, message) if r] or None
                    else:
                        reply = self.handle(message)
                if reply is not None:
                    out.write(json.dumps(reply).encode("ascii") + b"\n")
                    out.flush()
        except (BrokenPipeError, KeyboardInterrupt):
            pass
        finally:
            sys.stdout = saved
        return 0


def _error(ident, code, message):
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}
