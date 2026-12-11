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
BARE_MEMBERS = {"jvm", "csharp", "c", "swift", "ruby", "php", "dart", "solidity"}     # a class calls its own methods without a receiver
LOOSE = {"c", "ruby", "php", "shell", "solidity", "nim", "julia", "lua", "perl", "r", "css", "proto", "hcl", "powershell", "swift"}
INDEXES = {"__init__", "index", "mod", "lib", "main", "doc"}
C_BODY = (".c", ".cc", ".cpp", ".cxx", ".m", ".mm")


def family(lang):
    return FAMILY.get(lang, lang)


def stem(path):
    head, _, tail = path.rpartition("/")
    dot = tail.find(".", 1)
    tail = tail[:dot] if dot > 0 else tail
    return (head + "/" if head else "") + tail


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
        self.is_index = [x.rsplit("/", 1)[-1] in INDEXES for x in self.stems]
        self.dir_of = [posixpath.dirname(p) for p in paths]
        self.by_stem = defaultdict(list)
        self.by_last = defaultdict(list)
        self.by_dir = defaultdict(list)
        self.dirs_by_last = defaultdict(set)
        for i, s in enumerate(self.stems):
            self.by_stem[s].append(i)
            parts = s.split("/")
            self.by_last[parts[-1]].append(i)
            if parts[-1] in INDEXES and len(parts) > 1:
                self.by_last[parts[-2]].append(i)
                self.by_stem["/".join(parts[:-1])].append(i)
            d = "/".join(parts[:-1])
            self.by_dir[d].append(i)
            if d:
                self.dirs_by_last[d.rsplit("/", 1)[-1]].add(d)
        self.packages = packages or {}                     # JavaScript package name -> folder
        self.go_modules = go_modules or {}                 # Go module path -> folder
        self.memo = {}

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

    def known(self, target):
        """True if the project has a file or folder called like any part of what is imported"""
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
        head, _, last = s.rpartition("/")
        return head if last in INDEXES else s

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
        self._bases, self._up, self._src, self._owner = None, {}, {}, {}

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
                    if m.alias and m.alias != "*" and not self.paths.known(m.target):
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
                        if c.how == "base" and c.owner >= 0:
                            b[(fam, d["defs"][c.owner].name)].add(c.name)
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
        if (call.recv.split(".")[0] if call.recv else call.name) in self.imported(f)[4]:
            return []                                     # it comes from a library, not from this project
        got = self.by_name.get((family(lang), call.name), ())
        if call.how in ("call", "new"):
            got = [n for n in got if self.defs[n][2].kind in CALLABLE or self.defs[n][2].kind in ("table", "const") and lang in ("sql", "go", "scala")]
        elif call.how == "base":
            got = [n for n in got if self.defs[n][2].kind in ("class", "type")]
        if not self.test[f]:                              # code never means a test's own helper when the project has the real thing
            got = [n for n in got if not self.test[self.defs[n][0]]] or got
        return list(got)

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
                return False
            if g == f:                                     # in scope: top level, or inside a definition the call is inside too
                p, o = x.parent, call.owner
                if p < 0:
                    return call.name not in names
                while o >= 0:
                    if o == p:
                        return True
                    o = self.data[f]["defs"][o].parent
                return False
            if call.name in names:
                return x.parent < 0 and g in self.sources(names[call.name], call.name)
            if lang == "go":                               # one package: one folder
                return posixpath.dirname(path) == posixpath.dirname(self.files[g][0])
            return x.parent < 0 and g in self.sources(star, call.name)
        head, last = call.recv.split(".")[0], call.recv.rsplit(".", 1)[-1]
        if call.rtype:
            return bool(cls) and cls in self.owners_of(fam, call.rtype, call.name)
        if call.recv in SELF:
            mine = self.caller_class(f, call.owner)
            return bool(cls and mine) and cls in self.owners_of(fam, mine, call.name, call.recv in SUPER)
        if cls:
            return last == cls or last.replace("_", "").lower() == cls.replace("_", "").lower()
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
        imp = g != f and (g in whole or call.name in names and g in self.sources(names[call.name], call.name)
                          or bool(call.recv) and g in self.sources(modules.get(call.recv.split(".")[0], ()), call.name))
        near = self.paths.dir_of[f] == self.paths.dir_of[g]
        return (c | (g == f) << 2 | bool(imp) << 3 | bool(call.recv) << 4 | bool(self.home(f, call, n)) << 5
                | (x.kind == "method") << 6 | near << 7)

    def words(self, f, call):
        """[(definition number, LINK word)] for every definition the call could mean"""
        got = self.candidates(f, call)
        if not got:
            return []
        count = len(got)
        if count > MAX_CANDIDATES:                       # a common word: only what scope itself points at
            names = self.imported(f)[1]
            got = [n for n in got if self.defs[n][0] == f or self.defs[n][0] in names.get(call.name, ())
                   or (call.rtype or call.recv in SELF) and self.home(f, call, n)]
        return [(n, self.word(f, call, n, count)) for n in got]
