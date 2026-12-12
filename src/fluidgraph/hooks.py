"""hooks.py - the bolt-on: what an assistant hears from the graph without asking

    fluidgraph hook <assistant> <event>       reads the event as JSON from stdin, prints JSON for the assistant, or nothing

  after a search   (grep, rg, the assistant's own search) the BOLT law decides for every definition the results sit in. For
                   the few it speaks on, one line: where the definition ends and what uses it. Otherwise silence.
  after an edit    the edited file is read again. When the edit changed a signature, or took away something that other
                   files still use, one line says where it is used.
  on a prompt      when the prompt names a definition that exists exactly once, one line says where it is.

It adds facts to what the assistant already sees. It never blocks, replaces or repeats a search, and never orders anything.
On any trouble, on a project without a graph, and whenever it has nothing worth its tokens, it prints nothing."""

import hashlib
import json
import os
import re
import sys
import time

from . import store
from .laws import BOLT

MOST_SEARCH, MOST_EDIT, MOST_PROMPT = 3, 4, 3        # lines added at most
GREP = re.compile(r"(?:^|[\n;&|(]\s*|\bxargs\s+(?:-\S+\s+)*|\bgit\s+)(?:e?grep|rg|ag|ugrep)\b")
LINE = re.compile(r"^(?P<p>(?:/|\./|\.\./|[A-Za-z]:[\\/]|[\w@.+ -]+/|[\w@.+-]+\.\w{1,8})[^:\n]{0,240}?):(?P<n>\d{1,6}):(?P<t>.*)$")
BARE = re.compile(r"^(?P<n>\d{1,6}):(?P<t>.*)$")
CTX = re.compile(r"^(?P<p>(?:/|\./|\.\./|[\w@.+-]+/|[\w@.+-]+\.\w{1,8})[^\n]{0,240}?)-(?P<n>\d{1,6})-(?P<t>.*)$")
BCTX = re.compile(r"^(?P<n>\d{1,6})-(?P<t>.*)$")
CD = re.compile(r"(?:^|[;&\n]\s*)cd\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|]+))")
WORD = r"(\"[^\"]+\"|'[^']+'|[^\s;|&<>()]+)"
SED = re.compile(r"sed\s+-n\s+(?:-e\s+)?(?:\"([^\"]+)\"|'([^']+)'|(\d+,\d+p))\s+" + WORD)
CAT = re.compile(r"(?:^|[;&|\n]\s*)(?:cat|nl\s+-ba|nl|bat)\s+(?:-n\s+)?" + WORD)
PATCH = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+)$", re.M)
SHELLS = {"bash", "shell", "execute", "run_shell_command", "run_terminal_cmd", "run_terminal_command", "terminal", "exec", "exec_command", "local_shell"}
SEARCHES = {"grep", "grep_search", "search_file_content", "codebase_search", "search"}
EDITS = {"edit", "write", "multiedit", "create", "replace", "write_file", "edit_file", "apply_patch", "search_replace", "str_replace_editor",
         "notebookedit", "str_replace"}


# ---- what the assistants send ----------------------------------------------------------------------------------------

def text_of(value):
    """the text a tool printed, however the assistant wraps it"""
    if value is None:
        return ""
    if isinstance(value, str):
        s = value.strip()
        if s[:1] in "{[" and len(s) < 2_000_000:
            try:
                got = text_of(json.loads(s))
                return got or value
            except ValueError:
                pass
        return value
    if isinstance(value, list):
        return "\n".join(x for x in (text_of(v) for v in value) if x)
    if isinstance(value, dict):
        for k in ("stdout", "content", "llmContent", "text_result_for_llm", "textResultForLlm", "output", "text", "result", "returnDisplay"):
            if value.get(k):
                return text_of(value[k])
    return ""


