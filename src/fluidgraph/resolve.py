"""resolve.py - from names to links.

A call names something; the codebase may define that name once, many times, or not at all. For every definition that
could be meant, this module writes down what the source itself says about it, as one 8-bit word, and the LINK law
(laws.py) reads the word and says how sure the link is: 2 sure, 1 likely, 0 no link. No other code decides.

The LINK word, bit 0 first:
  bits 0-1  COUNT  how many definitions share the name: 0 one, 1 two or three, 2 four to eight, 3 more
  bit  2    FILE   the definition is in the same file as the call
  bit  3    IMP    the calling file imports the definition's file, or that very name
  bit  4    DOT    the call has a receiver (x.name(), x->name(), X::name())
  bit  5    HOME   the call as written points at the definition's home: self / this inside its class or a subclass, a
                   receiver of that class, the module's own name, or a bare name that is in scope there
  bit  6    MEMB   the definition is a member of a class
  bit  7    NEAR   the two files sit in the same folder
"""

import posixpath
import re
from collections import defaultdict

from .extract import is_test
from .lvs import langs as L

FAMILY = {"typescript": "js", "javascript": "js", "markup": "js", "c": "c", "cpp": "c", "objc": "c", "java": "jvm", "kotlin": "jvm",
          "scala": "jvm"}
CALLABLE = {"func", "method", "class", "type", "macro"}
MAX_CANDIDATES = 40             # a name defined more often than this is a common word, not a link, unless scope settles it
SELF = {"self", "this", "cls", "Self", "@", "$this", "static", "super", "parent", "base", "super()", "me"}
SUPER = {"super", "parent", "base", "super()"}
BARE_MEMBERS = {"jvm", "csharp", "c", "swift", "ruby", "dart", "solidity"}     # a class calls its own methods without a receiver
NEVER_BARE = {"python", "js", "go", "rust", "php"}              # a name with no receiver never means a method
BUILTIN = {                                                     # the language's own names: a project's only where the file says so
    "python": set("""abs aiter all anext any ascii bin bool breakpoint bytearray bytes callable chr classmethod compile complex copyright
        credits delattr dict dir divmod enumerate eval exec exit filter float format frozenset getattr globals hasattr hash help hex id
        input int isinstance issubclass iter len license list locals map max memoryview min next object oct open ord pow print property
        quit range repr reversed round set setattr slice sorted staticmethod str sum super tuple type vars zip __import__
        ArithmeticError AssertionError AttributeError BaseException BaseExceptionGroup BlockingIOError BrokenPipeError BufferError
        BytesWarning ChildProcessError ConnectionAbortedError ConnectionError ConnectionRefusedError ConnectionResetError
        DeprecationWarning EOFError EncodingWarning EnvironmentError Exception ExceptionGroup FileExistsError FileNotFoundError
        FloatingPointError FutureWarning GeneratorExit IOError ImportError ImportWarning IndentationError IndexError InterruptedError
        IsADirectoryError KeyError KeyboardInterrupt LookupError MemoryError ModuleNotFoundError NameError NotADirectoryError
        NotImplementedError OSError OverflowError PendingDeprecationWarning PermissionError ProcessLookupError PythonFinalizationError
        RecursionError ReferenceError ResourceWarning RuntimeError RuntimeWarning StopAsyncIteration StopIteration SyntaxError
        SyntaxWarning SystemError SystemExit TabError TimeoutError TypeError UnboundLocalError UnicodeDecodeError UnicodeEncodeError
        UnicodeError UnicodeTranslateError UnicodeWarning UserWarning ValueError Warning ZeroDivisionError""".split()),
    "js": set("""AbortController Array ArrayBuffer BigInt Blob Boolean CustomEvent Date Error Event EventTarget File FormData Function Headers
        Image Intl Map Math Node Notification Number Object Promise Proxy Range RangeError Reflect RegExp Request Response Set String
        Symbol Text TypeError URL URLSearchParams WeakMap WeakSet WebSocket Worker alert atob btoa cancelAnimationFrame clearInterval
        clearTimeout confirm decodeURIComponent encodeURIComponent fetch isFinite isNaN parseFloat parseInt prompt queueMicrotask
        requestAnimationFrame require setInterval setTimeout structuredClone""".split()),
    "go": set("append cap clear close complex copy delete imag len make max min new panic print println real recover".split()),
}
LOOSE = {"c", "ruby", "php", "shell", "solidity", "nim", "julia", "lua", "perl", "r", "css", "proto", "hcl", "powershell", "swift"}
INDEXES = {"__init__", "index", "mod", "lib", "main", "doc"}
INDEX_OF = {".py": {"__init__"}, ".js": {"index"}, ".jsx": {"index"}, ".mjs": {"index"}, ".cjs": {"index"}, ".ts": {"index"}, ".tsx": {"index"},
            ".mts": {"index"}, ".cts": {"index"}, ".rs": {"mod", "lib", "main"}}                  # the file that stands for its folder
