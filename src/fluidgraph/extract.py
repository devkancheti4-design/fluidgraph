"""extract.py - what one source file defines, calls, imports and explains.

    extract(path, text, lang) -> {"defs": [...], "calls": [...], "imports": [...], "notes": [...], "intent": str}

  defs     Def(name, kind, qual, parent, line, start, end, sig, doc)
           kind: func, method, class, type, module, const, macro, table, resource
           line is the line that names it; start..end is the whole definition (decorators and comments' code included);
           parent is the index of the definition it sits in, or -1
  calls    Call(name, recv, rtype, line, owner, how)
           recv is what stands before the dot ("self", "np", "a.b", "?" for something without a name, "" for nothing),
           rtype the class of that receiver when the file itself says it, owner the index of the definition the call
           sits in (-1: the file's top level), how one of: call, new, base, ref
  imports  Import(target, name, alias, line): `target` as the file writes it (a module, a path), the name taken from it
           ("" for the whole module, "*" for everything) and what the file calls it
  notes    (line, tag, text): TODO, FIXME, NOTE, WHY, HACK ... comments and ADR / RFC references

Python is read by Python's own parser. The other languages are read through lvs's lexer, so nothing here needs a grammar
to be downloaded, and nothing here can fail on odd input: what it cannot read, it leaves out.
"""

import ast
import bisect
import re
import warnings
from collections import namedtuple

from .lvs import langs as L

Def = namedtuple("Def", "name kind qual parent line start end sig doc")
Call = namedtuple("Call", "name recv rtype line owner how")
Import = namedtuple("Import", "target name alias line")

SIG = 160                          # characters kept of a signature
CONST = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")
NOTE = re.compile(r"(?:#|//|/\*|\*|--|<!--|%|;)\s*(?P<tag>TODO|FIXME|XXX|HACK|BUG|NOTE|WHY|WARNING|IMPORTANT|RATIONALE|"
                  r"DECISION|SAFETY)\b\s*(?:\([^)\n]{0,40}\))?\s*[:\-]?\s*(?P<text>[^\n]{0,200})")
REFERENCE = re.compile(r"\b(?P<tag>ADR|RFC|PEP)[- ]?(?P<num>\d{1,5})\b")
CONTAINERS = ("class", "type", "module")


def clip(text, n=SIG):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[:n - 1] + "…"


def extract(path, text, lang):
    """Everything one file defines and uses. Never raises on odd source."""
    out = None
    if lang == "python":
        try:
            out = _python(text)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            out = None
    if out is None:
        try:
            out = _generic(text, lang)
        except RecursionError:
            out = dict(defs=[], calls=[], imports=[])
    out["notes"] = _notes(text)
    return out


def _notes(text, limit=60):
    out = []
    if not any(t in text for t in ("TODO", "FIXME", "XXX", "HACK", "BUG", "NOTE", "WHY", "WARNING", "IMPORTANT", "RATIONALE",
                                   "DECISION", "SAFETY", "ADR", "RFC", "PEP")):
        return out
    for i, line in enumerate(text.split("\n"), 1):
        m = NOTE.search(line)
        if m:
            said = re.sub(r"\s*(?:\*/|-->)\s*$", "", m.group("text")).strip()
            if said:
                out.append((i, m.group("tag"), clip(said, 140)))
        else:
            r = REFERENCE.search(line)
            if r and re.search(r"#|//|\*|--", line[:r.start()] or ""):
                out.append((i, f"{r.group('tag')}-{r.group('num')}", clip(line, 140)))
        if len(out) >= limit:
            break
    return out


# ---- Python ------------------------------------------------------------------------------------------------------

def _dotted(node):
    """a.b.c as a string, or None"""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id] + parts[::-1])
    return None