def first(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


def understand(p, event):
    """an assistant's event, whichever way it writes it -> what happened"""
    tool = str(first(p, "tool_name", "toolName") or "")
    given = first(p, "tool_input", "toolInput", "toolArgs", "args") or {}
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            given = {"command": given}
    if not isinstance(given, dict):
        given = {}
    cwd = first(p, "cwd") or first(given, "cwd", "working_directory") or (first(p, "workspace_roots", "workspaceRoots") or [None])[0]
    cwd = cwd or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    command = first(given, "command", "cmd") or ""
    if isinstance(command, list):
        command = " ".join(map(str, command))
    out = text_of(first(p, "tool_response", "tool_result", "toolResult", "tool_output", "output"))
    low = tool.lower().rsplit("__", 1)[-1]
    kind = "other"
    if event == "prompt" or (not tool and first(p, "prompt", "user_prompt")):
        kind = "prompt"
    elif low in SEARCHES or (low in SHELLS and GREP.search(command)):
        kind = "search"
    elif low in EDITS:
        kind = "edit"
    elif low in SHELLS and PATCH.search(command):
        kind = "edit"
    paths = []
    f = first(given, "file_path", "path", "filePath", "absolute_path", "target_file")
    if kind == "edit":
        patch = command or str(first(given, "input", "patch", "content") or "")
        paths = PATCH.findall(patch) if "*** " in patch and PATCH.search(patch) else ([f] if f else [])
    return dict(kind=kind, tool=low, cwd=cwd, command=command, out=out, paths=paths, path=f if low in SEARCHES else None,
                prompt=str(first(p, "prompt", "user_prompt", "userPrompt") or ""),
                session=str(first(p, "session_id", "sessionId", "conversation_id") or ""))


# ---- after a search ----------------------------------------------------------------------------------------------------

def unquote(s):
    return s[1:-1] if s[:1] in "\"'" and s[-1:] == s[:1] else s


def full(path, cwd):
    path = os.path.expanduser(path)
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(cwd, path))


def folder(command, cwd):
    """the folder a command's first search runs in"""
    d, g = cwd, GREP.search(command)
    for m in CD.finditer(command):
        if g and m.start() > g.start():
            break
        d = full(next(x for x in m.groups() if x), d)
    return d


def printed(e):
    """(hit lines, lines shown around them) as (file, line) from what a search printed"""
    c, base, one = e["command"], e["cwd"], None
    if c:
        base = folder(c, base)
        tokens = re.findall(r"\"[^\"]+\"|'[^']+'|[^\s;|&]+", c)
        files = {full(unquote(t), base) for t in tokens if re.search(r"\.\w{1,8}[\"']?$", t)}
        files = [f for f in files if os.path.isfile(f)]
        one = files[0] if len(files) == 1 else None
    elif e["path"] and os.path.isfile(full(e["path"], base)):
        one = full(e["path"], base)
    hits, around = [], []
    for ln in e["out"].split("\n")[:600]:
        m = LINE.match(ln)
        if m:
            hits.append((full(m["p"], base), int(m["n"]), m["t"]))
            continue
        m = BARE.match(ln)
        if m and one:
            hits.append((one, int(m["n"]), m["t"]))
            continue
        m = CTX.match(ln)
        if m:
            around.append((full(m["p"], base), int(m["n"])))
            continue
        m = BCTX.match(ln)
        if m and one:
            around.append((one, int(m["n"])))
    for m in SED.finditer(c):
        for a, b in re.findall(r"(\d+),(\d+)p", m[1] or m[2] or m[3]):
            around += [(full(unquote(m[4]), base), k) for k in range(int(a), min(int(b), int(a) + 3000) + 1)]
    for m in CAT.finditer(c):
        around += [(full(unquote(m[1]), base), k) for k in range(1, 3001)]
    return hits, around


def bolt_word(hits, at, n, several, files):
    """The BOLT word of one definition a search hit, bit 0 first: 0-1 how many definitions the search hit; 2 a hit is the
    definition's own line; 3 all in one file; 4 the result already shows it; 5-6 its size; 7 hit more than once."""
    body = n.stop - n.start + 1
    defl = n.line in hits
    ends = any(n.stop < k <= n.stop + 4 for k in at["hit"])
    have = sum(1 for k in at["seen"] if n.start <= k <= n.stop)
    given = have * 2 >= body or (defl and ends)
    nd = 0 if several == 1 else 1 if several <= 3 else 2 if several <= 9 else 3
    size = 0 if body <= 15 else 1 if body <= 40 else 2 if body <= 120 else 3
    return nd | defl << 2 | (files == 1) << 3 | given << 4 | size << 5 | (len(hits) > 1) << 7