C_BODY = (".c", ".cc", ".cpp", ".cxx", ".m", ".mm")


def family(lang):
    return FAMILY.get(lang, lang)


def stem(path):
    head, _, tail = path.rpartition("/")
    dot = tail.find(".", 1)
    tail = tail[:dot] if dot > 0 else tail
    return (head + "/" if head else "") + tail


def index_of(path):
    """True if the file stands for its whole folder: __init__.py, index.ts, mod.rs"""
    return stem(path).rsplit("/", 1)[-1] in INDEX_OF.get(posixpath.splitext(path)[1].lower(), INDEXES)


def _snake(word):
    out = ""
    for i, ch in enumerate(word):
        if ch.isupper() and i and not word[i - 1].isupper():
            out += "_"
        out += ch.lower()
    return out


class Paths:
    """The project's files, looked up the way its languages' imports name them"""

    def __init__(self, paths, packages=None, go_modules=None):
        self.paths = paths
        self.stems = [stem(p) for p in paths]
        self.exact = {p: i for i, p in enumerate(paths)}
        self.is_index = [index_of(p) for p in paths]
        self.dir_of = [posixpath.dirname(p) for p in paths]
        self.by_stem = defaultdict(list)
        self.by_last = defaultdict(list)
        self.by_dir = defaultdict(list)
        self.dirs_by_last = defaultdict(set)
        for i, s in enumerate(self.stems):
            self.by_stem[s].append(i)
            parts = s.split("/")
            self.by_last[parts[-1]].append(i)
            if self.is_index[i] and len(parts) > 1:
                self.by_last[parts[-2]].append(i)
                self.by_stem["/".join(parts[:-1])].append(i)
            d = "/".join(parts[:-1])
            self.by_dir[d].append(i)
            if d:
                self.dirs_by_last[d.rsplit("/", 1)[-1]].add(d)
        self.packages = packages or {}                     # JavaScript package name -> folder
        self.go_modules = go_modules or {}                 # Go module path -> folder
        self.memo = {}
        self._tops = None

    def python_tops(self):
        """what an `import x` in a Python file of the project can mean that is the project's own: its outermost packages and modules"""
        if self._tops is None:
            self._tops = set()
            for i, p in enumerate(self.paths):
                if p.endswith((".py", ".pyi")):
                    d, last = self.dir_of[i], self.stems[i].rsplit("/", 1)[-1]
                    while d and (d + "/__init__") in self.by_stem:
                        d, _, last = d.rpartition("/") if "/" in d else ("", "", d)
                    self._tops.add(last)
                    self._tops.update(x for x in d.split("/") if x)      # folders without an __init__ can be packages too
        return self._tops

    def near(self, hits, frm):
        """hits ordered by how much of their path they share with the file `frm`, best only when there are many"""
        hits = sorted(set(hits))
        if len(hits) <= 1:
            return hits
        me = frm.split("/")

        def shared(i):
            n = 0
            for a, b in zip(self.paths[i].split("/"), me):
                if a != b:
                    break
                n += 1
            return n
        best = max(shared(i) for i in hits)
        return [i for i in hits if shared(i) == best][:4]

    def top(self, hits, depth, here, frm):
        """the files among `hits` whose path, `depth` parts up, leaves every package: what an absolute import can mean"""
        out = []
        for i in hits:
            parts = self._index(i).split("/")
            base = "/".join(parts[:len(parts) - depth])
            if (base + "/__init__" if base else "__init__") not in self.by_stem or self.dir_of[i] == here:
                out.append(i)
        return self.near(out, frm)

    def known(self, target, lang=""):
        """True if what is imported may be the project's own"""
        if lang == "python":
            return target.startswith(".") or target.split(".")[0] in self.python_tops()
        if lang == "rust" and target.split("::")[0] in ("crate", "self", "super"):
            return True
        parts = [p for p in re.split(r"[./\\:]+", target) if p and p not in ("self", "crate", "super", "@", "~", "src", "lib")]
        if target.startswith("."):
            return True
        return any(p in self.by_last or p in self.dirs_by_last for p in (parts[-1:] + parts[:1])) or any(
            p in self.by_last for p in (_snake(parts[-1]),) if parts)

    def suffix(self, parts, frm, need=1, nearest=True):
        """files whose path ends with these parts (extension left off)"""
        parts = [p for p in parts if p]
        if not parts or len(parts) < need:
            return []
        tail = "/".join(parts)
        hits = [i for i in self.by_last.get(parts[-1], ()) if self.stems[i] == tail or self.stems[i].endswith("/" + tail)
                or self._index(i) == tail or self._index(i).endswith("/" + tail)]
        return self.near(hits, frm) if nearest else hits

    def _index(self, i):
        s = self.stems[i]
        return s.rpartition("/")[0] if self.is_index[i] else s

    def at(self, rel):
        """files at a path relative to the project, with or without an extension"""
        rel = posixpath.normpath(rel)
        if rel.startswith(".."):
            return []
        if rel in self.exact:
            return [self.exact[rel]]
        hits = list(self.by_stem.get(rel, ()))
        if not hits and posixpath.splitext(rel)[1]:
            hits = list(self.by_stem.get(posixpath.splitext(rel)[0], ()))
        return hits[:4]

    def folder(self, rel):
        return self.by_dir.get(posixpath.normpath(rel) if rel not in ("", ".") else "", [])

    def find(self, frm, lang, target, name=""):
        """The files an import in file `frm` names: a list of file numbers (empty: outside the project)"""
        key = (posixpath.dirname(frm), lang, target, name)
        if key not in self.memo:
            self.memo[key] = self._find(frm, lang, target, name)
        return self.memo[key]

    def _find(self, frm, lang, target, name):
        here = posixpath.dirname(frm)
        fam = family(lang)
        t = target.replace("\\", "/") if lang != "php" else target.replace("\\", "/")
        if lang == "python":
            dots = len(t) - len(t.lstrip("."))
            rest = t[dots:].split(".") if t[dots:] else []
            if dots:
                base = here
                for _ in range(dots - 1):
                    base = posixpath.dirname(base)
                root = "/".join([x for x in [base] + rest if x])
                hits = (self.at(root + "/" + name) if name and name != "*" else []) or self.at(root)
                return hits or (self.at(base + "/__init__") if not rest else [])
            if name and name != "*":
                hits = self.top(self.suffix(rest + [name], frm, 1, False), len(rest) + 1, here, frm)
                if hits:
                    return hits
            return self.top(self.suffix(rest, frm, 1, False), len(rest), here, frm)
        if fam == "js":
            t = t.split("?")[0]
            if t.startswith("."):
                return self.at(posixpath.join(here, t)) or self.at(posixpath.join(here, t, "index"))
            for pre in ("@/", "~/", "#/", "$lib/"):
                if t.startswith(pre):
                    return self.suffix([p for p in posixpath.splitext(t[len(pre):])[0].split("/")], frm)
            parts = t.split("/")
            for n in (2, 1):
                pkg = "/".join(parts[:n])
                if pkg in self.packages:
                    d, sub = self.packages[pkg], parts[n:]
                    if sub:
                        return self.at(posixpath.join(d, *sub)) or self.at(posixpath.join(d, "src", *sub))
                    for x in ("src/index", "index", "lib/index", "src/main"):
                        hits = self.at(posixpath.join(d, x))
                        if hits:
                            return hits
            return []
        if lang == "go":
            for mod, d in self.go_modules.items():
                if t == mod or t.startswith(mod + "/"):
                    return self.folder(posixpath.join(d, t[len(mod):].strip("/")) if d else t[len(mod):].strip("/"))[:80]
            parts = t.split("/")
            if len(parts) >= 2:
                tail = "/".join(parts[-2:])
                for d in sorted(self.dirs_by_last.get(parts[-1], ())):
                    if d == tail or d.endswith("/" + tail):
                        return self.by_dir[d][:80]
            return []
        if fam == "jvm":
            parts = t.split(".")
            hits = self.suffix(parts, frm, 2) or self.suffix(parts[:-1], frm, 2)
            if hits:
                return hits
            tail = "/".join(parts)
            short = "/".join(parts[:-1])
            for d in sorted(self.dirs_by_last.get(parts[-1], set()) | self.dirs_by_last.get(parts[-2] if len(parts) > 1 else "", set())):
                if any(x and (d == x or d.endswith("/" + x)) for x in (tail, short)):
                    return self.by_dir[d][:80]
            return []
        if lang == "csharp":
            parts = t.split(".")
            for k in (3, 2, 1):
                tail = "/".join(parts[-k:])
                got = [i for d in sorted(self.dirs_by_last.get(parts[-1], ())) if d == tail or d.endswith("/" + tail) for i in self.by_dir[d]]
                if got:
                    return got[:80]
            return []
        if fam == "c":
            hits = self.at(posixpath.join(here, t)) or self.suffix_ext(t, frm)
            out = list(hits)
            for i in hits:                                # a header's own source file
                s = self.stems[i]
                out += [j for j in self.by_last.get(s.rsplit("/", 1)[-1], ()) if j != i and self.paths[j].endswith(C_BODY)][:3]
            return sorted(set(out))
        if lang == "rust":
            parts = [p for p in t.replace("r#", "").split("::") if p]
            base = here
            if parts and parts[0] in ("crate", "self", "super"):
                root = here
                if parts[0] == "crate":
                    root = here.split("/src")[0] + "/src" if "/src" in here else ("src" if here.startswith("src") else here)
                    rest = parts[1:]
                else:
                    rest = parts[:]
                    me = self.stems[self.exact[frm]].rsplit("/", 1)[-1] if frm in self.exact else ""
                    root = here if me in ("mod", "lib", "main") else posixpath.join(here, me)
                    while rest and rest[0] in ("self", "super"):
                        if rest[0] == "super":
                            root = posixpath.dirname(root)
                        rest = rest[1:]
                for cut in range(len(rest) + 1, -1, -1):
                    seq = (rest + ([name] if name else []))[:cut]
                    hits = self.at(posixpath.join(root, *seq)) if seq else []
                    hits = hits or (self.at(posixpath.join(base, *seq)) if seq else [])
                    if hits:
                        return hits
                return []
            return self.suffix(parts[:1] + ["src"] + parts[1:], frm, 2) or self.suffix(parts[1:], frm, 1)[:2] or (
                self.suffix([parts[0].replace("_", "-"), "src", "lib"], frm) or self.suffix([parts[0], "src", "lib"], frm) if parts else [])
        if lang == "php":
            parts = [p for p in t.split("/") if p]
            if t.endswith((".php", ".inc", ".phtml")):
                return self.at(posixpath.join(here, t.lstrip("/"))) or self.suffix_ext(t.lstrip("/"), frm)
            return self.suffix(parts[-3:], frm, 2) or self.suffix(parts[-2:], frm, 1)
        if lang == "elixir":
            parts = [_snake(p) for p in t.split(".")]
            return self.suffix(parts, frm) or self.suffix(parts[1:], frm) or self.suffix(parts[-1:], frm)
        if lang == "perl":
            return self.suffix(t.split("::"), frm)
        if lang in ("haskell", "nim", "lua", "julia"):
            t = t[2:] if t.startswith("./") else t
            parts = t.split("/") if "/" in t else t.split(".")
            if lang == "julia" and t.endswith(".jl"):
                return self.at(posixpath.join(here, t)) or self.suffix_ext(t, frm)
            return self.suffix(parts, frm) or (self.at(posixpath.join(here, *parts)) if parts else [])
        if lang == "dart" and t.startswith("package:"):
            inner = t[8:].split("/", 1)[-1]
            return self.suffix_ext("lib/" + inner, frm) or self.suffix_ext(inner, frm)
        if lang == "hcl":
            return self.folder(posixpath.join(here, t))
        if lang == "ruby" and not t.startswith("."):
            return self.suffix(t.split("/"), frm)
        return self.at(posixpath.join(here, t)) or self.suffix_ext(posixpath.normpath(t).lstrip("./"), frm)

    def suffix_ext(self, tail, frm):
        tail = posixpath.normpath(tail)
        while tail.startswith("../"):
            tail = tail[3:]
        last = stem(tail).rsplit("/", 1)[-1]
        hits = [i for i in self.by_last.get(last, ()) if self.paths[i] == tail or self.paths[i].endswith("/" + tail)
                or (not posixpath.splitext(tail)[1] and (self.stems[i] == tail or self.stems[i].endswith("/" + tail)))]
        return self.near(hits, frm)