def _type_name(node):
    """The class an annotation names: Foo, pkg.Foo, Optional[Foo], "Foo", Foo | None -> Foo"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        m = re.match(r"\s*(?:[\w.]+\.)?([A-Z]\w*)\s*$", node.value)
        return m.group(1) if m else None
    if isinstance(node, ast.Subscript):
        if _type_name(node.value) in ("Optional", "Annotated", "Final", "ClassVar", "Type", "type"):
            inner = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) and node.slice.elts else node.slice
            return _type_name(inner)
        return _type_name(node.value)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left = _type_name(node.left)
        return left if left not in (None, "None") else _type_name(node.right)
    return None


class _Py(ast.NodeVisitor):
    def __init__(self, text):
        self.lines = text.split("\n")
        self.defs, self.calls, self.imports = [], [], []
        self.stack = []                 # indices of the enclosing definitions
        self.vars = [{}]                # per scope: variable -> class name
        self.attrs = {}                 # class index -> {attribute -> class name}
        self.refs = []                  # (name, recv, line, owner), kept if the name is this file's or imported
        self.known = set()

    def sig(self, line):
        out = self.lines[line - 1].strip() if 0 < line <= len(self.lines) else ""
        i = line
        while i < len(self.lines) and i < line + 12 and len(out) < SIG and not re.search(r":\s*(?:#.*)?$", out):
            out += " " + self.lines[i].strip()
            i += 1
        return clip(re.sub(r":\s*(?:#.*)?$", "", out))

    @property
    def owner(self):
        return self.stack[-1] if self.stack else -1

    def home(self):
        """index of the class the code is in, or None"""
        for i in reversed(self.stack):
            if self.defs[i].kind == "class":
                return i
        return None

    def add(self, name, kind, node, sig, doc=""):
        parent = self.owner
        qual = (self.defs[parent].qual + "." if parent >= 0 else "") + name
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        self.defs.append(Def(name, kind, qual, parent, node.lineno, start, getattr(node, "end_lineno", None) or node.lineno,
                             sig, doc))
        return len(self.defs) - 1

    def scope(self, idx, body):
        self.stack.append(idx)
        for n in body:
            self.visit(n)
        self.stack.pop()

    def visit_ClassDef(self, node):
        for d in node.decorator_list:
            self.use(d, "ref")
        for b in node.bases:
            if isinstance(b, ast.Subscript):             # Base[int]: the class is Base
                self.visit(b.slice)
                b = b.value
            name = _dotted(b)
            if name:
                recv, _, last = name.rpartition(".")
                self.calls.append((last, recv, "", b.lineno, ("class", node.name, node.lineno), "base"))
            else:
                self.visit(b)
        for k in node.keywords:
            self.visit(k.value)
        doc = ast.get_docstring(node) or ""
        idx = self.add(node.name, "class", node, self.sig(node.lineno), clip(doc.strip().split("\n")[0], 120) if doc.strip() else "")
        # attributes whose class the file itself says: self.x = Foo(...), x: Foo, self.x = param (annotated)
        found = {}
        for n in ast.walk(node):
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, (ast.Name, ast.Attribute)):
                t = _type_name(n.annotation)
                name = n.target.id if isinstance(n.target, ast.Name) else n.target.attr
                if t:
                    found.setdefault(name, t)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                params = {a.arg: _type_name(a.annotation) for a in n.args.args + n.args.kwonlyargs if a.annotation}
                for m in ast.walk(n):
                    if isinstance(m, ast.Assign) and len(m.targets) == 1 and isinstance(m.targets[0], ast.Attribute) \
                            and isinstance(m.targets[0].value, ast.Name) and m.targets[0].value.id == "self":
                        t = self.made(m.value) or (params.get(m.value.id) if isinstance(m.value, ast.Name) else None)
                        if t:
                            found.setdefault(m.targets[0].attr, t)
        self.attrs[idx] = found
        self.vars.append({})
        self.scope(idx, node.body)
        self.vars.pop()

    def made(self, value):
        """The class a value is an instance of, if it is written Foo(...) or pkg.Foo(...) with a capital"""
        if isinstance(value, ast.Await):
            value = value.value
        if isinstance(value, ast.Call):
            name = _dotted(value.func)
            if name:
                last = name.rsplit(".", 1)[-1]
                if re.match(r"_?[A-Z][a-z0-9]", last) or (len(last) > 1 and last[0].isupper() and not last.isupper()):
                    return last
        return None

    def _func(self, node):
        for d in node.decorator_list:
            self.use(d.func if isinstance(d, ast.Call) else d, "ref")
            if isinstance(d, ast.Call):
                for a in d.args + [k.value for k in d.keywords]:
                    self.visit(a)
        a = node.args
        for x in a.defaults + [d for d in a.kw_defaults if d]:
            self.visit(x)
        for p in a.posonlyargs + a.args + a.kwonlyargs + [z for z in (a.vararg, a.kwarg) if z]:
            if p.annotation:
                self.annotation(p.annotation)
        if node.returns:
            self.annotation(node.returns)
        inside = bool(self.stack) and self.defs[self.stack[-1]].kind == "class"
        doc = ast.get_docstring(node) or ""
        idx = self.add(node.name, "method" if inside else "func", node, self.sig(node.lineno),
                       clip(doc.strip().split("\n")[0], 120) if doc.strip() else "")
        scope = {}
        for p in a.posonlyargs + a.args + a.kwonlyargs:
            t = _type_name(p.annotation) if p.annotation else None
            if t:
                scope[p.arg] = t
        self.vars.append(scope)
        self.scope(idx, node.body)
        self.vars.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _func

    def annotation(self, node):
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                self.refs.append((n.id, "", n.lineno, self.owner))
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Za-z_]\w*", n.value):
                self.refs.append((n.value, "", n.lineno, self.owner))

    def visit_Assign(self, node):
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            t = self.made(node.value)
            if t:
                self.vars[-1][name] = t
            elif name in self.vars[-1]:
                self.vars[-1].pop(name)
            if CONST.match(name) and (not self.stack or self.defs[self.stack[-1]].kind == "class"):
                self.add(name, "const", node, clip(self.lines[node.lineno - 1]))
        self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name):
            name, t = node.target.id, _type_name(node.annotation)
            if t:
                self.vars[-1][name] = t
            if CONST.match(name) and (not self.stack or self.defs[self.stack[-1]].kind == "class"):
                self.add(name, "const", node, clip(self.lines[node.lineno - 1]))
        self.annotation(node.annotation)
        if node.value:
            self.visit(node.value)

    def visit_With(self, node):
        for item in node.items:
            t = self.made(item.context_expr)
            if t and isinstance(item.optional_vars, ast.Name):
                self.vars[-1][item.optional_vars.id] = t
        self.generic_visit(node)

    visit_AsyncWith = visit_With

    def visit_Import(self, node):
        for a in node.names:
            self.imports.append(Import(a.name, "", a.asname or a.name.split(".")[0], node.lineno))
            self.known.add(a.asname or a.name.split(".")[0])

    def visit_ImportFrom(self, node):
        target = "." * node.level + (node.module or "")
        for a in node.names:
            self.imports.append(Import(target, a.name, a.asname or a.name, node.lineno))
            self.known.add(a.asname or a.name)

    def type_of(self, recv):
        """The class of a dotted receiver, when the file itself says it"""
        head, _, rest = recv.partition(".")
        if head in ("self", "cls"):
            h = self.home()
            if h is None:
                return ""
            if not rest:
                return self.defs[h].name
            return self.attrs.get(h, {}).get(rest, "") if "." not in rest else ""
        if rest:
            return ""
        for scope in reversed(self.vars):
            if head in scope:
                return scope[head]
        return ""

    def use(self, func, how):
        """A name used as a function: add a call (or a reference) for it."""
        if isinstance(func, ast.Name):
            self.calls.append((func.id, "", "", func.lineno, self.owner, how))
            return
        if isinstance(func, ast.Attribute):
            recv = _dotted(func.value)
            rtype = ""
            if recv is None:
                inner = func.value
                if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name) and inner.func.id == "super":
                    recv, h = "super", self.home()
                    rtype = ""
                elif isinstance(inner, ast.Call):
                    recv, rtype = "?", self.made(inner) or ""
                elif isinstance(inner, ast.Constant):
                    recv, rtype = "?", type(inner.value).__name__
                else:
                    recv = "?"
            else:
                rtype = self.type_of(recv)
            self.calls.append((func.attr, recv, rtype, getattr(func, "end_lineno", None) or func.lineno, self.owner, how))
            if _dotted(func.value) is None:
                self.visit(func.value)

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, (ast.Name, ast.Attribute)):
            self.use(f, "call")
        else:
            self.visit(f)
        for a in node.args:
            self.visit(a)
        for k in node.keywords:
            self.visit(k.value)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.refs.append((node.id, "", node.lineno, self.owner))

    def visit_Attribute(self, node):
        recv = _dotted(node.value)
        if recv is not None:
            if isinstance(node.ctx, ast.Load):
                self.refs.append((node.attr, recv, node.lineno, self.owner))
        else:
            self.visit(node.value)


def _python(text):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")                    # an odd escape in the file being read is not our news
        tree = ast.parse(text)
    v = _Py(text)
    for n in tree.body:
        v.visit(n)
    # a class statement's bases belong to the class itself
    at = {("class", d.name, d.line): i for i, d in enumerate(v.defs) if d.kind == "class"}
    calls = [Call(n, r, t, ln, at.get(o, -1) if isinstance(o, tuple) else o, how) for n, r, t, ln, o, how in v.calls]
    # references worth keeping: a name this file defines at its top level or imports, or module.name of an import
    top = {d.name for d in v.defs if d.parent < 0} | v.known
    seen = {(c.name, c.recv, c.owner) for c in calls}
    for name, recv, line, owner in v.refs:
        if (name in top if not recv else recv.split(".")[0] in v.known) and (name, recv, owner) not in seen:
            seen.add((name, recv, owner))
            calls.append(Call(name, recv, "", line, owner, "ref"))
    return dict(defs=v.defs, calls=calls, imports=v.imports)


# ---- every other language: lvs's lexer, then definitions, calls and imports ----------------------------------------

JS = {"javascript", "typescript", "markup"}
BRACES = JS | {"go", "rust", "java", "kotlin", "scala", "csharp", "c", "cpp", "objc", "swift", "dart", "php", "solidity", "zig",
               "proto"}
# the word that starts a definition -> its kind
WORDS = {
    "js": {"function": "func", "class": "class", "interface": "class", "enum": "type", "namespace": "module"},
    "go": {"func": "func", "type": "type"},
    "rust": {"fn": "func", "struct": "class", "enum": "type", "trait": "class", "union": "type", "mod": "module",
             "macro_rules": "macro", "type": "type", "impl": "impl", "const": "const", "static": "const"},
    "java": {"class": "class", "interface": "class", "enum": "type", "record": "class"},
    "kotlin": {"fun": "func", "class": "class", "interface": "class", "object": "class", "typealias": "type"},
    "scala": {"def": "func", "class": "class", "trait": "class", "object": "class", "enum": "type", "given": "const"},
    "csharp": {"class": "class", "interface": "class", "struct": "class", "enum": "type", "record": "class", "namespace": "module",
               "delegate": "type"},
    "c": {"struct": "class", "union": "type", "enum": "type"},
    "cpp": {"struct": "class", "union": "type", "enum": "type", "class": "class", "namespace": "module", "concept": "type"},
    "objc": {"struct": "class", "union": "type", "enum": "type"},
    "swift": {"func": "func", "class": "class", "struct": "class", "enum": "type", "protocol": "class", "extension": "impl",
              "actor": "class", "typealias": "type"},
    "dart": {"class": "class", "mixin": "class", "enum": "type", "extension": "impl", "typedef": "type"},
    "php": {"function": "func", "class": "class", "interface": "class", "trait": "class", "enum": "type"},
    "solidity": {"contract": "class", "interface": "class", "library": "class", "function": "func", "modifier": "func",
                 "event": "type", "struct": "class", "enum": "type"},
    "zig": {"fn": "func"},
    "proto": {"message": "class", "service": "class", "enum": "type", "rpc": "func"},
}
for _k in JS:
    WORDS[_k] = WORDS["js"]
HARD = {"if", "for", "while", "switch", "return", "sizeof", "do", "else", "new", "await", "typeof", "assert", "defined", "offsetof", "alignof",
        "static_assert", "decltype", "noexcept", "yield", "try", "catch", "throw", "case"}                     # never a name, in any language
CONTROL = {"if", "for", "while", "switch", "catch", "return", "sizeof", "do", "else", "synchronized", "using", "lock", "foreach",
           "fixed", "when", "with", "function", "new", "throw", "await", "yield", "typeof", "delete", "match", "loop", "guard", "defer",
           "try", "case", "assert", "in", "of", "not", "and", "or", "elif", "elseif", "unless", "until", "super", "this", "def",
           "fn", "func", "fun", "class", "struct", "import", "from", "let", "var", "const", "static_assert", "decltype", "alignof",
           "noexcept", "catch", "select", "go", "where", "is", "as", "void", "int", "char", "bool", "float", "double", "echo", "print",
           "isset", "empty", "unset", "list", "array", "require", "include", "require_once", "include_once", "exit", "die",
           "offsetof", "typename", "template", "requires", "explicit", "operator", "auto", "public", "private", "protected",
           "extends", "implements", "throws", "async", "static", "fallthrough", "range", "chan", "map", "mut", "ref", "move",
           "unsafe", "pub", "crate", "impl", "dyn", "enum", "interface", "type", "package", "namespace", "instanceof", "undefined",
           "null", "nil", "true", "false", "None", "Some", "Ok", "Err", "self", "Self", "base", "nameof", "default", "checked",
           "unchecked", "stackalloc", "goto", "init", "deinit", "get", "set", "defined", "pragma", "ifdef", "ifndef", "endif"}
SEMI = {"java", "c", "cpp", "csharp", "rust", "php", "dart", "solidity", "objc", "zig", "proto"}      # `;` ends a statement
C_LIKE = {"java", "c", "cpp", "csharp", "dart", "objc"}                    # functions are written `type name(...) {`
TAIL = {"const", "noexcept", "override", "final", "volatile", "mutable", "async", "sync", "throws", "try", "&", "&&", "default",
        "pure", "virtual", "abstract", "__restrict", "restrict", "nothrow", "@", "nonisolated", "where", "external", "native"}


INSIDE = {"javascript": ("`", ("${",)), "typescript": ("`", ("${",)), "ruby": ('"`', ("#{",)), "kotlin": ('"', ("${",)), "dart": ("", ("${",)),
          "scala": ('"', ("${",)), "swift": ('"#', ("\\(",)), "php": ('"', ("{$",)), "csharp": ("$@", ("{",))}


class _Toks:
    """A file's significant tokens with brackets matched"""

    def __init__(self, text, lang):
        raw = L.scan(text, lang)
        self.text = text
        self.starts = L.line_starts(text) or [0]
        self.k, self.s, self.a, self.nl = [], [], [], []
        fresh = True
        for kind, a, b in raw:
            if kind == "NL":
                fresh = True
                continue
            if kind == "COMMENT":
                continue
            self.k.append(kind)
            self.s.append(text[a:b])
            self.a.append(a)
            self.nl.append(fresh)
            fresh = False
            if kind == "STRING" and lang in INSIDE:
                self._inside(text, a, b, lang)
        n = len(self.s)
        self.close, self.encl = {}, [-1] * n
        stack = []
        pairs = {")": "(", "]": "[", "}": "{"}
        for i in range(n):
            t = self.s[i]
            if self.k[i] == "OP" and t in pairs:
                while stack and self.s[stack[-1]] != pairs[t]:
                    stack.pop()                          # unbalanced source: drop what never closed
                if stack:
                    self.close[stack.pop()] = i
                self.encl[i] = stack[-1] if stack else -1
                continue
            self.encl[i] = stack[-1] if stack else -1
            if self.k[i] == "OP" and t in "([{" and t:
                stack.append(i)
        self.n = n
        self.opener = {c: o for o, c in self.close.items()}

    def _inside(self, text, a, b, lang, depth=0):
        """the code written inside a string (`... ${code} ...`), as tokens between brackets after the string"""
        quote, openers = INSIDE[lang]
        if quote and text[a] not in quote or b - a < 4:
            return
        i = a + 1
        while i < b:
            if text[i] == "\\" and "\\(" not in openers:
                i += 2
                continue
            o = next((x for x in openers if text.startswith(x, i)), None)
            if not o:
                i += 1
                continue
            start, (up, down) = i + len(o), ("(", ")") if o.endswith("(") else ("{", "}")
            i, level, toks = start, 1, []
            for kind, x, y in L.scan(text[start:b], lang):
                t = text[start + x:start + y]
                if kind == "OP" and t == up:
                    level += 1
                elif kind == "OP" and t == down:
                    level -= 1
                    if not level:
                        i = start + y
                        break
                if kind not in ("NL", "COMMENT"):
                    toks.append((kind, start + x, start + y))
            else:
                return                                   # it never closes: not code
            for kind, x, y in [("OP", start, start)] + toks + [("OP", i - 1, i)]:
                self.k.append(kind)
                self.s.append("(" if x == y else ")" if (x, y) == (i - 1, i) else text[x:y])
                self.a.append(x)
                self.nl.append(False)
                if kind == "STRING" and depth < 4:
                    self._inside(text, x, y, lang, depth + 1)

    def line(self, i):
        return bisect.bisect_right(self.starts, self.a[i])

    def tok(self, i):
        return self.s[i] if 0 <= i < self.n else ""

    def name(self, i):
        return 0 <= i < self.n and self.k[i] == "NAME"

    def skip(self, i):
        """past a <...> type list starting at i, or i itself"""
        if self.tok(i) != "<":
            return i
        depth, j = 0, i
        while j < self.n and j < i + 80:
            t = self.s[j]
            if t == "<":
                depth += 1
            elif t == ">":
                depth -= 1
            elif t == ">>":
                depth -= 2
            elif t in (";", "{", ")"):
                return i
            j += 1
            if depth <= 0:
                return j
        return i

    def body(self, i, semi):
        """From token i of a header: (index of its `{` or None, index of the header's last token)."""
        level = self.encl[i] if i < self.n else -1
        j = i
        while j < self.n:
            t = self.s[j]
            if self.encl[j] != level and t not in ")]}":
                j += 1
                continue
            if t == "{" and self.k[j] == "OP":
                return j, j - 1
            if t == ";" or (t in ")]}" and self.encl[j] != level and self.opener.get(j) == level):
                return None, j - 1
            if not semi and self.nl[j] and j > i and t not in ("{", "where", "extends", "with", "->", ":", "=>", ".", "&&", "||", "?", "=") \
                    and self.s[j - 1] not in (",", "(", "=", "->", "=>", ":", "&&", "||", "where", "|", "&", "+"):
                return None, j - 1
            if t in "([" and t and self.k[j] == "OP":
                j = self.close.get(j, j) + 1
                continue
            j += 1
        return None, self.n - 1

    def stop(self, i):
        """The last token of the expression starting at i: up to `;`, `,` or a closing bracket at its level, or a line
        break after a complete expression."""
        level, j = (self.encl[i] if i < self.n else -1), i
        while j < self.n:
            t = self.s[j]
            if self.k[j] == "OP":
                if t in "([{" and t:
                    j = self.close.get(j, self.n - 1) + 1
                    if j < self.n and self.nl[j] and self.tok(j) not in (".", "?.", "&&", "||", "??", "?", ":", "+", "=>"):
                        return j - 1
                    continue
                if t in (";", ",") or t in ")]}":
                    return j - 1
            if self.nl[j] and j > i and t not in (".", "?.", "&&", "||", "??", "?", ":", "+", "-", "*", "=>", "|", "&") \
                    and self.s[j - 1] not in ("=>", "=", "(", ",", "&&", "||", "?", ":", "+", "??", "return"):
                return j - 1
            j += 1
        return self.n - 1


