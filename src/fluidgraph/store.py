"""store.py - one project's graph, in one SQLite file: .fluidgraph/graph.db

    Project(root).update()   read what changed on disk since the last time, and only that
    Project.find(start)      the project a folder belongs to

What it holds: every source file cut into numbered pieces, byte for byte (compressed); the words of every piece; every
definition; every link the LINK law let through (calls, object creations, base classes, references); every import inside
the project; and the notes comments leave. Only Python's standard library is used.
"""

import fnmatch
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
import zlib
from collections import Counter, defaultdict

from . import extract as X
from . import resolve as R
from .laws import LINK, SHA256
from .lvs import codemap as C
from .lvs import langs as L

FORMAT = "2-" + SHA256["LINK"][:12]         # a store made by other laws is made again
HOME = ".fluidgraph"
IGNORE = ".fluidgraphignore"
SKIP = {"__pycache__", "venv", "site-packages", "node_modules", "__pypackages__", "build", "dist", "_build", "buck-out",
        "bower_components", "Pods", "Carthage", "DerivedData", "coverage", "storybook-static"}
SKIP_OTHER = {"vendor", "third_party", "target", "obj", "out", "generated", "__generated__"}    # for every language but Python
MAX_BYTES = 3_000_000             # a source file longer than this is data, not code
KEEP_SURE, KEEP_LIKELY = 8, 3     # at most so many definitions one call is linked to
SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
CREATE TABLE files(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, lang TEXT, bytes INT, mtime INT, sha TEXT, intent TEXT,
                   lines INT, test INT, names TEXT, imports TEXT, bases TEXT, calls BLOB);
CREATE TABLE pieces(id INTEGER PRIMARY KEY, file INT NOT NULL, a INT, b INT, label TEXT, body BLOB);
CREATE INDEX pieces_file ON pieces(file);
CREATE TABLE words(word TEXT PRIMARY KEY, ids BLOB) WITHOUT ROWID;
CREATE TABLE defs(id INTEGER PRIMARY KEY, file INT NOT NULL, idx INT, name TEXT, kind TEXT, qual TEXT, parent INT, line INT, start INT,
                  stop INT, sig TEXT, doc TEXT);
CREATE INDEX defs_name ON defs(name COLLATE NOCASE);
CREATE INDEX defs_file ON defs(file);
CREATE TABLE links(src INT, file INT, dst INT, how TEXT, level INT, line INT);
CREATE INDEX links_src ON links(src);
CREATE INDEX links_dst ON links(dst);
CREATE INDEX links_file ON links(file);
CREATE TABLE loose(src INT, file INT, name TEXT, line INT);
CREATE INDEX loose_name ON loose(name);
CREATE INDEX loose_file ON loose(file);
CREATE TABLE imports(file INT, target INT, line INT, PRIMARY KEY(file, target)) WITHOUT ROWID;
CREATE INDEX imports_target ON imports(target);
CREATE TABLE notes(file INT, line INT, tag TEXT, text TEXT);
CREATE INDEX notes_file ON notes(file);
"""


class Missing(Exception):
    """no graph has been built here"""


class Busy(Exception):
    """another process is writing the graph"""


def pack(numbers):
    """a sorted list of whole numbers, small: each gap in 7-bit steps"""
    out, last = bytearray(), 0
    for n in numbers:
        gap, last = n - last, n
        while gap > 127:
            out.append(gap & 127 | 128)
            gap >>= 7
        out.append(gap)
    return bytes(out)


def unpack(blob):
    out, last, gap, shift = [], 0, 0, 0
    for b in blob:
        gap |= (b & 127) << shift
        if b & 128:
            shift += 7
            continue
        last += gap
        out.append(last)
        gap = shift = 0
    return out


def find_root(start="."):
    """The folder holding the graph that covers `start`, or None"""
    d = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(d, HOME, "graph.db")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def ignore_rules(root):
    path = os.path.join(root, IGNORE)
    try:
        with open(path, encoding="utf-8") as fh:
            return [ln.strip() for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]
    except (OSError, UnicodeDecodeError):
        return []


def ignored(rel, rules):
    """True if a path falls under the project's ignore rules (.fluidgraphignore: names, folders/, * and ?, ! to keep)"""
    out = False
    parts = rel.split("/")
    for rule in rules:
        keep = rule.startswith("!")
        r = rule[1:] if keep else rule
        folder = r.endswith("/")
        r = r.rstrip("/")
        if "/" in r:
            r = r.lstrip("/")
            hit = fnmatch.fnmatch(rel, r) or fnmatch.fnmatch(rel, r + "/*")
        else:
            hit = any(fnmatch.fnmatch(p, r) for p in (parts[:-1] if folder else parts))
        if hit:
            out = not keep
    return out