def pointer(g, n, shown):
    """one line about a definition: where it is, how far it goes, what uses it, leaving out what was just printed"""
    rows = [x for x in g.callers(n) if not x[0].test]
    tests = sum(1 for x in g.callers(n) if x[0].test)
    uses, more = [], 0
    for x in rows:
        ln = x[2][0] if x[2] else x[0].line
        if any((x[0].path, k) in shown for k in (x[2] or [ln])):
            more += 1
        elif len(uses) < 3:
            uses.append(f"{x[0].path}:{ln}" + (f" {x[0].name}" if x[0].id > 0 else ""))
        else:
            more += 1
    out = f"{n.path}:{n.start}-{n.stop} {n.qual}"
    if uses:
        out += "; used by " + ", ".join(uses) + (f" and {more} more" if more else "")
    elif tests and not rows and not g.loose(n) and not g.likely(n):
        out += f"; used only by tests ({tests})"
    return out


def after_search(p, e):
    from .graph import Graph
    hits, around = printed(e)
    if not hits:
        return []
    root = os.path.realpath(p.root)

    def rel(f):
        f = os.path.realpath(f)
        return os.path.relpath(f, root).replace(os.sep, "/") if f.startswith(root + os.sep) else None
    names = {f: rel(f) for f in {h[0] for h in hits} | {a[0] for a in around}}
    files = sorted({names[h[0]] for h in hits if names[h[0]]})
    if not files:
        return []
    p.update(only=files[:80])
    have = {x for x, in p.db.execute("SELECT path FROM files")}
    text, at = {}, {}
    for f, k, t in hits:
        r = names[f]
        if r not in have:
            continue
        if r not in text:
            text[r] = p.lines(r, 1, 10 ** 9)
        if 0 < k <= len(text[r]) and t.strip() and text[r][k - 1].strip()[:80] == t.strip()[:80]:
            a = at.setdefault(r, dict(hit=set(), seen=set()))
            a["hit"].add(k)
            a["seen"].add(k)
    for f, k in around:
        if names[f] in at:
            at[names[f]]["seen"].add(k)
    g = Graph(p)
    groups = {}
    for r, a in at.items():
        for k in sorted(a["hit"]):
            got = g.nodes("f.path=? AND d.start<=? AND d.stop>=? AND d.kind NOT IN ('const','macro')", (r, k, k), "d.start DESC, d.id DESC LIMIT 1")
            if got:
                groups.setdefault(got[0].id, (got[0], []))[1].append(k)
    if not groups:
        return []
    nfiles = len({n.path for n, _ in groups.values()})
    shown = {(r, k) for r, a in at.items() for k in a["seen"]}
    out = []
    for n, ks in groups.values():
        w = bolt_word(ks, at[n.path], n, len(groups), nfiles)
        if BOLT[w] == 1:
            out.append((n, len(ks)))
    out.sort(key=lambda x: (x[0].test, -x[1]))
    return [(f"d:{n.path}:{n.qual}", pointer(g, n, shown)) for n, _ in out[:MOST_SEARCH]]


# ---- after an edit -----------------------------------------------------------------------------------------------------

def shape(sig):
    """a signature without what a caller cannot notice"""
    return re.sub(r"[\s{;:]+", " ", sig or "").strip()