def _indent(line):
    return len(line) - len(line.lstrip())


def _end_by_indent(lines, start):
    """Last line (1-based) of the block that the line `start` (1-based) opens, by indentation"""
    base, last = _indent(lines[start - 1]), start
    for j in range(start, len(lines)):
        ln = lines[j]
        if not ln.strip():
            continue
        if _indent(ln) > base:
            last = j + 1
            continue
        if _indent(ln) == base and re.match(r"\s*(?:end\b|\}|\)|fi\b|done\b|esac\b|\];?|else\b|rescue\b|ensure\b|elsif\b|elif\b|catch\b|"
                                            r"after\b|\{)", ln):
            last = j + 1
            if re.match(r"\s*(?:end\b|\}|\)|\];?)", ln):
                break
            continue
        break
    return last


def _generic(text, lang):
    if lang not in L.BY_KEY:
        return _lines(text, "python" if lang == "python" else lang, None)
    if lang in BRACES:
        return _braces(text, lang)
    return _lines(text, lang, L.BY_KEY[lang])


def _braces(text, lang):
    T = _Toks(text, lang)
    lines = text.split("\n")
    js, semi = lang in JS, lang in SEMI
    words = WORDS.get(lang, {})
    raw = []                                     # [name, kind, name token, first token, last token, hint of its class]
    claimed = {}                                 # `{` token -> the definition whose body it is
    bases, taken = [], set()
    kw = L.BY_KEY[lang].keywords
    control = {t for t in CONTROL if t in kw or t in HARD}

    def first_of(i):
        """the first token of the statement token i sits in (its modifiers, on the same line or above)"""
        j = i
        while j > 0 and not T.nl[j] and T.encl[j - 1] == T.encl[i] and T.s[j - 1] not in (";", "{", "}", ","):
            j -= 1
        return j

    def add(name, kind, at, first, last, hint=""):
        raw.append([name, kind, at, first, last, hint])
        taken.add(at)

    def heritage(i, j, owner):
        """the classes named after extends / implements / with / `:` / `<` / is, between tokens i and j"""
        ok, d = False, 0
        for x in range(i, j):
            t = T.s[x]
            if t in ("extends", "implements", "with", "is") or (t == ":" and T.encl[x] == T.encl[i]):
                ok = True
                continue
            if t in "(<[" and t:
                d += 1
            elif t in ")>]" and t:
                d -= 1
            if ok and T.name(x) and d <= 0 and t not in kw and T.tok(x + 1) not in (".", "::"):
                bases.append((t, x, owner))

    # 1. definitions that start with a word
    i = 0
    while i < T.n:
        t = T.s[i]
        if T.k[i] != "NAME" or t not in words or T.tok(i - 1) in (".", "->", "::", "?.", "@"):
            i += 1
            continue
        kind, j = words[t], i + 1
        if js and t == "function":
            if T.tok(j) == "*":
                j += 1
            if not T.name(j):                                            # function (...) {: named by what it is given to
                p = i - 1
                if T.tok(p) == "async":
                    p -= 1
                if T.tok(p) in ("=", ":") and T.name(p - 1):
                    o, _ = T.body(j, False)
                    if o is not None:
                        add(T.s[p - 1], "func", p - 1, first_of(p - 1), T.close.get(o, T.n - 1))
                        claimed[o] = 1
                i += 1
                continue
        if js and t in ("class", "interface", "enum", "namespace") and not T.name(j) and not (t == "class" and T.tok(i - 1) == "="):
            i += 1
            continue
        if js and t == "class" and not T.name(j):                         # X = class {...}
            if not T.name(i - 2):
                i += 1
                continue
            o, _ = T.body(j, False)
            if o is not None:
                add(T.s[i - 2], "class", i - 2, first_of(i - 2), T.close.get(o, T.n - 1))
                heritage(j, o, len(raw) - 1)
                claimed[o] = 1
            i += 1
            continue
        hint = ""
        if lang == "go" and t == "func":
            if T.tok(j) == "(":                                          # func (r *T) Name(...)
                c = T.close.get(j)
                if c is None or T.encl[i] != -1:
                    i += 1
                    continue
                inner = [T.s[x] for x in range(j + 1, c) if T.k[x] == "NAME"]
                hint = inner[1] if len(inner) > 1 else (inner[0] if inner else "")
                j = c + 1
            if not T.name(j) or T.encl[i] != -1:                          # func literals have no name
                i += 1
                continue
        if lang == "go" and t == "type":
            if T.tok(j) == "(":
                c = T.close.get(j, j)
                x = j + 1
                while x < c:
                    if T.name(x) and T.nl[x] and T.encl[x] == j:
                        o = next((y for y in range(x + 1, min(c, x + 6)) if T.s[y] == "{"), None)
                        stop = T.close.get(o, x) if o is not None else T.stop(x + 1)
                        add(T.s[x], "class" if T.tok(x + 1) in ("struct", "interface") else "type", x, x, stop)
                        if o is not None:
                            claimed[o] = 1
                        x = stop + 1
                        continue
                    x += 1
                i = j + 1
                continue
            if not T.name(j) or T.encl[i] != -1:
                i += 1
                continue
            x = T.skip(j + 1)
            o = x + 1 if T.tok(x) in ("struct", "interface") and T.tok(x + 1) == "{" else None
            add(T.s[j], "class" if o is not None else "type", j, first_of(i), T.close.get(o, j) if o is not None else T.stop(x))
            if o is not None:
                claimed[o] = 1
            i = j + 1
            continue
        if lang == "rust":
            if t == "impl":
                x = T.skip(j)
                o, last = T.body(x, True)
                if o is None:
                    i += 1
                    continue
                head = list(range(x, o))
                if any(T.s[y] == "for" and T.encl[y] == T.encl[i] for y in head):
                    f = next(y for y in head if T.s[y] == "for" and T.encl[y] == T.encl[i])
                    trait = [y for y in range(x, f) if T.name(y) and T.tok(y + 1) not in ("::",)]
                    target = [y for y in range(f + 1, o) if T.name(y) and T.tok(y + 1) not in ("::",) and T.s[y] not in ("mut", "dyn")]
                else:
                    trait, target = [], [y for y in head if T.name(y) and T.tok(y + 1) != "::" and T.s[y] not in ("mut", "dyn")]
                if target:
                    add(T.s[target[0]], "impl", target[0], i, T.close.get(o, T.n - 1))
                    claimed[o] = 1
                    if trait:
                        bases.append((T.s[trait[0]], trait[0], len(raw) - 1))
                i = o + 1
                continue
            if t == "macro_rules":
                if T.tok(j) == "!" and T.name(j + 1):
                    o, _ = T.body(j + 1, True)
                    add(T.s[j + 1], "macro", j + 1, i, T.close.get(o, j + 1) if o is not None else j + 1)
                    if o is not None:
                        claimed[o] = 1
                i += 1
                continue
            if t in ("const", "static"):
                while T.tok(j) in ("mut", "ref"):
                    j += 1
                if T.name(j) and CONST.match(T.s[j]) and T.tok(j + 1) == ":" and (T.encl[i] == -1 or T.tok(T.encl[i]) == "{"):
                    add(T.s[j], "const", j, first_of(i), T.stop(j + 2))
                i += 1
                continue
            if t == "mod" and T.tok(j + 1) == ";":
                i += 1
                continue
        if lang == "kotlin" and t == "fun":
            j = T.skip(j)
            while T.name(j) and T.tok(T.skip(j + 1)) == "." and T.name(T.skip(j + 1) + 1):   # fun Type.name(
                hint = T.s[j]
                j = T.skip(j + 1) + 1
        if lang == "kotlin" and t == "class" and T.tok(i - 1) in ("enum", "annotation"):
            pass
        if lang in ("cpp", "c", "objc") and t in ("class", "struct") and T.tok(i - 1) == "enum":
            i += 1
            continue
        if lang in ("cpp", "c", "objc") and t == "enum" and T.tok(j) in ("class", "struct"):
            j += 1
        if lang == "csharp" and t == "record" and T.tok(j) in ("struct", "class"):
            j += 1
        if lang in ("csharp", "cpp") and t == "namespace":
            while T.name(j) and T.tok(j + 1) in (".", "::") and T.name(j + 2):
                j += 2
        if lang == "java" and T.tok(i - 1) == "@" and t == "interface":
            pass
        if lang == "swift" and t in ("class",) and T.tok(j) in ("func", "var", "let", "subscript"):
            i += 1
            continue
        if lang == "swift" and t in ("func",) and T.k[j:j + 1] == ["OP"]:
            i += 1
            continue
        while lang in ("cpp", "c", "objc", "csharp", "java") and T.tok(j) in ("__attribute__", "alignas", "[") and T.tok(j):
            x = j + 1 if T.tok(j) != "[" else j
            c = T.close.get(x)
            if c is None:
                break
            j = c + 1
        if not T.name(j) or (T.s[j] in kw and T.s[j] not in ("get", "set", "of", "from", "type", "is", "as", "async", "init", "default",
                                                             "require", "any", "range", "iota", "error", "echo", "list", "value")):
            i += 1
            continue
        if t in ("namespace", "module") and js and T.tok(j + 1) not in ("{", "."):
            i += 1
            continue
        at = j
        x = T.skip(j + 1)
        o, last = T.body(x, semi)
        if lang in ("c", "cpp", "objc") and kind in ("class", "type"):      # `struct x y;`, `struct x *f(...) {` are not definitions
            between = [T.s[y] for y in range(x, o)] if o is not None else None
            if o is None or (between and between[0] not in (":", "final")) or "(" in (between or []):
                i += 1
                continue
        if kind == "func" and o is None and lang in ("rust", "java", "swift", "solidity", "dart", "go", "php", "proto", "zig"):
            if lang not in ("proto",) and T.tok(last + 1) == ";" or lang in ("swift", "go"):
                i = j + 1                                                   # a declaration without a body
                continue
        if o is not None and lang in ("kotlin", "scala", "swift") and any(
                T.s[y] == "=" and T.encl[y] == T.encl[i] for y in range(x, o)) and kind == "func":
            eq = next(y for y in range(x, o) if T.s[y] == "=" and T.encl[y] == T.encl[i])
            if not (T.nl[o] or o == eq + 1):
                last, o = T.stop(eq + 1), None                              # fun f() = expression { ... }
        end = T.close.get(o, T.n - 1) if o is not None else last
        add(T.s[at], kind, at, first_of(i), end, hint)
        if o is not None:
            claimed[o] = 1
        if kind in ("class", "type", "impl"):
            heritage(x, o if o is not None else last + 1, len(raw) - 1)
        i = at + 1

    # 2. arrow functions with a name (JavaScript, TypeScript)
    if js:
        for j in range(T.n):
            if T.s[j] != "=>" or T.k[j] != "OP":
                continue
            p = j - 1
            if T.tok(p) != ")" and T.name(p) and T.tok(p - 1) in ("=", ":", "async"):
                start = p                                                   # x => ...
            else:
                q = p                                                       # (a, b): Type => ...
                while q >= 0 and T.tok(q) != ")" and q > j - 24 and T.s[q] not in (";", "{", "}", "="):
                    q -= 1
                if T.tok(q) != ")" or q not in T.opener:
                    continue
                start = T.opener[q]
                if start > 0 and T.tok(start - 1) == ">":                   # <T>(x) => ...
                    back = start - 1
                    while back > 0 and back > start - 20 and T.s[back] != "<":
                        back -= 1
                    start = back
            b = start - 1
            if T.tok(b) == "async":
                b -= 1
            if T.tok(b) in ("(", ",") and T.tok(b - 1) in ("memo", "forwardRef", "useCallback", "useMemo", "observer"):
                b -= 2 if T.tok(b) == "(" else 1
                while b > 0 and T.s[b] not in ("=", ";", "{", "}"):
                    b -= 1
            name = None
            if T.tok(b) == "=":
                y = b - 1
                dotted = y
                while T.tok(dotted - 1) == "." and T.name(dotted - 2):
                    dotted -= 2
                if T.name(y) and T.tok(dotted - 1) == ":":                  # const f: React.FC = (...) =>
                    y = -1
                if T.name(y) and T.tok(y - 1) in ("const", "let", "var", ".", "static", "readonly", "private", "public", "protected", "#") \
                        or (T.name(y) and T.nl[y]):
                    name = y
                else:                                                       # const f: Type = (...) =>
                    z = b - 1
                    while z > 0 and z > b - 40 and T.s[z] not in (";", "{", "}", "const", "let", "var"):
                        z -= 1
                    if T.s[z] in ("const", "let", "var") and T.name(z + 1):
                        name = z + 1
            elif T.tok(b) == ":" and T.name(b - 1) and T.encl[b] >= 0 and T.tok(T.encl[b]) == "{":
                name = b - 1
            if name is None or name in taken or T.s[name] in control:
                continue
            if T.tok(j + 1) == "{":
                end = T.close.get(j + 1, T.n - 1)
                claimed[j + 1] = 1
            else:
                end = T.stop(j + 1)
            if T.tok(b) == ":" and T.line(end) - T.line(name) < 3:
                continue                                                    # a short handler in an object: not worth a name
            add(T.s[name], "func", name, first_of(name), end)

    # 3. functions written `type name(...) {`, and JavaScript methods
    if js or lang in C_LIKE:
        for o in range(T.n):
            if T.s[o] != "{" or T.k[o] != "OP" or o in claimed or o not in T.close:
                continue
            j = o - 1
            level = T.encl[o]
            s = j
            while s >= 0 and s > o - 220 and T.encl[s] >= level and not (T.encl[s] == level and (
                    T.s[s] in (";", "{", "}") or (js and T.s[s] == ","))):
                s -= 1
            s += 1
            head = [x for x in range(s, o) if T.encl[x] == level]
            if not head:
                continue
            if lang == "cpp" or lang == "objc":                              # cut a constructor's initialisers
                for x in head:
                    if T.s[x] == ":" and x - 1 in T.opener:
                        j = x - 1
                        break
            while j > s and T.s[j] != ")" and j > o - 40:                    # back over const, throws X, -> T, : T
                j -= 1
            if T.tok(j) != ")" or j not in T.opener:
                continue
            p = T.opener[j]
            at = p - 1
            if js and T.tok(at) == ">":
                while at > s and T.s[at] != "<":
                    at -= 1
                at -= 1
            if lang == "objc" and T.tok(s) in ("-", "+") and T.tok(s + 1) == "(":
                c = T.close.get(s + 1)
                if c and T.name(c + 1):
                    add(T.s[c + 1], "func", c + 1, s, T.close[o])
                    claimed[o] = 1
                continue
            if not T.name(at) or T.s[at] in control or T.encl[at] != level or at in taken:
                continue
            before = T.tok(at - 1) if at > s else ""
            if before in (".", "->", "=", "new", "return", ",", "(", "!", "&&", "||", "?", "throw", "+", "-", "await", "case", "=>"):
                continue
            name, hint = T.s[at], ""
            if js:
                inside = level >= 0 and T.tok(level) == "{"
                if not inside or (before and before not in ("{", "}", ";", ",", "*", "#", "async", "static", "get", "set", "public", "private",
                                                           "protected", "readonly", "override", "abstract") and not T.nl[at]):
                    continue
                if at > s and before not in ("async", "static", "get", "set", "public", "private", "protected", "readonly", "override",
                                             "abstract", "*", "#", "") and not T.nl[at]:
                    continue
            else:
                q = at
                while T.tok(q - 1) in ("::",) and T.name(q - 2):
                    hint = hint or T.s[q - 2]
                    q -= 2
                if T.tok(q - 1) == "~":
                    q -= 1
                if q <= s:                                                  # no type before the name: a constructor or a macro
                    home = T.tok(level - 1) if level >= 0 else ""
                    cls = next((r for r in raw if r[1] in ("class", "type") and r[3] <= o <= r[4] and r[0] == name), None)
                    if not (hint or cls or name.startswith("TEST") or (home and home == name)):
                        continue
                    if name.startswith("TEST") and not cls:
                        inner = [T.s[x] for x in range(p + 1, j) if T.k[x] == "NAME"]
                        name = ".".join(inner[:2]) or name
            first = s if T.encl[s] == level else at
            add(name, "func", at, first, T.close[o], hint)
            claimed[o] = 1
        if lang in ("c", "cpp", "objc"):                                    # #define NAME
            for i in range(T.n - 2):
                if T.s[i] == "#" and T.nl[i] and T.s[i + 1] == "define" and T.name(i + 2) and len(T.s[i + 2]) > 2:
                    line = T.line(i)
                    end = line
                    while end <= len(lines) and lines[end - 1].rstrip().endswith("\\"):
                        end += 1
                    e = i + 2
                    while e + 1 < T.n and T.line(e + 1) <= end:
                        e += 1
                    if not re.fullmatch(r"_?[A-Z0-9_]+_H_?_?", T.s[i + 2]):
                        add(T.s[i + 2], "macro" if T.tok(i + 3) == "(" else "const", i + 2, i, e)
    if js:                                                                  # type X = ..., UPPER constants
        for i in range(T.n - 2):
            if T.s[i] == "type" and T.name(i + 1) and T.nl[i] or (T.s[i] == "type" and T.tok(i - 1) == "export"):
                x = T.skip(i + 2)
                if T.name(i + 1) and T.tok(x) == "=" and i + 1 not in taken:
                    add(T.s[i + 1], "type", i + 1, first_of(i), T.stop(x + 1))
            if T.s[i] in ("const", "let", "var") and T.encl[i] == -1 and T.name(i + 1) and CONST.match(T.s[i + 1]) \
                    and i + 1 not in taken:
                eq = i + 2
                while eq < T.n and eq < i + 14 and T.s[eq] not in ("=", ";"):
                    eq += 1
                if T.tok(eq) == "=":
                    add(T.s[i + 1], "const", i + 1, first_of(i), T.stop(eq + 1))
    if lang in ("java", "csharp", "go", "kotlin", "swift", "dart", "php", "cpp", "c"):
        for i in range(T.n - 1):                                            # UPPER constants with a value
            if T.k[i] == "NAME" and T.s[i + 1] == "=" and CONST.match(T.s[i]) and i not in taken and i > 0:
                lvl = T.encl[i]
                if (T.name(i - 1) or T.s[i - 1] in (":", ">", "]", "*", "(")) and (lvl == -1 or T.tok(lvl) in ("{", "(")):
                    f = first_of(i)
                    if any(T.s[x] in ("const", "final", "static", "val", "let", "constexpr", "define") for x in range(f, i)) or (
                            lang == "go" and T.nl[i]):
                        add(T.s[i], "const", i, f, T.stop(i + 2))

    # 4. nesting: which definition sits in which, and their quals
    order = sorted(range(len(raw)), key=lambda r: (T.a[raw[r][3]] if raw[r][3] < T.n else 0, -raw[r][4]))
    parent, stack = {}, []
    for r in order:
        first, last = raw[r][3], raw[r][4]
        while stack and raw[stack[-1]][4] < first:
            stack.pop()
        parent[r] = stack[-1] if stack and last <= raw[stack[-1]][4] else -1
        stack.append(r)
    for r in order:                                                         # an impl / extension block is not itself a definition
        pass
    index, defs, spans = {}, [], []

    def up(r):
        """the nearest enclosing real definition of raw r, and the class names on the way"""
        names, q = [], parent.get(r, -1)
        while q >= 0 and raw[q][1] == "impl":
            names.append(raw[q][0])
            q = parent.get(q, -1)
        return q, names

    for r in order:
        name, kind, at, first, last, hint = raw[r]
        if kind == "impl":
            continue
        q, names = up(r)
        par = index.get(q, -1)
        prefix = defs[par].qual if par >= 0 else ""
        path = [x for x in [prefix] + names[::-1] + ([hint] if hint else []) if x]
        member = bool(names) or bool(hint) or (par >= 0 and defs[par].kind in ("class", "type"))
        if kind == "func" and member:
            kind = "method"
        line = T.line(at)
        start, end = T.line(first), T.line(min(last, T.n - 1)) if T.n else line
        index[r] = len(defs)
        spans.append((first, last))
        defs.append(Def(name, kind, ".".join(path + [name]), par, line, start, max(end, line), clip(_sig(T, lines, line)), _doc(lines, start)))
    owners = _owners(spans, T.n)

    # 5. calls
    vartype = _types(T, lang, kw)
    calls, seen = [], set()
    for x in range(T.n):
        if T.k[x] != "NAME" or x in taken:
            continue
        t, nxt, prv = T.s[x], T.tok(x + 1), T.tok(x - 1)
        how = None
        if prv == "new" and t not in kw:
            y = x
            while T.tok(y + 1) in (".", "::") and T.name(y + 2):
                y += 2
            if y != x:
                continue
            how = "new"
        elif nxt == "(" or (nxt == "!" and lang == "rust" and T.tok(x + 2) in ("(", "[", "{")):
            how = "call"
        elif nxt == "::" and T.tok(x + 2) == "<" and T.tok(T.skip(x + 2)) == "(":
            how = "call"
        elif nxt == "<" and js and T.tok(T.skip(x + 1)) == "(":
            how = "call"
        elif nxt == "<" and lang in ("cpp", "csharp", "java", "kotlin", "swift", "dart") and T.tok(T.skip(x + 1)) == "(":
            how = "call"
        elif nxt == "{" and lang in ("kotlin", "swift") and x not in taken and prv not in ("class", "struct", "enum", "interface",
                                                                                            "object", "extension", "protocol", ":") \
                and not T.nl[x] is None and t[:1].islower() and t not in kw:
            how = "call"
        elif prv == "<" and js and t[:1].isupper() and T.tok(x - 2) not in (")", "]") and not T.name(x - 2):
            how = "new"                                                    # a JSX tag
        elif prv == "@" and t not in kw:
            how = "ref"
        elif nxt == "{" and lang in ("go", "rust") and t[:1].isupper() and prv not in ("struct", "enum", "trait", "impl", "for", "interface",
                                                                                         "union", "mod", "->", ":", ")") and not T.nl[x]:
            how = "new"
        if how is None or (t in control and (prv not in (".", "->", "?.", "::") or t in kw)) or (t in kw and prv not in (".", "?.") and t not in ("get", "set", "require", "default", "of", "from", "type", "any", "value",
                                                                 "list", "echo", "init", "error", "catch", "delete", "match", "is", "with")):
            continue
        if how == "call" and t in ("get", "set", "of", "from", "default", "catch", "delete", "match", "is", "with", "type", "any") and prv not in (
                ".", "->", "::", "?."):
            continue
        recv = ""
        if prv in (".", "->", "::", "?.", "!."):
            y = x - 2
            if T.name(y):
                recv = T.s[y]
                while T.tok(y - 1) in (".", "::", "->", "?.") and T.name(y - 2):
                    y -= 2
                    recv = T.s[y] + "." + recv
            elif T.tok(y) == ")" and y in T.opener and T.name(T.opener[y] - 1):
                inner = T.opener[y] - 1
                recv = "?" + ("" if T.tok(inner - 1) != "new" else T.s[inner])
            else:
                recv = "?"
        rtype = ""
        if recv.startswith("?") and len(recv) > 1:
            recv, rtype = "?", recv[1:]
        elif recv:
            rtype = vartype.get(recv.split(".")[-1], "")
        own = owners(x)
        key = (t, recv, own, how, T.line(x))
        if key in seen:
            continue
        seen.add(key)
        calls.append(Call(t, recv, rtype, T.line(x), own, how))
    for name, x, r in bases:
        calls.append(Call(name, "", "", T.line(x), index.get(r, -1), "base"))
    # references: a name this file defines at its top level or imports, used as a value
    imports = _imports(text, lang)
    known = {d.name for d in defs if d.parent < 0 and d.kind in ("func", "class", "type", "macro", "const") and len(d.name) > 2}
    known |= {m.alias for m in imports if m.alias and m.alias != "*"}
    used = {(c.name, c.owner) for c in calls}
    skip = set(taken)
    for x in range(T.n):                                                    # what an import statement names is not yet a use of it
        if T.nl[x] and T.k[x] == "NAME" and (T.s[x] in ("import", "use", "using") or T.s[x] in ("export", "pub") and T.tok(x + 1) in ("{", "*", "use")):
            y = x
            while y + 1 < T.n and T.tok(y) != ";" and not (y > x + 1 and T.nl[y + 1] and T.encl[y + 1] == T.encl[x]):
                y += 1
            if not (T.s[x] == "using" and any(T.s[z] == "=" for z in range(x, y))):
                skip.update(range(x, y + 1))
    methods = {d.name for d in defs if d.kind == "method"}
    for x in range(2, T.n):                                                  # this.save handed over as a value
        if T.k[x] == "NAME" and T.s[x] in methods and T.s[x - 1] in (".", "->", "::") and T.s[x - 2] in ("this", "self", "$this", "Self") \
                and T.tok(x + 1) not in ("(", "=", "<", "!") and (T.s[x], owners(x)) not in used:
            used.add((T.s[x], owners(x)))
            calls.append(Call(T.s[x], T.s[x - 2].lstrip("$"), "", T.line(x), owners(x), "ref"))
    for x in range(T.n):
        if T.k[x] == "NAME" and T.s[x] in known and x not in skip and T.tok(x - 1) not in (".", "->", "?.", "import"):
            own = owners(x)
            if (T.s[x], own) not in used:
                used.add((T.s[x], own))
                calls.append(Call(T.s[x], "", "", T.line(x), own, "ref"))
    return dict(defs=defs, calls=calls, imports=imports)


