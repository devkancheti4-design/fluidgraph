"""mcp.py - the graph for any assistant that speaks MCP (stdio, JSON-RPC 2.0)

    fluidgraph mcp [--root FOLDER]        (default: the project the current folder belongs to)

Six tools with short descriptions, because an assistant reads every one of them in every session. All but `build` only
read. `build` writes nothing outside the project's own .fluidgraph folder. The project's code is read, never run."""

import contextlib
import io
import json
import os
import sys

from . import __version__

LATEST = "2025-06-18"
KNOWN = {"2024-11-05", "2025-03-26", "2025-06-18"}
INSTRUCTIONS = ("A graph of this codebase, made from the source itself. Use it when the answer is how code connects (what calls this, what a "
                "change breaks, how two things join, what this repository is made of); for plain text, your own search is as good. Answers are "
                "places (file:line) that you can open directly.")
READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
DOES = ["explain", "def", "callers", "callees", "affected", "tests", "path", "outline", "importers", "hubs", "areas", "cycles", "uncalled", "notes", "diff"]


def _tool(name, title, text, props, required=(), hints=READ_ONLY):
    schema = {"type": "object", "properties": props}
    if required:
        schema["required"] = list(required)
    return {"name": name, "title": title, "description": text, "inputSchema": schema, "annotations": dict(hints, title=title)}


STRINGS = {"type": "array", "items": {"type": "string"}}
TOOLS = [
    _tool("map", "Codebase map", "The whole codebase on one page: folders, the areas that work together, the most used definitions.", {}),
    _tool("graph", "Ask the graph",
          "How code connects. do: explain | def | callers | callees | affected (what a change breaks) | tests | path (two names) | outline or "
          "importers (a file) | hubs | areas | cycles | uncalled | notes | diff (what the uncommitted work reaches, and the tests to run). "
          "A name is name, Class.name, file.py:name or file.py:120.",
          {"do": {"type": "string", "enum": DOES}, "names": dict(STRINGS, description="names or files it is about"),
           "all": {"type": "boolean", "description": "every line of a long answer"}}, ("do",)),
    _tool("find", "Find code", "The numbered pieces of code that mention these words, with the line that matches.",
          {"words": dict(STRINGS, minItems=1), "within": {"type": "string", "description": "only this folder or file"}}, ("words",)),
    _tool("get", "Exact code", "Exact code: of a definition by name, or of numbered pieces.", {"what": dict(STRINGS, minItems=1)}, ("what",)),
    _tool("ask", "Ask about the code", "What the code itself says about a question, found by law without a model; else the pieces most likely to hold "
          "the answer. Quote text from the code if you know any.", {"question": {"type": "string"}}, ("question",)),
    _tool("build", "Build the graph", "Make this project's graph, the first time. Later changes are picked up by themselves.", {},
          hints={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False}),
]
NAMES = {t["name"] for t in TOOLS}


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def words(value, what):
    if isinstance(value, str):
        value = [value]
    if isinstance(value, list) and all(isinstance(v, (str, int)) and not isinstance(v, bool) for v in value):
        return [str(v) for v in value]
    raise ValueError(f"{what} must be a list of strings")