class Resolver:
    """Every file's extraction, held together so that calls can be turned into links.

    files: [(path, lang)], in order; data: their extract() results, in the same order (None: a file left out)."""

    def __init__(self, files, data, packages=None, go_modules=None):
        self.files, self.data = files, data
        self.paths = Paths([p for p, _ in files], packages, go_modules)
        self.test = [is_test(p) for p, _ in files]
        self.defs = []                                    # (file, index in the file, Def)
        self.first = []                                   # file -> number of its first definition
        self.by_name = defaultdict(list)                  # (family, name) -> definition numbers
        self.tops = defaultdict(set)                      # name -> files that define it at their top level
        self.cls = []                                     # definition number -> the class it is a member of, or ""
        self.holders = defaultdict(set)                   # (family, member name) -> classes that define it
        for f, ((path, lang), d) in enumerate(zip(files, data)):
            self.first.append(len(self.defs))
            if not d:
                continue
            fam = family(lang)
            for i, x in enumerate(d["defs"]):
                n = len(self.defs)
                self.by_name[(fam, x.name)].append(n)
                self.defs.append((f, i, x))
                if x.parent < 0:
                    self.tops[x.name].add(f)
                self.cls.append(self.class_of(d, i) if x.kind == "method" else "")
                if self.cls[n]:
                    self.holders[(fam, x.name)].add(self.cls[n])
        self.imports = [None] * len(files)
        self._bases, self._up, self._src, self._owner, self._down, self._below, self._real = None, {}, {}, {}, None, {}, {}

    # ---- what a file imports -----------------------------------------------------------------------------

    def imported(self, f):
        """What file f imports: (files, name it uses -> files it comes from, alias -> files of that module, star files,
        names that come from outside the project)"""
        got = self.imports[f]
        if got is None:
            path, lang = self.files[f]
            whole, names, modules, star, outside = set(), {}, {}, set(), set()
            loose = family(lang) in LOOSE
            for m in (self.data[f] or {}).get("imports", ()):
                hits = self.paths.find(path, lang, m.target, m.name)
                if not hits:
                    if m.alias and m.alias != "*" and not self.paths.known(m.target, lang):
                        outside.add(m.alias)
                    continue
                whole.update(hits)
                if m.name == "*" or (loose and not m.name):
                    star.update(hits)
                elif m.name and (m.name != "default" or m.alias):  # `import App from "./App"` takes App by name too
                    names.setdefault(m.alias, set()).update(hits)
                if m.alias and m.alias != "*":
                    modules.setdefault(m.alias, set()).update(hits)
            whole.discard(f)
            outside.difference_update(names, modules)
            got = self.imports[f] = (whole, names, modules, star, outside)
        return got

    def real(self, f, name):
        """what file f's name for something is called where it is defined: `from x import a as b` makes b an a"""
        got = self._real.get(f)
        if got is None:
            got = self._real[f] = {m.alias: m.name for m in (self.data[f] or {}).get("imports", ())
                                   if m.alias and m.name and m.alias != m.name and m.name not in ("*", "default")}
        return got.get(name, name) if got else name

    def bound(self, f, name, owner=-1):
        """True if file f itself defines or imports the bare name: at its top, around the place `owner`, or by a star import"""
        _, names, modules, star, _ = self.imported(f)
        if name in names or name in modules or f in self.tops.get(name, ()) or any(m.alias == name for m in self.data[f].get("imports", ())):
            return True
        ds = self.data[f]["defs"]
        at, around = owner, set()
        while owner >= 0:
            around.add(owner)
            owner = ds[owner].parent
        if any(x.name == name and x.parent in around and (x.parent == at or ds[x.parent].kind not in ("class", "type")) for x in ds if x.parent >= 0):
            return True                                   # a class's own names are seen bare only in the class body itself
        tops = self.tops.get(name, ())
        if family(self.files[f][1]) == "go":              # one package: one folder
            return any(self.paths.dir_of[g] == self.paths.dir_of[f] for g in tops)
        return bool(tops and star) and not tops.isdisjoint(self.sources(star, name))

    def foreign(self, f, name, recv="", owner=-1):
        """True if a name in file f is certainly not the project's: a library's, or the language's own"""
        if (recv.split(".")[0] if recv else name) in self.imported(f)[4]:
            return True
        fam = family(self.files[f][1])                    # in Python a bare name that the file neither defines nor imports is a variable
        return not recv and (fam == "python" or name in BUILTIN.get(fam, ())) and not self.bound(f, name, owner)

    def sources(self, hits, name):
        """The files `name` can come from when it is taken from the files `hits`: those, and, through a package's index
        file or a file that imports the name itself, the files they take it from."""
        if not hits:
            return ()
        key = (tuple(sorted(hits)), name)
        out = self._src.get(key)
        if out is None:
            out, todo = set(hits), list(hits)
            while todo and len(out) < 600:
                h = todo.pop()
                if h in self.tops.get(name, ()):           # it is defined here: look no further
                    continue
                whole, names, _, star, _out = self.imported(h)
                more = names.get(name)                     # taken from somewhere by name: exactly there
                if not more:
                    more = star | whole if self.paths.is_index[h] else star
                for x in more:
                    if x not in out:
                        out.add(x)
                        todo.append(x)
            self._src[key] = out
        return out

    # ---- classes -------------------------------------------------------------------------------------------

    def bases(self):
        """(family, class name) -> names of the classes it is written to extend"""
        if self._bases is None:
            b = defaultdict(set)
            for f, ((_, lang), d) in enumerate(zip(self.files, self.data)):
                if d:
                    fam = family(lang)
                    for c in d["calls"]:
                        if c.how == "base" and c.owner >= 0 and not self.foreign(f, c.name, c.recv):
                            b[(fam, d["defs"][c.owner].name)].add(c.name if c.recv else self.real(f, c.name))
            self._bases = b
        return self._bases

    def ancestors(self, fam, name):
        key = (fam, name)
        if key not in self._up:
            seen, todo, b = set(), [name], self.bases()
            while todo and len(seen) < 60:
                for x in b.get((fam, todo.pop()), ()):
                    if x not in seen:
                        seen.add(x)
                        todo.append(x)
            seen.discard(name)
            self._up[key] = seen
        return self._up[key]

    def below(self, fam, name):
        """the classes written to extend class `name`, theirs, and so on"""
        if self._down is None:
            self._down = defaultdict(set)
            for (fm, c), ups in self.bases().items():
                for u in ups:
                    self._down[(fm, u)].add(c)
        key = (fam, name)
        if key not in self._below:
            seen, todo = set(), [name]
            while todo and len(seen) < 400:
                for x in self._down.get((fam, todo.pop()), ()):
                    if x not in seen:
                        seen.add(x)
                        todo.append(x)
            seen.discard(name)
            self._below[key] = seen
        return self._below[key]

    def class_of(self, d, i):
        """the name of the class definition i of file data d sits in, or """""
        x = d["defs"][i]
        if "." not in x.qual:
            return ""
        p = x.parent
        if p >= 0 and d["defs"][p].kind not in ("class", "type"):
            return ""                                     # a function inside a function
        return x.qual.rsplit(".", 2)[-2]

    def caller_class(self, f, owner):
        key = (f, owner)
        if key not in self._owner:
            d, o, got = self.data[f], owner, ""
            while o >= 0:
                x = d["defs"][o]
                if x.kind == "class":
                    got = x.name
                    break
                if x.kind == "method" and "." in x.qual:
                    got = x.qual.rsplit(".", 2)[-2]
                    break
                o = x.parent
            self._owner[key] = got
        return self._owner[key]

    def owners_of(self, fam, cls, name, above=False):
        """the class whose `name` an object of class `cls` would run: its own, else its nearest ancestors' (a set)"""
        holders = self.holders.get((fam, name), ())
        if not holders:
            return ()
        if cls in holders and not above:
            return (cls,)
        level, seen, b = [cls], {cls}, self.bases()
        while level and len(seen) < 60:
            level = [x for c in level for x in b.get((fam, c), ()) if x not in seen and not seen.add(x)]
            got = [x for x in level if x in holders]
            if got:
                return got
        return ()

    # ---- one call --------------------------------------------------------------------------------------------

    def candidates(self, f, call):
        """Definition numbers the call could mean"""
        path, lang = self.files[f]
        fam = family(lang)
        if self.foreign(f, call.name, call.recv, call.owner):
            return []                                     # it comes from a library or the language, not from this project
        name = call.name if call.recv or f in self.tops.get(call.name, ()) else self.real(f, call.name)
        got = self.by_name.get((fam, name), ())
        if call.how in ("call", "new"):
            got = [n for n in got if self.defs[n][2].kind in CALLABLE or self.defs[n][2].kind in ("table", "const") and lang in ("sql", "go", "scala")]
        elif call.how == "base":
            got = [n for n in got if self.defs[n][2].kind in ("class", "type")]
        if not self.test[f]:                              # code never means a test's own helper when the project has the real thing
            got = [n for n in got if not self.test[self.defs[n][0]]] or got
        if not call.recv:
            return [n for n in got if self.in_reach(f, call, n, fam)] if fam in NEVER_BARE else list(got)
        # an object whose class the text tells: only what that class has, its own or inherited, or a class below it has instead
        mine = self.real(f, call.rtype) if call.rtype else self.caller_class(f, call.owner) if call.recv in SELF else ""
        if mine:
            up = call.recv in SUPER
            can = set(self.owners_of(fam, mine, name, up))
            if not up:
                holders = self.holders.get((fam, name), ())
                can.update(c for c in self.below(fam, mine) if c in holders)
            some = [n for n in got if self.cls[n] in can]
            if some:
                return self.that_class(f, some)
            if up:                                        # never the one it is called from
                return [n for n in got if self.cls[n] != mine or self.defs[n][0] != f]
        return list(got)

    def that_class(self, f, got):
        """of several classes with one name, the one file f itself defines or imports"""
        files = defaultdict(set)
        for n in got:
            files[self.cls[n]].add(self.defs[n][0])
        names = self.imported(f)[1]
        for c, gs in files.items():
            if len(gs) > 1:
                alias = next((a for a, real in self._real.get(f, {}).items() if real == c), c)
                meant = {f} & gs or gs & set(self.sources(names.get(alias, ()), c))
                if meant:
                    got = [n for n in got if self.cls[n] != c or self.defs[n][0] in meant]
        return got

    def in_reach(self, f, call, n, fam):
        """False if a name with no receiver can't mean definition n: a method, or a function inside some other function"""
        g, _, x = self.defs[n]
        if x.parent < 0:
            return x.kind != "method"
        ds = self.data[g]["defs"]
        inside = ds[x.parent].kind in ("func", "method")
        if g == f and (inside or x.kind == "method" or fam == "python"):
            o = call.owner                                # in scope only in the body it is written in (a method: the class body)
            while o >= 0:
                if o == x.parent:
                    return inside or o == call.owner
                o = ds[o].parent
            return False
        return fam != "python" and x.kind != "method" and (not inside or fam == "js")     # `const { sdk } = install()`: install's own

    def home(self, f, call, n):
        """The HOME bit: the call, as it is written, points at definition n's own home"""
        g, i, x = self.defs[n]
        path, lang = self.files[f]
        fam = family(lang)
        _, names, modules, star, _ = self.imported(f)
        cls = self.cls[n]
        if not call.recv:
            if x.kind == "method":
                if fam in BARE_MEMBERS and cls:                                       # a method called from its own class
                    mine = self.caller_class(f, call.owner)
                    return bool(mine) and cls in self.owners_of(fam, mine, call.name)
                return g == f and 0 <= x.parent == call.owner                         # written in the class body itself
            if g == f:                                     # in scope: top level, or inside a definition the call is inside too
                p, o = x.parent, call.owner
                if p < 0:
                    return call.name not in names
                while o >= 0:
                    if o == p:
                        return True
                    o = self.data[f]["defs"][o].parent
                return self.data[f]["defs"][p].kind == "module" and any(m.alias == call.name for m in self.data[f]["imports"])
            if call.name in names:
                return x.parent < 0 and g in self.sources(names[call.name], x.name)
            if lang == "go":                               # one package: one folder
                return posixpath.dirname(path) == posixpath.dirname(self.files[g][0])
            return x.parent < 0 and g in self.sources(star, call.name)
        head, last = call.recv.split(".")[0], call.recv.rsplit(".", 1)[-1]
        if call.rtype:
            return bool(cls) and cls in self.owners_of(fam, self.real(f, call.rtype), call.name)
        if call.recv in SELF:
            mine = self.caller_class(f, call.owner)
            return bool(cls and mine) and cls in self.owners_of(fam, mine, call.name, call.recv in SUPER)
        if cls:
            return cls in (last, self.real(f, last)) or last.replace("_", "").lower() == cls.replace("_", "").lower()
        if last in modules:
            return x.parent < 0 and g in self.sources(modules[last], call.name)
        if head in modules:
            mid = set(call.recv.split(".")[1:])
            return x.parent < 0 and g in self.sources(modules[head], call.name) and mid <= set(stem(self.files[g][0]).split("/"))
        return False

    def word(self, f, call, n, count):
        g, _, x = self.defs[n]
        whole, names, modules, star, _ = self.imported(f)
        c = 0 if count <= 1 else 1 if count <= 3 else 2 if count <= 8 else 3
        imp = g != f and (g in whole or call.name in names and g in self.sources(names[call.name], x.name)
                          or bool(call.recv) and g in self.sources(modules.get(call.recv.split(".")[0], ()), call.name))
        near = self.paths.dir_of[f] == self.paths.dir_of[g]
        home = bool(self.home(f, call, n))
        dot = bool(call.recv) or home and x.kind == "method" and family(self.files[f][1]) in BARE_MEMBERS      # save() in a class is this.save()
        return (c | (g == f) << 2 | bool(imp) << 3 | dot << 4 | home << 5
                | (x.kind == "method") << 6 | near << 7)

    def words(self, f, call):
        """[(definition number, LINK word)] for every definition the call could mean"""
        got = self.candidates(f, call)
        if not got:
            return []

        def many(ns):                                    # overloads count once, and so do a class and its constructor
            return len({(self.defs[n][0], re.sub(r"(^|\.)(\w+)\.\2$", r"\1\2", self.defs[n][2].qual)) for n in ns})
        count = many(got)
        if count > MAX_CANDIDATES:                       # a common word: only what scope itself points at
            names = self.imported(f)[1]
            got = [n for n in got if self.defs[n][0] == f or self.defs[n][0] in names.get(call.name, ())
                   or (call.rtype or call.recv in SELF) and self.home(f, call, n)]
        if call.recv or family(self.files[f][1]) in BARE_MEMBERS:      # the one it names is counted apart from the others
            home = {n for n in got if self.home(f, call, n)}
            if home:
                mine, others = many(home), many(n for n in got if n not in home)
                return [(n, self.word(f, call, n, mine if n in home else others)) for n in got]
        return [(n, self.word(f, call, n, count)) for n in got]