def _owners(spans, n):
    """token index -> index of the innermost definition whose tokens hold it"""
    events = sorted(range(len(spans)), key=lambda d: (spans[d][0], -spans[d][1]))
    at = [-1] * (n + 1)
    for d in events:                                # outer first, so inner definitions overwrite
        a, b = spans[d]
        for x in range(max(0, a), min(n, b + 1)):
            at[x] = d
    return lambda x: at[x] if 0 <= x < n else -1


def _sig(T, lines, line):
    out = lines[line - 1].strip() if 0 < line <= len(lines) else ""
    i = line
    while i < len(lines) and i < line + 6 and len(out) < SIG and out.count("(") > out.count(")"):
        out += " " + lines[i].strip()
        i += 1
    return re.sub(r"\s*\{\s*(?:.*)$", "", out) if not out.startswith("{") else out


def _doc(lines, start):
    """The first words of the comment directly above line `start`"""
    i = start - 2
    got = []
    while i >= 0 and i > start - 14:
        s = lines[i].strip()
        if not s or not re.match(r"//|/\*|\*|#(?!!|include|define|if|endif|pragma|\[)|--|;;", s):
            break
        got.append(s)
        i -= 1
    for s in reversed(got):
        s = re.sub(r"^(?:/\*\*?|\*+/?|///?!?|#+|--+|;+)\s?", "", s)
        s = re.sub(r"\s*\*/$", "", s).strip()
        if len(s) > 3 and re.search(r"[A-Za-z]{3}", s) and not s.startswith("@") and not re.match(r"[-=*~#]{4,}", s):
            return clip(s, 120)
    return ""