def after_edit(p, e):
    from .graph import Graph
    root, out = os.path.realpath(p.root), []
    rels = []
    for f in e["paths"][:20]:
        f = os.path.realpath(full(f, e["cwd"]))
        if f.startswith(root + os.sep):
            rels.append(os.path.relpath(f, root).replace(os.sep, "/"))
    g = Graph(p)
    before, users = {}, {}
    for r in rels:
        for n in g.nodes("f.path=? AND d.kind<>'const'", (r,)):
            before[(r, n.qual)] = n
            rows = [x for x in g.callers(n) if x[0].path != r]
            if rows:
                users[(r, n.qual)] = rows
    p.update(only=rels)
    now = {}
    for r in rels:
        for n in g.nodes("f.path=?", (r,)):
            now.setdefault((r, n.qual), []).append(n)
    for key, rows in users.items():
        old, new = before[key], now.get(key)
        if new and any(shape(n.sig) == shape(old.sig) for n in new):
            continue
        real = [x for x in rows if not x[0].test] or rows
        uses = ", ".join(f"{x[0].path}:{x[2][0] if x[2] else x[0].line}" for x in real[:5])
        more = len(rows) - min(5, len(real))
        what = f"{old.qual} changed its signature" if new else f"{old.qual} is no longer in {key[0]}"
        stamp = shape(new[0].sig) if new else "gone"
        out.append((f"e:{key[0]}:{old.qual}:{stamp}", f"{what}; used by {uses}" + (f" and {more} more" if more > 0 else "")))
    return out[:MOST_EDIT]


# ---- on a prompt -------------------------------------------------------------------------------------------------------

def on_prompt(p, e):
    from . import ask
    from .graph import Graph
    text = e["prompt"]
    if not 8 <= len(text) <= 20000:
        return []
    out = []
    q = ask.quote_of(text[:4000])
    if len(q) >= 12 and len(q.split()) >= 2 and text.rstrip().endswith("?"):
        d = ask.decide(ask.Eyes(p), text[:4000])
        if d["alone"]:
            out.append((f"a:{d['answer']}", f"{d['answer']} (read from the code)"))
    for _, n in ask.places(Graph(p), text[:6000], MOST_PROMPT):
        if f"{n.path}:{n.line}" not in text:
            out.append((f"d:{n.path}:{n.qual}", f"{n.path}:{n.start}-{n.stop} {n.sig or n.qual}"))
    return out[:MOST_PROMPT]


# ---- saying it ---------------------------------------------------------------------------------------------------------

def unsaid(p, session, rows):
    """only what this session has not heard yet"""
    if not rows:
        return []
    where = os.path.join(p.home, "said")
    os.makedirs(where, exist_ok=True)
    path = os.path.join(where, hashlib.sha256((session or "none").encode()).hexdigest()[:24])
    heard = set()
    if session:
        try:
            with open(path, encoding="utf-8") as fh:
                heard = set(fh.read().split("\n"))
        except OSError:
            old = time.time() - 3 * 86400                          # a new session: forget sessions that ended days ago
            for f in os.listdir(where):
                f = os.path.join(where, f)
                try:
                    if os.path.getmtime(f) < old:
                        os.remove(f)
                except OSError:
                    pass
    out, fresh = [], []
    for key, text in rows:
        k = hashlib.sha256(key.encode()).hexdigest()[:16]
        if k not in heard:
            heard.add(k)
            fresh.append(k)
            out.append(text)
    if session and fresh:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(fresh) + "\n")
    return out


EVENT_NAMES = {"gemini": "AfterTool"}


def say(assistant, kind, lines):
    """the assistant's own way of taking extra context"""
    text = "From the code graph:\n" + "\n".join(lines)
    if assistant == "cursor":
        return {"additional_context": text}
    if assistant == "copilot":
        return {"additionalContext": text}
    event = "UserPromptSubmit" if kind == "prompt" else EVENT_NAMES.get(assistant, "PostToolUse")
    if assistant in ("gemini",) and kind == "prompt":
        event = "BeforeAgent"
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def run(assistant, event):
    raw = sys.stdin.buffer.read(8_000_000).decode("utf-8", "replace")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        return 0
    e = understand(payload, event)
    if e["kind"] == "other":
        return 0
    start = e["cwd"]
    if e["kind"] == "edit" and e["paths"]:
        start = os.path.dirname(full(e["paths"][0], e["cwd"]))
        while not os.path.isdir(start) and len(start) > 1:
            start = os.path.dirname(start)
    p = store.Project.find(start)
    try:
        rows = {"search": after_search, "edit": after_edit, "prompt": on_prompt}[e["kind"]](p, e)
        lines = unsaid(p, e["session"], rows)
    finally:
        p.close()
    if lines:
        sys.stdout.write(json.dumps(say(assistant, e["kind"], lines), ensure_ascii=False) + "\n")
    return 0