def git_ignored(root, rels):
    """The files of `rels` that git is told to ignore (none when this is not a git folder)"""
    d = os.path.abspath(root)
    while not os.path.exists(os.path.join(d, ".git")):
        up = os.path.dirname(d)
        if up == d:
            return set()
        d = up
    try:
        p = subprocess.run(["git", "-C", root, "check-ignore", "-z", "--stdin"], input="\0".join(rels).encode("utf-8", "surrogateescape"),
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return set()
    if p.returncode not in (0, 1):
        return set()
    return set(p.stdout.decode("utf-8", "surrogateescape").split("\0")) - {""}


def scan(root, rules=(), langs=None):
    """{path inside root: (bytes, mtime)} of every source file that belongs to the project"""
    out = {}
    stack = [("", root, False)]
    while stack:
        rel, full, python_only = stack.pop()
        try:
            entries = sorted(os.scandir(full), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            name = e.name
            sub = rel + "/" + name if rel else name
            try:
                if e.is_dir(follow_symlinks=False):
                    if name.startswith(".") or name in SKIP or (rules and ignored(sub, rules)):
                        continue
                    stack.append((sub, e.path, python_only or name in SKIP_OTHER))
                elif e.is_file(follow_symlinks=True):
                    lang = L.lang_of(name)
                    if not lang or (langs and lang not in langs) or (python_only and lang != "python"):
                        continue
                    if rules and ignored(sub, rules):
                        continue
                    st = e.stat()
                    if st.st_size <= MAX_BYTES:
                        out[sub] = (st.st_size, st.st_mtime_ns)
            except OSError:
                continue
    gone = git_ignored(root, list(out)) if out else ()
    for p in gone:
        out.pop(p, None)
    return out


def read_one(job):
    """Everything the store keeps of one file: (path, dict) or (path, reason it is left out)"""
    root, path = job
    try:
        with open(os.path.join(root, path), "rb") as fh:
            raw = fh.read()
        mtime = os.stat(os.path.join(root, path)).st_mtime_ns
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return path, "not UTF-8"
    except OSError:
        return path, "could not be read"
    if "\0" in text:
        return path, "not text"
    lang = L.lang_of(path)
    if lang == "python":
        pieces, spans = C.split_pieces(text)
        stop, intent = C.STOP, C.intent_of(text)
    else:
        why = L.generated(path, text)
        if why:
            return path, why
        pieces, spans = L.split_pieces(text, lang, C.lines_of(text))
        stop, intent = C.STOP | L.BY_KEY[lang].keywords, L.intent(text, lang)
    got = X.extract(path, text.lstrip("﻿"), lang)
    calls = [list(c) for c in got["calls"]]
    return path, dict(
        lang=lang, bytes=len(raw), mtime=mtime, sha=hashlib.sha256(raw).hexdigest(), intent=intent or "",
        lines=spans[-1][1] if spans else 0, test=int(X.is_test(path)),
        pieces=[(a, b, C.label_of(p), zlib.compress(p.encode("utf-8"), 9)) for (a, b), p in zip(spans, pieces)],
        words=[sorted(C.words_of(p, stop)) for p in pieces],
        defs=[tuple(d) for d in got["defs"]], calls=calls, imports=[tuple(i) for i in got["imports"]], notes=got["notes"])


class Project:
    def __init__(self, root, create=False):
        self.root = os.path.abspath(root)
        self.home = os.path.join(self.root, HOME)
        self.path = os.path.join(self.home, "graph.db")
        fresh = not os.path.exists(self.path)
        if fresh and not create:
            raise Missing(self.root)
        if fresh:
            os.makedirs(self.home, exist_ok=True)
            with open(os.path.join(self.home, ".gitignore"), "w") as fh:
                fh.write("*\n")
        self.db = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA busy_timeout=15000")
        if fresh or not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            self.set("format", FORMAT)
        elif self.get("format") != FORMAT:
            kept = {k: self.get(k) for k in ("name", "exclude", "langs")}
            self.db.close()
            for end in ("", "-wal", "-shm"):
                if os.path.exists(self.path + end):
                    os.remove(self.path + end)
            self.__init__(root, create=True)
            for k, v in kept.items():
                if v is not None:
                    self.set(k, v)
            return
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.lookup = {}

    @classmethod
    def find(cls, start="."):
        root = find_root(start)
        if root is None:
            raise Missing(os.path.abspath(start))
        return cls(root)

    def close(self):
        self.db.close()

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set(self, key, value):
        self.db.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    # ---- keeping up with the disk -----------------------------------------------------------------------------

    def changes(self, only=None):
        """(paths to read again, paths that are gone), comparing the disk with the store. `only`: just these paths."""
        langs = set(json.loads(self.get("langs", "null") or "null") or ()) or None
        rules = ignore_rules(self.root) + json.loads(self.get("exclude", "[]"))
        have = {p: (b, m) for p, b, m in self.db.execute("SELECT path, bytes, mtime FROM files")}
        left = json.loads(self.get("left_out", "{}"))
        if only is not None:
            now = {}
            for p in only:
                full = os.path.join(self.root, p)
                parts = p.split("/")
                if os.path.isfile(full) and L.lang_of(p) and not any(x.startswith(".") or x in SKIP for x in parts[:-1]) and not ignored(p, rules):
                    st = os.stat(full)
                    if st.st_size <= MAX_BYTES and not (p not in have and git_ignored(self.root, [p])):
                        now[p] = (st.st_size, st.st_mtime_ns)
            gone = [p for p in only if p in have and p not in now]
        else:
            now = scan(self.root, rules, langs)
            gone = [p for p in have if p not in now]
        fresh = []
        for p, (size, mtime) in now.items():
            if p in have:
                if have[p] != (size, mtime):
                    fresh.append(p)
            elif left.get(p, [None])[0] != mtime:
                fresh.append(p)
        return sorted(fresh), sorted(gone), now

    def update(self, only=None, full=False, jobs=None, say=None):
        """Bring the store up to date. Returns what was done: {"read", "removed", "relinked", "seconds", ...}"""
        t0 = time.time()
        if full:
            for t in ("files", "pieces", "words", "defs", "links", "loose", "imports", "notes"):
                self.db.execute(f"DELETE FROM {t}")
            self.set("left_out", "{}")
            only = None
        fresh, gone, now = self.changes(only)
        self.set("checked", time.time())
        if not fresh and not gone:
            return dict(read=0, removed=0, relinked=0, seconds=time.time() - t0)
        got = self._read(fresh, jobs, now, say)
        left = json.loads(self.get("left_out", "{}"))
        done = {}
        for p, d in got:
            if isinstance(d, str):
                left[p] = [now[p][1] if p in now else 0, d]
                if self.db.execute("SELECT 1 FROM files WHERE path=?", (p,)).fetchone():
                    gone.append(p)
            else:
                left.pop(p, None)
                done[p] = d
        for p in [p for p in left if not os.path.exists(os.path.join(self.root, p))]:
            left.pop(p)
        # a file only touched, not changed: just note its new time
        for p in list(done):
            row = self.db.execute("SELECT sha FROM files WHERE path=?", (p,)).fetchone()
            if row and row[0] == done[p]["sha"]:
                self.db.execute("UPDATE files SET mtime=? WHERE path=?", (done[p]["mtime"], p))
                done.pop(p)
        try:
            self.db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise Busy(str(e)) from e
        try:
            relinked = self._write(done, gone, say) if done or gone else 0
            self.set("left_out", json.dumps(left))
            self.set("built", time.time())
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.lookup = {}
        return dict(read=len(done), removed=len(gone), relinked=relinked, seconds=time.time() - t0)

    def _read(self, paths, jobs, now, say):
        todo = [(self.root, p) for p in paths]
        size = sum(now.get(p, (0, 0))[0] for p in paths)
        n = jobs if jobs is not None else (min(8, os.cpu_count() or 1) if size > 3_000_000 and len(todo) > 60 else 1)
        if say:
            say(f"reading {len(todo):,} files")
        if n > 1:
            try:
                from concurrent.futures import ProcessPoolExecutor
                with ProcessPoolExecutor(n) as pool:
                    return list(pool.map(read_one, todo, chunksize=max(1, len(todo) // (n * 8))))
            except Exception:                              # no processes here (a sandbox, a frozen program): one by one
                pass
        return [read_one(j) for j in todo]

    def _write(self, done, gone, say):
        db = self.db
        ids = {p: i for p, i in db.execute("SELECT path, id FROM files")}
        before_paths = sorted(ids)
        changed_names, words_off, words_on = set(), defaultdict(set), defaultdict(set)
        index_changed = False
        classes = set()                                     # names of classes whose parents changed

        def stands(fid):
            """what a file's classes extend and what it imports, before the change"""
            names = dict(db.execute("SELECT idx, name FROM defs WHERE file=?", (fid,)))
            row = db.execute("SELECT bases, imports FROM files WHERE id=?", (fid,)).fetchone()
            return pairs(json.loads(row[0]), names), {tuple(m[:3]) for m in json.loads(row[1])}

        def pairs(calls, names):
            return {(names.get(c[4], ""), c[0]) for c in calls if c[5] == "base"}

        def differ(old, new, lang):
            nonlocal index_changed
            for a, b in old[0] ^ new[0]:
                classes.update((a, b))
            for _, name, alias in old[1] ^ new[1]:
                if name == "*" or not name and R.family(lang) in R.LOOSE:
                    index_changed = True
                changed_names.update((name, alias))

        def drop_words(fid):
            for k, body in db.execute("SELECT id, body FROM pieces WHERE file=?", (fid,)).fetchall():
                for w in C.words_of(zlib.decompress(body).decode("utf-8"), ()):
                    words_off[w].add(k)
        for p in gone:
            if p not in ids:
                continue
            fid = ids.pop(p)
            differ(stands(fid), (set(), set()), L.lang_of(p) or "")
            drop_words(fid)
            changed_names |= {n for n, in db.execute("SELECT name FROM defs WHERE file=?", (fid,))}
            db.execute("DELETE FROM links WHERE file=? OR dst IN (SELECT id FROM defs WHERE file=?)", (fid, fid))
            for t in ("pieces", "defs", "imports", "notes", "loose"):
                db.execute(f"DELETE FROM {t} WHERE file=?", (fid,))
            db.execute("DELETE FROM imports WHERE target=?", (fid,))
            db.execute("DELETE FROM files WHERE id=?", (fid,))
        piece = (db.execute("SELECT MAX(id) FROM pieces").fetchone()[0] or 0)
        piece = max(piece, int(self.get("last_piece", 0)))
        nextdef = max(db.execute("SELECT MAX(id) FROM defs").fetchone()[0] or 0, int(self.get("last_def", 0)))
        for p in sorted(done):
            d = done[p]
            names = " ".join(sorted({c[0] for c in d["calls"]} | {m[1] for m in d["imports"] if m[1] not in ("", "*", m[2])}))
            new = (pairs(d["calls"], dict(enumerate(x[0] for x in d["defs"]))), {tuple(m[:3]) for m in d["imports"]})
            differ(stands(ids[p]) if p in ids else (set(), set()), new, d["lang"])
            imports = json.dumps(d["imports"], separators=(",", ":"))
            bases = json.dumps([c for c in d["calls"] if c[5] == "base"], separators=(",", ":"))
            calls = zlib.compress(json.dumps(d["calls"], separators=(",", ":")).encode(), 6)
            row = (d["lang"], d["bytes"], d["mtime"], d["sha"], d["intent"], d["lines"], d["test"], names, imports, bases, calls)
            old = {}
            if p in ids:
                fid = ids[p]
                drop_words(fid)
                before = db.execute("SELECT imports FROM files WHERE id=?", (fid,)).fetchone()[0]
                if before != imports and p.rsplit("/", 1)[-1].split(".")[0] in R.INDEXES:
                    index_changed = True
                for i, kind, qual, name in db.execute("SELECT id, kind, qual, name FROM defs WHERE file=? ORDER BY id", (fid,)):
                    old.setdefault((kind, qual), []).append((i, name))
                db.execute("DELETE FROM pieces WHERE file=?", (fid,))
                db.execute("DELETE FROM notes WHERE file=?", (fid,))
                db.execute("UPDATE files SET lang=?,bytes=?,mtime=?,sha=?,intent=?,lines=?,test=?,names=?,imports=?,bases=?,calls=? WHERE id=?",
                           row + (fid,))
            else:
                fid = ids[p] = db.execute("INSERT INTO files(lang,bytes,mtime,sha,intent,lines,test,names,imports,bases,calls,path) "
                                          "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", row + (p,)).lastrowid
            for (a, b, label, body), ws in zip(d["pieces"], d["words"]):
                piece += 1
                db.execute("INSERT INTO pieces VALUES(?,?,?,?,?,?)", (piece, fid, a, b, label, body))
                for w in ws:
                    words_on[w].add(piece)
            # definitions keep their number when they keep their name, so links from other files stay true
            newids = []
            for x in d["defs"]:
                x = X.Def(*x)
                same = old.get((x.kind, x.qual))
                if same:
                    i = same.pop(0)[0]
                else:
                    nextdef += 1
                    i = nextdef
                    changed_names.add(x.name)
                newids.append(i)
            lost = [(i, n) for v in old.values() for i, n in v]
            changed_names |= {n for _, n in lost}
            db.execute("DELETE FROM defs WHERE file=?", (fid,))
            if lost:
                db.executemany("DELETE FROM links WHERE dst=?", [(i,) for i, _ in lost])
            db.executemany("INSERT INTO defs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           [(i, fid, n, x[0], x[1], x[2], newids[x[3]] if x[3] >= 0 else 0, x[4], x[5], x[6], x[7], x[8])
                            for n, (i, x) in enumerate(zip(newids, d["defs"]))])
            db.executemany("INSERT INTO notes VALUES(?,?,?,?)", [(fid, ln, tag, text) for ln, tag, text in d["notes"]])
        self.set("last_piece", piece)
        self.set("last_def", nextdef)
        self._words(words_off, words_on)
        return self._link(set(done), changed_names, index_changed, say, classes, before_paths)

    def _words(self, off, on):
        db = self.db
        for w in set(off) | set(on):
            row = db.execute("SELECT ids FROM words WHERE word=?", (w,)).fetchone()
            if row is None and w not in on:
                continue
            ids = set(unpack(row[0])) if row else set()
            ids -= off.get(w, set())
            ids |= on.get(w, set())
            if ids:
                db.execute("INSERT INTO words VALUES(?,?) ON CONFLICT(word) DO UPDATE SET ids=excluded.ids", (w, pack(sorted(ids))))
            elif row:
                db.execute("DELETE FROM words WHERE word=?", (w,))

    def _link(self, read, names, everything, say, classes=(), before=()):
        """Turn calls into links again: of the files just read, and of every file that uses a name whose definitions changed"""
        db = self.db
        if say:
            say("linking")
        rows = db.execute("SELECT id, path, lang, names, imports, bases FROM files ORDER BY id").fetchall()
        at = {fid: f for f, (fid, *_rest) in enumerate(rows)}
        defs = [[] for _ in rows]
        number = [[] for _ in rows]
        spot = {}
        for i, fid, name, kind, qual, parent, line, start, stop in db.execute(
                "SELECT id, file, name, kind, qual, parent, line, start, stop FROM defs ORDER BY file, idx"):
            f = at[fid]
            spot[i] = len(defs[f])
            defs[f].append([name, kind, qual, parent, line, start, stop, "", ""])
            number[f].append(i)
        for f, ds in enumerate(defs):
            for x in ds:
                x[3] = spot.get(x[3], -1) if x[3] else -1
            defs[f] = [X.Def(*x) for x in ds]
        data = [dict(defs=defs[f], calls=[X.Call(*c) for c in json.loads(r[5])] if r[5] != "[]" else [], imports=[X.Import(*m) for m in json.loads(r[4])])
                for f, r in enumerate(rows)]
        packages = self._packages()
        res = R.Resolver([(r[1], r[2]) for r in rows], data, *packages)
        flat = [number[f][i] for f, i, _ in res.defs]
        moved, paths = set(), [r[1] for r in rows]
        if before and not everything and set(before) != set(paths):    # files came or went: some imports may now mean something else
            was = R.Paths(list(before), *packages)
            for f, (fid, path, lang, *_rest) in enumerate(rows):
                for m in data[f]["imports"]:
                    old = {before[i] for i in was.find(path, lang, m.target, m.name)}
                    new = {paths[i] for i in res.paths.find(path, lang, m.target, m.name)}
                    if old != new or not new and was.known(m.target, lang) != res.paths.known(m.target, lang):
                        moved.add(f)
                        names.update(x for x in (m.name, m.alias) if x)
                        everything = everything or m.name == "*" or not m.name and R.family(lang) in R.LOOSE
        if names and not everything:                                   # a base class's name now means something else
            for d in data:
                for c in d["calls"]:
                    if c.owner >= 0 and (c.name in names or c.recv.split(".")[0] in names):
                        classes = set(classes) | names | {d["defs"][c.owner].name, c.name}
        if classes and not everything:                                 # what a class inherits changed: every call of what it can inherit
            kin = {(fam, c) for c in classes for fam in {k[0] for k in res.by_name}}
            kin |= {(fam, x) for fam, c in kin for x in res.ancestors(fam, c) | res.below(fam, c)}
            names |= {name for (fam, name), cs in res.holders.items() if any((fam, c) in kin for c in cs)}
        todo = [f for f, r in enumerate(rows) if everything or f in moved or r[1] in read or (names and not names.isdisjoint(r[3].split()))]
        for f in todo:
            fid = rows[f][0]
            blob = db.execute("SELECT calls FROM files WHERE id=?", (fid,)).fetchone()[0]
            calls = [X.Call(*c) for c in json.loads(zlib.decompress(blob))]
            db.execute("DELETE FROM links WHERE file=?", (fid,))
            db.execute("DELETE FROM loose WHERE file=?", (fid,))
            out, loose = {}, set()
            for c in calls:
                got = res.words(f, c)
                if not got:
                    continue
                best = [(n, 2) for n, w in got if LINK[w] == 2][:KEEP_SURE] or [(n, 1) for n, w in got if LINK[w] == 1][:KEEP_LIKELY]
                src = number[f][c.owner] if c.owner >= 0 else 0
                if not best and c.how == "call":               # the name is defined here, but the text does not say it is this one
                    loose.add((src, fid, c.name, c.line))
                for n, level in best:
                    key = (src, flat[n], c.how, c.line)
                    if src != flat[n] or c.how == "call":
                        out[key] = max(level, out.get(key, 0))
            db.executemany("INSERT INTO links VALUES(?,?,?,?,?,?)", [(s, fid, d, how, lv, ln) for (s, d, how, ln), lv in out.items()])
            db.executemany("INSERT INTO loose VALUES(?,?,?,?)", sorted(loose))
        db.execute("DELETE FROM imports")
        for f, (fid, path, lang, *_rest) in enumerate(rows):
            seen = {}
            for m in data[f]["imports"]:
                for g in res.paths.find(path, lang, m.target, m.name):
                    if g != f:
                        seen.setdefault(g, m.line)
            db.executemany("INSERT INTO imports VALUES(?,?,?)", [(fid, rows[g][0], ln) for g, ln in seen.items()])
        return len(todo)

    def _packages(self):
        """JavaScript packages and Go modules of the project: name -> folder"""
        js, go = {}, {}
        count = 0
        for dirpath, dirnames, names in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP]
            count += 1
            if count > 4000:
                break
            rel = os.path.relpath(dirpath, self.root).replace(os.sep, "/")
            rel = "" if rel == "." else rel
            if "package.json" in names:
                try:
                    with open(os.path.join(dirpath, "package.json"), encoding="utf-8") as fh:
                        name = json.load(fh).get("name")
                    if isinstance(name, str):
                        js[name] = rel
                except (OSError, ValueError, AttributeError):
                    pass
            if "go.mod" in names:
                try:
                    with open(os.path.join(dirpath, "go.mod"), encoding="utf-8") as fh:
                        for line in fh:
                            if line.startswith("module "):
                                go[line.split()[1]] = rel
                                break
                except (OSError, IndexError, UnicodeDecodeError):
                    pass
        return js, go

    def refresh(self, every=2.0):
        """update(), unless the disk was looked at in the last `every` seconds; never fails the question being asked"""
        try:
            if time.time() - float(self.get("checked", 0)) >= every:
                self.update()
        except (Busy, sqlite3.OperationalError):
            pass

    # ---- pieces --------------------------------------------------------------------------------------------------

    def pieces(self, numbers):
        """{number: (path, first line, last line, text)}"""
        out = {}
        for k in numbers:
            row = self.db.execute("SELECT f.path, p.a, p.b, p.body FROM pieces p JOIN files f ON f.id=p.file WHERE p.id=?", (k,)).fetchone()
            if row:
                out[k] = (row[0], row[1], row[2], zlib.decompress(row[3]).decode("utf-8"))
        return out

    def holding(self, word):
        row = self.db.execute("SELECT ids FROM words WHERE word=?", (word,)).fetchone()
        return unpack(row[0]) if row else []

    def starting(self, form):
        """piece numbers holding any word that starts with `form`"""
        out = set()
        for (blob,) in self.db.execute("SELECT ids FROM words WHERE word >= ? AND word < ?", (form, form + "\U0010ffff")):
            out.update(unpack(blob))
        return out

    def file_text(self, path):
        """a file as the store holds it, or None"""
        rows = self.db.execute("SELECT p.body FROM pieces p JOIN files f ON f.id=p.file WHERE f.path=? ORDER BY p.a", (path,)).fetchall()
        return "".join(zlib.decompress(b).decode("utf-8") for b, in rows) if rows else None

    def lines(self, path, first, last):
        text = self.file_text(path)
        return C.lines_of(text)[max(0, first - 1):last] if text is not None else []

    def counts(self):
        q = lambda s: self.db.execute(s).fetchone()[0] or 0                              # noqa: E731
        return dict(files=q("SELECT COUNT(*) FROM files"), bytes=q("SELECT SUM(bytes) FROM files"), lines=q("SELECT SUM(lines) FROM files"),
                    pieces=q("SELECT COUNT(*) FROM pieces"), defs=q("SELECT COUNT(*) FROM defs"), links=q("SELECT COUNT(*) FROM links"),
                    sure=q("SELECT COUNT(*) FROM links WHERE level=2"), imports=q("SELECT COUNT(*) FROM imports"),
                    notes=q("SELECT COUNT(*) FROM notes"),
                    langs=Counter(dict(self.db.execute("SELECT lang, COUNT(*) FROM files GROUP BY lang").fetchall())),
                    left_out=len(json.loads(self.get("left_out", "{}"))), store=os.path.getsize(self.path))

    def inside(self, path):
        """a path as the user writes it -> the path the graph knows, or None"""
        full = os.path.abspath(os.path.join(os.getcwd(), os.path.expanduser(path)))
        for base in (self.root, os.path.realpath(self.root)):
            for p in (full, os.path.realpath(full)):
                if p == base or p.startswith(base + os.sep):
                    rel = os.path.relpath(p, base).replace(os.sep, "/")
                    if self.db.execute("SELECT 1 FROM files WHERE path=?", (rel,)).fetchone():
                        return rel
        want = path.strip("/").replace(os.sep, "/")
        got = [p for p, in self.db.execute("SELECT path FROM files WHERE path=? OR path LIKE ?", (want, "%/" + want))]
        return got[0] if len(got) == 1 else (want if want in got else None)


def note(*words):
    print(*words, file=sys.stderr, flush=True)