TYPE_WORD = re.compile(r"^[A-Z][A-Za-z0-9_]*[a-z][A-Za-z0-9_]*$|^[A-Z]$")


def _types(T, lang, kw):
    """variable -> class, when the file itself says it and says only one"""
    found = {}

    def put(var, cls):
        if var and TYPE_WORD.match(cls) and cls not in kw:
            found.setdefault(var, set()).add(cls)
    for x in range(1, T.n - 1):
        t = T.s[x]
        if t == "new" and T.name(x + 1) and T.tok(x - 1) == "=" and T.name(x - 2):
            put(T.s[x - 2], T.s[x + 1])
        elif t == ":" and T.name(x - 1) and T.name(x + 1) and lang in ("typescript", "kotlin", "swift", "rust", "scala", "markup"):
            put(T.s[x - 1], T.s[x + 1])
        elif t == ":" and lang == "rust" and T.name(x - 1) and T.tok(x + 1) == "&":
            y = x + 2 + (T.tok(x + 2) == "mut")
            if T.name(y):
                put(T.s[x - 1], T.s[y])
        elif t in ("=", ":=") and T.name(x - 1) and lang in ("go", "rust", "kotlin", "swift", "dart", "scala"):
            y = x + 1 + (T.tok(x + 1) == "&")
            if T.name(y) and T.tok(y + 1) in ("{", "(", "::"):
                put(T.s[x - 1], T.s[y])
        elif T.k[x] == "NAME" and T.name(x + 1) and TYPE_WORD.match(t) and T.tok(x + 2) in ("=", ";", ",", ")", ":") \
                and lang in ("java", "csharp", "cpp", "c", "dart", "php", "objc", "solidity") and T.tok(x - 1) not in (".", "new", "class"):
            put(T.s[x + 1], t)
        elif lang in ("cpp", "c", "objc") and T.k[x] == "NAME" and TYPE_WORD.match(t) and T.tok(x + 1) in ("*", "&") and T.name(x + 2) \
                and T.tok(x + 3) in ("=", ";", ",", ")"):
            put(T.s[x + 2], t)
        elif lang == "go" and T.k[x] == "NAME" and T.encl[x] >= 0 and T.tok(T.encl[x]) == "(":
            y = x + 1 + (T.tok(x + 1) == "*")
            if T.name(y) and T.tok(y + 1) == "." and T.name(y + 2):
                y += 2
            if T.name(y) and y > x and T.tok(y + 1) in (",", ")") and T.tok(x - 1) in ("(", ","):
                put(t, T.s[y])
        elif lang == "php" and T.k[x] == "NAME" and t.startswith("$") and T.name(x - 1):
            put(t, T.s[x - 1])
    return {v: next(iter(c)) for v, c in found.items() if len(c) == 1}