class Server:
    def __init__(self, root=None):
        from .store import find_root
        start = root or os.environ.get("FLUIDGRAPH_ROOT") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        start = os.path.abspath(os.path.expanduser(start))
        self.root = start if root else (find_root(start) or start)

    def cli(self, argv):
        """run one command of the command line, and take what it prints"""
        from . import cli
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
                if isinstance(e.code, str):
                    err.write(e.code)
        text = out.getvalue().rstrip("\n")
        if code in (0, 3, 4):                                     # an answer, several definitions, nothing found: all are answers
            return True, text or "nothing found"
        return False, (text + "\n" + err.getvalue().strip()).strip() or "it did not work"

    def tool(self, name, args):
        from .store import HOME
        at = ["--root", self.root]
        if name == "build":
            if self.root in (os.path.expanduser("~"), os.path.abspath(os.sep)):
                return False, f"{self.root} is not a project. Start the server in the project's folder, or with --root."
            return self._build()
        if not os.path.exists(os.path.join(self.root, HOME, "graph.db")):
            from .store import find_root
            found = find_root(self.root)
            if not found:
                return False, f"No graph of {self.root} yet: call `build` first (about a second per 5 MB of code)."
            self.root = found
            at = ["--root", found]
        if name == "map":
            return self.cli(["map", *at])
        if name == "graph":
            do = args.get("do")
            if do not in DOES:
                raise ValueError(f"do is one of {', '.join(DOES)}")
            names = [n for n in words(args.get("names") or [], "names") if n.strip()]
            if do == "path":
                if len(names) != 2:
                    raise ValueError("path needs two names")
            elif do in ("outline", "importers"):
                if len(names) != 1:
                    raise ValueError(f"{do} needs one file")
            elif do in ("explain", "def", "callers", "callees", "affected", "tests"):
                if not names:
                    raise ValueError(f"{do} needs a name")
            elif do in ("hubs", "areas", "cycles", "uncalled"):
                names = []
            elif do == "diff":
                names = names[:1]
                if names and names[0].startswith("-"):
                    raise ValueError("diff takes a revision")
            return self.cli([do, *at] + (["--all"] if args.get("all") is True else []) + (["--", *names] if names else []))
        if name == "find":
            got = [w for w in words(args.get("words"), "words") if w.strip()]
            if not got:
                raise ValueError("find needs at least one word")
            within = args.get("within")
            if within is not None and not isinstance(within, str):
                raise ValueError("within must be a string")
            return self.cli(["find", *at] + ([f"--in={within}"] if within else []) + ["--", *got])
        if name == "get":
            got = [w for w in words(args.get("what"), "what") if w.strip()]
            if not got:
                raise ValueError("get needs a name or a piece number")
            return self.cli(["get", *at, "--", *got])
        q = args.get("question")
        if not isinstance(q, str) or not q.strip():
            raise ValueError("ask needs a question")
        return self.cli(["ask", *at, "--", q])

    def _build(self):
        ok, text = self.cli(["build", self.root, "-q"])
        if not ok:
            return ok, text
        return self.cli(["status", "--root", self.root])

    def call(self, params):
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in NAMES:
            raise RpcError(-32602, f"Unknown tool: {name}")
        if not isinstance(args, dict):
            raise RpcError(-32602, "arguments must be an object")
        try:
            ok, text = self.tool(name, args)
        except ValueError as e:
            ok, text = False, str(e)
        except Exception as e:                                    # say so to the assistant; the server keeps running
            ok, text = False, f"{type(e).__name__}: {e}"
        return {"content": [{"type": "text", "text": text}], "isError": not ok}

    def handle(self, msg):
        """One JSON-RPC message in; the reply, or None for notifications and stray responses"""
        if not isinstance(msg, dict):
            return error(None, -32600, "Invalid Request")
        if "method" not in msg:
            return None
        mid, method, params, quiet = msg.get("id"), msg["method"], msg.get("params") or {}, "id" not in msg
        try:
            if not isinstance(method, str) or not isinstance(params, dict):
                raise RpcError(-32600, "Invalid Request")
            if method == "initialize":
                asked = params.get("protocolVersion")
                result = {"protocolVersion": asked if asked in KNOWN else LATEST, "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": {"name": "fluidgraph", "title": "FluidGraph", "version": __version__}, "instructions": INSTRUCTIONS}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                if quiet:
                    return None
                result = self.call(params)
            elif quiet:
                return None
            else:
                raise RpcError(-32601, f"Method not found: {method}")
        except RpcError as e:
            return None if quiet else error(mid, e.code, e.message)
        return None if quiet else {"jsonrpc": "2.0", "id": mid, "result": result}


def error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def serve(server, rfile, wfile):
    """one message a line in, one reply a line out"""
    for raw in rfile:
        if not raw.strip():
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            reply = error(None, -32700, "Parse error")
        else:
            reply = ([r for r in map(server.handle, msg) if r is not None] or None) if isinstance(msg, list) else server.handle(msg)
        if reply is not None:
            wfile.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            wfile.flush()


def main(args):
    real = sys.stdout.buffer
    sys.stdout = sys.stderr                                       # only protocol messages may reach the real stdout
    server = Server(args.root)
    print(f"fluidgraph mcp {__version__}: {server.root}", file=sys.stderr, flush=True)
    try:
        serve(server, sys.stdin.buffer, real)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    return 0