# ---- imports --------------------------------------------------------------------------------------------------------

def _line_of(text):
    starts = L.line_starts(text) or [0]
    return lambda off: bisect.bisect_right(starts, off)


JS_FROM = re.compile(r"(?:^|[;\n])\s*(?:import|export)\s+(?P<what>[^'\";]*?)\s*from\s*['\"](?P<t>[^'\"\n]+)['\"]")
JS_BARE = re.compile(r"(?:^|[;\n])\s*import\s*['\"](?P<t>[^'\"\n]+)['\"]")
JS_CALL = re.compile(r"(?:(?:const|let|var)\s+(?P<what>[\w$]+|\{[^}]*\})\s*=\s*(?:await\s+)?)?\b(?:require|import)\(\s*['\"](?P<t>[^'\"\n]+)['\"]\s*\)")


def _imports(text, lang):
    out, at = [], _line_of(text)

    def put(target, name, alias, off):
        target = (target or "").strip()
        if target:
            out.append(Import(target, name, alias, at(off)))

    def names(what, target, off):
        what = (what or "").strip()
        what = re.sub(r"^type\s+", "", what)
        m = re.search(r"\{([^}]*)\}", what)
        if m:
            for part in m.group(1).split(","):
                p = re.split(r"\s+as\s+|:", part.strip())
                if p and p[0].strip():
                    n = re.sub(r"^type\s+", "", p[0].strip())
                    put(target, n, p[-1].strip(), off)
            what = (what[:m.start()] + what[m.end():]).strip(" ,")
        s = re.search(r"\*\s+as\s+([\w$]+)", what)
        if s:
            put(target, "", s.group(1), off)
            what = what.replace(s.group(0), "").strip(" ,")
        if what == "*":
            put(target, "*", "*", off)
        elif re.fullmatch(r"[\w$]+", what):
            put(target, "default", what, off)
        elif not m and not s:
            put(target, "", "", off)

    if lang in JS:
        for m in JS_FROM.finditer(text):
            names(m.group("what"), m.group("t"), m.start("t"))
        for m in JS_BARE.finditer(text):
            put(m.group("t"), "", "", m.start("t"))
        for m in JS_CALL.finditer(text):
            names(m.group("what"), m.group("t"), m.start("t"))
    elif lang == "go":
        for m in re.finditer(r"(?m)^import\s+(?:([\w.]+)\s+)?\"([^\"\n]+)\"", text):
            put(m.group(2), "", m.group(1) or m.group(2).rsplit("/", 1)[-1], m.start(2))
        for b in re.finditer(r"(?m)^import\s*\(([^)]*)\)", text):
            for m in re.finditer(r"(?:([\w.]+)\s+)?\"([^\"\n]+)\"", b.group(1)):
                put(m.group(2), "", m.group(1) or m.group(2).rsplit("/", 1)[-1], b.start(1) + m.start(2))
    elif lang == "rust":
        for m in re.finditer(r"(?m)^\s*(?:pub(?:\([^)]*\))?\s+)?use\s+([^;]+);", text):
            for path in _rust_paths(re.sub(r"\s+", " ", m.group(1))):
                path, _, alias = path.partition(" as ")
                base, _, last = path.strip().rpartition("::")
                put(base or last, last if base else "", (alias or last).strip(), m.start(1))
        for m in re.finditer(r"(?m)^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+(\w+)\s*;", text):
            put("self::" + m.group(1), "", m.group(1), m.start(1))
    elif lang in ("java", "kotlin", "scala"):
        for m in re.finditer(r"(?m)^\s*import\s+(?:static\s+)?([\w.]+)(?:\.(?:\*|_|\{([^}]*)\}))?(?:\s+as\s+(\w+))?", text):
            base = m.group(1)
            if m.group(2):
                for p in m.group(2).split(","):
                    n = re.split(r"\s+as\s+|=>", p.strip())
                    put(base + "." + n[0].strip(), n[0].strip(), n[-1].strip(), m.start(1))
            else:
                last = base.rsplit(".", 1)[-1]
                put(base, last, m.group(3) or last, m.start(1))
    elif lang == "csharp":
        for m in re.finditer(r"(?m)^\s*(?:global\s+)?using\s+(?:static\s+)?(?:(\w+)\s*=\s*)?([\w.]+)\s*;", text):
            put(m.group(2), "", m.group(1) or m.group(2).rsplit(".", 1)[-1], m.start(2))
    elif lang in ("c", "cpp", "objc"):
        for m in re.finditer(r"(?m)^[ \t]*#[ \t]*(?:include|import)[ \t]*([\"<])([^\">\n]+)[\">]", text):
            put(m.group(2), "", "", m.start(2))
    elif lang == "swift":
        for m in re.finditer(r"(?m)^\s*import\s+(?:class\s+|struct\s+|func\s+)?([\w.]+)", text):
            put(m.group(1), "", m.group(1).rsplit(".", 1)[-1], m.start(1))
    elif lang in ("dart", "proto", "css"):
        for m in re.finditer(r"(?m)^\s*(?:import|export|part|@import|@use|@forward)\s+(?:public\s+|weak\s+)?(?:url\()?['\"]([^'\"\n]+)['\"](?:\s+as\s+(\w+))?", text):
            put(m.group(1), "", m.group(2) or "", m.start(1))
    elif lang == "solidity":
        for m in re.finditer(r"(?m)^\s*import\s+(?:(\{[^}]*\}|\*\s+as\s+\w+)\s+from\s+)?['\"]([^'\"\n]+)['\"]", text):
            names(m.group(1) or "", m.group(2), m.start(2))
    elif lang == "php":
        for m in re.finditer(r"(?m)^\s*use\s+(?:function\s+|const\s+)?([\w\\]+)(?:\s+as\s+(\w+))?\s*;", text):
            last = m.group(1).rsplit("\\", 1)[-1]
            put(m.group(1), last, m.group(2) or last, m.start(1))
        for m in re.finditer(r"\b(?:require|include)(?:_once)?\s*\(?\s*(?:__DIR__\s*\.\s*)?['\"]([^'\"\n]+)['\"]", text):
            put(m.group(1), "", "", m.start(1))
    elif lang == "ruby":
        for m in re.finditer(r"(?m)^\s*(require_relative|require|load|autoload\s+:\w+,)\s*\(?['\"]([^'\"\n]+)['\"]", text):
            put(("./" if m.group(1) == "require_relative" else "") + m.group(2), "", "", m.start(2))
    elif lang == "shell":
        for m in re.finditer(r"(?m)(?:^|[;&|])\s*(?:source|\.)\s+[\"']?(?:\$\{?\w+\}?/|\$\([^)]*\)/)*([\w./-]+)[\"']?", text):
            put("./" + m.group(1).lstrip("/"), "", "", m.start(1))
    elif lang == "powershell":
        for m in re.finditer(r"(?mi)^\s*(?:\.\s+|Import-Module\s+)[\"']?([^\"'\n;|]+\.psm?1)", text):
            put("./" + m.group(1).replace("\\", "/").replace("$PSScriptRoot/", ""), "", "", m.start(1))
    elif lang == "perl":
        for m in re.finditer(r"(?m)^\s*(?:use|require)\s+([A-Z][\w:]*)", text):
            put(m.group(1), "", m.group(1).rsplit("::", 1)[-1], m.start(1))
    elif lang == "r":
        for m in re.finditer(r"(?m)\bsource\(\s*['\"]([^'\"\n]+)['\"]", text):
            put(m.group(1), "", "", m.start(1))
    elif lang == "julia":
        for m in re.finditer(r"(?m)\binclude\(\s*\"([^\"\n]+)\"", text):
            put("./" + m.group(1), "", "", m.start(1))
        for m in re.finditer(r"(?m)^\s*(?:using|import)\s+([.\w]+)", text):
            put(m.group(1), "", m.group(1).rsplit(".", 1)[-1], m.start(1))
    elif lang == "elixir":
        for m in re.finditer(r"(?m)^\s*(?:alias|import|use|require)\s+([A-Z][\w.]*)(?:\.\{([^}]*)\})?(?:,\s*as:\s*(\w+))?", text):
            for n in ([x.strip() for x in m.group(2).split(",")] if m.group(2) else [""]):
                full = m.group(1) + ("." + n if n else "")
                last = full.rsplit(".", 1)[-1]
                put(full, last, m.group(3) or last, m.start(1))
    elif lang == "nim":
        for m in re.finditer(r"(?m)^\s*(?:import|include|from)\s+([\w/., ]+?)(?:\s+import\b.*)?$", text):
            for n in m.group(1).split(","):
                put(n.strip(), "", n.strip().rsplit("/", 1)[-1], m.start(1))
    elif lang == "lua":
        for m in re.finditer(r"(?:local\s+(\w+)\s*=\s*)?\brequire\s*\(?\s*['\"]([^'\"\n]+)['\"]", text):
            put(m.group(2), "", m.group(1) or m.group(2).rsplit(".", 1)[-1], m.start(2))
    elif lang == "haskell":
        for m in re.finditer(r"(?m)^import\s+(?:qualified\s+)?([\w.]+)(?:\s+qualified)?(?:\s+as\s+(\w+))?", text):
            put(m.group(1), "", m.group(2) or m.group(1), m.start(1))
    elif lang == "zig":
        for m in re.finditer(r"(?:const\s+(\w+)\s*=\s*)?@import\(\"([^\"\n]+)\"\)", text):
            put(m.group(2), "", m.group(1) or "", m.start(2))
    elif lang == "hcl":
        for m in re.finditer(r"(?m)^\s*source\s*=\s*\"(\.[^\"\n]+)\"", text):
            put(m.group(1), "", "", m.start(1))
    elif lang == "python":
        for m in re.finditer(r"(?m)^\s*(?:from\s+([.\w]+)\s+import\s+([^\n#]+)|import\s+([\w., ]+))", text):
            if m.group(1):
                for n in re.sub(r"[()\\]", "", m.group(2)).split(","):
                    p = n.strip().split(" as ")
                    if p[0].strip():
                        put(m.group(1), p[0].strip(), p[-1].strip(), m.start(1))
            else:
                for n in m.group(3).split(","):
                    p = n.strip().split(" as ")
                    put(p[0].strip(), "", p[-1].strip().split(".")[0], m.start(3))
    return out


def _rust_paths(spec, depth=0):
    """a::b::{c, d::{e, f as g}} -> each full path"""
    spec = spec.strip()
    m = re.match(r"^(.*?)\{(.*)\}$", spec, re.S)
    if not m or depth > 6:
        return [spec.replace(" ::", "::")]
    out, part, level = [], "", 0
    for ch in m.group(2) + ",":
        if ch == "," and level == 0:
            if part.strip():
                p = part.strip()
                if p == "self":
                    out.append(m.group(1).rstrip(":").strip())
                else:
                    out += _rust_paths(m.group(1).strip() + p, depth + 1)
            part = ""
            continue
        level += {"{": 1, "}": -1}.get(ch, 0)
        part += ch
    return out


# ---- languages whose blocks end by `end` or by indentation ----------------------------------------------------------

LINE_DEFS = {
    "ruby": [(r"^\s*def\s+(?:self\.|(?P<p>[A-Z]\w*)\.)?(?P<n>[A-Za-z_]\w*[?!=]?)", "func"), (r"^\s*class\s+(?:[\w:]+::)?(?P<n>[A-Z]\w*)", "class"),
             (r"^\s*module\s+(?:[\w:]+::)?(?P<n>[A-Z]\w*)", "module"), (r"^\s*(?P<n>[A-Z][A-Z0-9_]{2,})\s*=(?!=)", "const")],
    "lua": [(r"^\s*(?:local\s+)?function\s+(?:(?P<p>[\w.]+)[.:])?(?P<n>\w+)\s*\(", "func"),
            (r"^\s*(?:local\s+)?(?:(?P<p>[\w.]+)\.)?(?P<n>\w+)\s*=\s*function\s*\(", "func")],
    "elixir": [(r"^\s*(?:def|defp|defmacro|defmacrop)\s+(?P<n>[a-z_]\w*[?!]?)", "func"), (r"^\s*(?:defmodule|defprotocol)\s+(?:[\w.]+\.)?(?P<n>[A-Z]\w*)", "class"),
               (r"^\s*defimpl\s+(?:[\w.]+\.)?(?P<n>[A-Z]\w*)", "class")],
    "julia": [(r"^\s*function\s+(?:[\w.]+\.)?(?P<n>[A-Za-z_]\w*!?)", "func"), (r"^\s*macro\s+(?P<n>\w+)", "macro"),
              (r"^\s*(?:mutable\s+)?struct\s+(?P<n>\w+)", "class"), (r"^\s*abstract\s+type\s+(?P<n>\w+)", "type"),
              (r"^\s*module\s+(?P<n>\w+)", "module"), (r"^(?P<n>[A-Za-z_]\w*!?)\([^()]*\)\s*(?:where\s+.*)?=(?!=)", "func"),
              (r"^const\s+(?P<n>\w+)\s*=", "const")],
    "nim": [(r"^\s*(?:proc|func|method|iterator|converter)\s+`?(?P<n>\w+)", "func"), (r"^\s*(?:macro|template)\s+`?(?P<n>\w+)", "macro"),
            (r"^\s+(?P<n>[A-Z]\w*)\*?\s*=\s*(?:ref\s+)?(?:object|enum|tuple)", "class")],
    "r": [(r"^\s*(?P<n>[A-Za-z.][\w.]*)\s*(?:<-|=)\s*function\b", "func")],
    "perl": [(r"^\s*sub\s+(?P<n>\w+)", "func"), (r"^\s*package\s+(?:[\w:]+::)?(?P<n>\w+)", "class")],
    "shell": [(r"^\s*(?:function\s+)?(?P<n>[A-Za-z_][\w.-]*)\s*\(\)", "func"), (r"^\s*function\s+(?P<n>[A-Za-z_][\w.-]*)", "func"),
              (r"^(?:export\s+|readonly\s+)?(?P<n>[A-Z][A-Z0-9_]{2,})=", "const")],
    "powershell": [(r"(?i)^\s*(?:function|filter)\s+(?:\w+:)?(?P<n>[A-Za-z_][\w-]*)", "func"), (r"(?i)^\s*class\s+(?P<n>\w+)", "class")],
    "haskell": [(r"^(?P<n>[a-z_][\w']*)\s*(?:,\s*[a-z_][\w']*\s*)*::", "func"), (r"^(?:data|newtype)\s+(?:[^=\n]*=>\s*)?(?P<n>[A-Z][\w']*)", "class"),
                (r"^type\s+(?:family\s+|alias\s+)?(?P<n>[A-Z][\w']*)", "type"), (r"^class\s+(?:[^=\n]*=>\s*)?(?P<n>[A-Z][\w']*)", "class")],
    "sql": [(r"(?i)^\s*create\s+(?:or\s+replace\s+)?(?:temp(?:orary)?\s+|unlogged\s+|external\s+|materialized\s+)*(?:table|view)\s+(?:if\s+not\s+exists\s+)?"
             r"(?:[\w\"`\[\]]+\.)?[\"`\[]?(?P<n>\w+)", "table"),
            (r"(?i)^\s*create\s+(?:or\s+replace\s+)?(?:function|procedure|trigger)\s+(?:if\s+not\s+exists\s+)?(?:[\w\"`\[\]]+\.)?[\"`\[]?(?P<n>\w+)", "func"),
            (r"(?i)^\s*create\s+type\s+(?:\w+\.)?[\"`]?(?P<n>\w+)", "type")],
    "hcl": [(r"^\s*(?:resource|data)\s+\"(?P<p>[\w-]+)\"\s+\"(?P<n>[\w-]+)\"", "resource"),
            (r"^\s*(?:module|variable|output|provider)\s+\"(?P<n>[\w-]+)\"", "resource")],
    "css": [(r"^\s*@mixin\s+(?P<n>[\w-]+)", "func"), (r"^\s*@keyframes\s+(?P<n>[\w-]+)", "type")],
    "python": [(r"^\s*(?:async\s+)?def\s+(?P<n>\w+)", "func"), (r"^\s*class\s+(?P<n>\w+)", "class"), (r"^(?P<n>[A-Z][A-Z0-9_]{2,})\s*=(?!=)", "const")],
}
LINE_DEFS = {k: [(re.compile(r), kind) for r, kind in v] for k, v in LINE_DEFS.items()}
END_BLOCK = {"ruby", "lua", "elixir", "julia", "nim", "r", "perl", "shell", "powershell", "python", "hcl", "css"}
ANY_CALL = re.compile(r"(?:(?P<r>[A-Za-z_@$][\w$]*(?:(?:\.|::|:|->)[A-Za-z_]\w*)*)(?P<d>\.|::|:|->))?(?P<n>[A-Za-z_][\w]*[!?]?)\s*\(")
RUBY_DOT = re.compile(r"(?P<r>[A-Za-z_@][\w]*(?:(?:\.|::)[A-Za-z_]\w*)*)(?P<d>\.|::|&\.)(?P<n>[a-z_]\w*[!?]?)")
SQL_USE = re.compile(r"(?i)\b(?:from|join|into|update|table|references|view|on)\s+(?:only\s+)?(?:[\w\"`\[\]]+\.)?[\"`\[]?(?P<n>[A-Za-z_]\w*)")
HCL_USE = re.compile(r"\b(?:(?P<r>module|var|local|data\.[\w-]+|[a-z]+_[\w-]+)\.)(?P<n>[A-Za-z_][\w-]*)")
SHELL_USE = re.compile(r"(?:^|[|;&(`{]|\$\(|\bthen\b|\bdo\b|\belse\b|\bif\b|!)\s*(?P<n>[A-Za-z_][\w.-]*)(?=\s|$|;|\))")
WORD_USE = re.compile(r"(?P<n>[A-Za-z_][\w']*)")


def _lines(text, lang, spec):
    """Definitions, calls and imports of a language read line by line (strings and comments blanked first)"""
    lines = text.split("\n")
    if spec is not None and lang not in ("sql", "hcl"):
        buf = list(text)
        for kind, a, b in L.scan(text, spec):
            if kind in ("COMMENT", "STRING"):
                for x in range(a + (kind == "STRING"), b - (kind == "STRING")):
                    if buf[x] not in "\r\n":
                        buf[x] = " "
                if kind == "COMMENT":
                    for x in range(a, min(b, a + 2)):
                        if buf[x] not in "\r\n":
                            buf[x] = " "
        code = "".join(buf).split("\n")
    elif lang in ("sql", "hcl"):
        code = [re.sub(r"--.*$" if lang == "sql" else r"(?:^|\s)(?:#|//).*$", "", ln) for ln in lines]
    else:
        code = [re.sub(r"#.*$", "", ln) for ln in lines]
    kw = spec.keywords if spec else frozenset()
    rows = []
    for i, ln in enumerate(code, 1):
        for rx, kind in LINE_DEFS.get(lang, ()):
            m = rx.match(ln)
            if m:
                end = _end_by_indent(lines, i) if (lang in END_BLOCK or lang in ("haskell", "sql")) and kind != "const" else i
                if lang == "sql":
                    while end < len(lines) and ";" not in code[end - 1]:
                        end += 1
                if lang == "haskell" and kind == "func":                     # the equations under the signature
                    while end < len(lines) and (not lines[end].strip() or re.match(re.escape(m.group("n")) + r"\b|\s", lines[end])):
                        end += 1
                rows.append([m.group("n"), kind, i, end, (m.groupdict().get("p") or "")])
                break
    if lang == "haskell":                                                   # trailing blank lines are not part of it
        for r in rows:
            while r[3] > r[2] and not lines[r[3] - 1].strip():
                r[3] -= 1
    defs, stack = [], []
    for name, kind, line, end, hint in rows:
        while stack and defs[stack[-1]].end < line:
            stack.pop()
        par = stack[-1] if stack else -1
        prefix = defs[par].qual + "." if par >= 0 else ""
        if kind == "func" and (hint or (par >= 0 and defs[par].kind in ("class", "module"))):
            kind = "method"
        defs.append(Def(name, kind, prefix + (hint + "." if hint else "") + name, par, line, line, max(line, end), clip(lines[line - 1]),
                        _doc(lines, line)))
        if kind != "const":
            stack.append(len(defs) - 1)
    own = [-1] * (len(lines) + 2)
    for d, df in enumerate(defs):
        if df.kind != "const":
            for x in range(df.start, df.end + 1):
                own[x] = d
    named = {d.name for d in defs}
    at = {(d.name, d.line) for d in defs}
    calls, seen = [], set()

    def put(name, recv, i, how="call"):
        if (name, i) in at or name in CONTROL or (name in kw and not recv) or len(name) < 2:
            return
        key = (name, recv, own[i], i)
        if key not in seen:
            seen.add(key)
            calls.append(Call(name, recv, "", i, own[i], how))
    for i, ln in enumerate(code, 1):
        if not ln.strip():
            continue
        if lang == "sql":
            for m in SQL_USE.finditer(ln):
                put(m.group("n"), "", i, "ref")
            for m in ANY_CALL.finditer(ln):
                put(m.group("n"), "", i)
        elif lang == "hcl":
            for m in HCL_USE.finditer(ln):
                put(m.group("n"), m.group("r").replace("data.", ""), i, "ref")
        elif lang == "shell":
            for m in SHELL_USE.finditer(ln):
                put(m.group("n"), "", i)
        elif lang == "css":
            for m in re.finditer(r"@include\s+(?P<n>[\w-]+)", ln):
                put(m.group("n"), "", i)
        elif lang == "haskell":
            for m in WORD_USE.finditer(ln):
                if m.group("n") in named or len(m.group("n")) > 5:
                    put(m.group("n"), "", i, "ref")
        elif lang == "powershell":
            for m in re.finditer(r"(?<![\w$.-])(?P<n>[A-Za-z_]\w*-[A-Za-z]\w*)", ln):
                put(m.group("n"), "", i)
        else:
            for m in ANY_CALL.finditer(ln):
                put(m.group("n"), m.group("r") or "", i)
            if lang in ("ruby", "elixir"):
                for m in RUBY_DOT.finditer(ln):
                    put(m.group("n"), m.group("r"), i)
                for m in re.finditer(r"(?:^\s*|[=(,]\s*)(?P<n>[a-z_]\w*[!?]?)(?=\s+[\w:@\"'\[{]|\s*$)", ln):
                    if m.group("n") in named:
                        put(m.group("n"), "", i)
            if lang == "ruby":
                m = re.match(r"^\s*class\s+[\w:]+\s*<\s*(?:[\w:]+::)?(?P<n>[A-Z]\w*)", ln)
                if m:
                    calls.append(Call(m.group("n"), "", "", i, own[i], "base"))
            if lang == "r" and "<-" in ln:
                pass
    return dict(defs=defs, calls=calls, imports=_imports(text, lang if lang != "python" else "python"))


TESTS = re.compile(r"(?:^|/)(?:tests?|testing|__tests__|specs?|e2e|testdata|fixtures?)(?:/|$)|(?:^|/)(?:test_[^/]*|conftest)\.py$|_test\.\w+$"
                   r"|\.(?:test|spec)\.\w+$|Tests?\.(?:java|kt|cs|swift|scala)$|_spec\.rb$", re.I)


def is_test(path):
    """True for a file that only holds tests, by its name and folders"""
    return bool(TESTS.search(path.replace("\\", "/")))
