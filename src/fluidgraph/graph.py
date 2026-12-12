"""graph.py - questions about the graph: where, who calls, what it calls, what breaks, how two things connect, which parts
the codebase falls into. Every answer is a fact of the source: a place, a name, a line. Nothing here uses a model."""

import difflib
import json
import os
import re
import subprocess
from collections import Counter, defaultdict, namedtuple

from .extract import is_test

Node = namedtuple("Node", "id path line start stop kind name qual sig doc file test parent")
CODE = ("func", "method", "class", "type", "macro", "module", "table", "resource", "const")
SEEN_AS = {"call": "calls", "new": "creates", "base": "extends", "ref": "uses"}


class Ambiguous(Exception):
    def __init__(self, name, nodes):
        super().__init__(name)
        self.name, self.nodes = name, nodes


class NotFound(Exception):
    def __init__(self, name, near=()):
        super().__init__(name)
        self.name, self.near = name, list(near)


class GitError(Exception):
    """git could not say what changed"""


class Graph:
    def __init__(self, project):
        self.p, self.db = project, project.db

    # ---- names -----------------------------------------------------------------------------------------------------

    COLS = "d.id, f.path, d.line, d.start, d.stop, d.kind, d.name, d.qual, d.sig, d.doc, d.file, f.test, d.parent"

    def nodes(self, where, args=(), order="f.test, f.path, d.line"):
        return [Node(*r) for r in self.db.execute(
            f"SELECT {self.COLS} FROM defs d JOIN files f ON f.id=d.file WHERE {where} ORDER BY {order}", args)]

    def node(self, i):
        """a definition by number; a negative number is a file's own top level"""
        if i < 0:
            row = self.db.execute("SELECT path, lines, intent, test FROM files WHERE id=?", (-i,)).fetchone()
            if not row:
                return None
            return Node(i, row[0], 1, 1, row[1], "file", row[0].rsplit("/", 1)[-1], row[0], row[0], row[2], -i, row[3], 0)
        got = self.nodes("d.id=?", (i,))
        return got[0] if got else None

    def many(self, ids):
        out = {}
        ids = list(ids)
        pos = [i for i in ids if i > 0]
        for k in range(0, len(pos), 500):
            part = pos[k:k + 500]
            for n in self.nodes(f"d.id IN ({','.join('?' * len(part))})", part):
                out[n.id] = n
        for i in ids:
            if i < 0:
                n = self.node(i)
                if n:
                    out[i] = n
        return out

    def at(self, path, line):
        """the innermost definition holding a line, or None"""
        got = self.nodes("f.path=? AND d.start<=? AND d.stop>=?", (path, line, line), "d.start DESC, d.stop")
        return got[0] if got else None

    def named(self, text, tests=True):
        """every definition a name could mean, best reading only: file:line, file:name, Class.method, name"""
        text = text.strip().strip("`'\"").rstrip("()").strip()
        m = re.fullmatch(r"(.+?):(\d+)", text)
        if m:
            path = self.p.inside(m.group(1))
            if path:
                n = self.at(path, int(m.group(2)))
                return [n] if n else []
        m = re.fullmatch(r"(.+?)::?([\w.$#!?~-]+)", text)
        if m:
            path = self.p.inside(m.group(1))
            if path:
                q = m.group(2)
                return (self.nodes("f.path=? AND d.qual=?", (path, q)) or self.nodes("f.path=? AND d.name=?", (path, q))
                        or self.nodes("f.path=? AND d.qual LIKE ?", (path, "%." + q)))
        q = text.replace("::", ".").replace("#", ".").replace("->", ".")
        last = q.rsplit(".", 1)[-1]
        rows = self.nodes("d.name=? COLLATE NOCASE", (last,))
        for test in (lambda n: n.qual == q, lambda n: n.qual.endswith("." + q), lambda n: n.name == q,
                     lambda n: self._dotted(n).endswith("." + q), lambda n: n.name.lower() == q.lower(),
                     lambda n: n.qual.lower().endswith(q.lower())):
            got = [n for n in rows if test(n)]
            if got:
                if not tests and any(not n.test for n in got):
                    got = [n for n in got if not n.test]
                return got
        return []

    @staticmethod
    def _dotted(n):
        stem = n.path.rsplit(".", 1)[0].replace("/", ".")
        return stem + "." + n.qual

    def one(self, text):
        """the definition (or file) a name means; Ambiguous when the name is defined in several places"""
        got = self.named(text)
        if not got:
            path = self.p.inside(text)
            if path:
                return self.node(-self.db.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()[0])
            raise NotFound(text, self.near(text))
        real = [n for n in got if n.kind != "const"] or got
        outside = [n for n in real if not n.test] or real
        if len(outside) == 1:
            return outside[0]
        raise Ambiguous(text, got)

    def near(self, text, limit=8):
        last = re.split(r"[.:#/]", text.strip("()`'\" "))[-1].lower()
        if not last:
            return []
        names = [r[0] for r in self.db.execute("SELECT DISTINCT name FROM defs")]
        low = {}
        for n in names:
            low.setdefault(n.lower(), n)
        got = [low[x] for x in low if last in x][:limit * 4]
        got.sort(key=lambda x: (abs(len(x) - len(last)), x))
        for x in difflib.get_close_matches(last, list(low), n=limit, cutoff=0.7):
            if low[x] not in got:
                got.append(low[x])
        return got[:limit]

    def members(self, i):
        """a definition and everything defined inside it"""
        out, todo = [i], [i]
        while todo:
            kids = [k for k, in self.db.execute("SELECT id FROM defs WHERE parent=?", (todo.pop(),))]
            out += kids
            todo += kids
        return out

    def starts(self, n):
        """the numbers that stand for a node when following links: a class with its members, a file with everything in it"""
        if n.id < 0:
            return [n.id] + [i for i, in self.db.execute("SELECT id FROM defs WHERE file=?", (n.file,))]
        return self.members(n.id) if n.kind in ("class", "type", "module") else [n.id]

    # ---- links -----------------------------------------------------------------------------------------------------

    def into(self, ids, sure=True):
        """[(who, what, how, line, level)]: the links that reach any of these definitions"""
        out = []
        ids = [i for i in ids if i > 0]
        for k in range(0, len(ids), 500):
            part = ids[k:k + 500]
            out += self.db.execute(f"SELECT CASE src WHEN 0 THEN -file ELSE src END, dst, how, line, level FROM links "
                                   f"WHERE dst IN ({','.join('?' * len(part))})" + (" AND level=2" if sure else ""), part).fetchall()
        return out

    def outof(self, ids, sure=True):
        out = []
        pos, neg = [i for i in ids if i > 0], [-i for i in ids if i < 0]
        more = " AND level=2" if sure else ""
        for k in range(0, len(pos), 500):
            part = pos[k:k + 500]
            out += self.db.execute(f"SELECT src, dst, how, line, level FROM links WHERE src IN ({','.join('?' * len(part))}){more}", part).fetchall()
        for f in neg:
            out += self.db.execute(f"SELECT -file, dst, how, line, level FROM links WHERE src=0 AND file=?{more}", (f,)).fetchall()
        return out

    def callers(self, n, sure=True):
        """[(Node of the caller, how, [lines], level)], files first by name; links from inside the definition itself left out"""
        ids = set(self.starts(n))
        got = defaultdict(lambda: [set(), set(), 0])
        for src, dst, how, line, level in self.into(ids, sure):
            if src in ids:
                continue
            g = got[src]
            g[0].add(how)
            g[1].add(line)
            g[2] = max(g[2], level)
        nodes = self.many(got)
        rows = [(nodes[i], sorted(g[0]), sorted(g[1]), g[2]) for i, g in got.items() if i in nodes]
        return sorted(rows, key=lambda r: (r[0].test, r[0].path, r[0].line))

    def likely(self, n):
        """the callers whose link is only likely, as callers() gives them"""
        return [x for x in self.callers(n, False) if x[3] < 2]

    def loose(self, n):
        """calls of the same name whose receiver the text does not tell: [(path, line, test)]; they may or may not mean n"""
        if n.id < 0 or n.kind == "const":
            return []
        return self.db.execute("SELECT f.path, l.line, f.test FROM loose l JOIN files f ON f.id=l.file WHERE l.name=? ORDER BY f.test, f.path, l.line",
                               (n.name,)).fetchall()

    def callees(self, n, sure=True):
        ids = set(self.starts(n))
        got = defaultdict(lambda: [set(), set(), 0])
        for src, dst, how, line, level in self.outof(ids, sure):
            if dst in ids:
                continue
            g = got[dst]
            g[0].add(how)
            g[1].add(line)
            g[2] = max(g[2], level)
        nodes = self.many(got)
        rows = [(nodes[i], sorted(g[0]), sorted(g[1]), g[2]) for i, g in got.items() if i in nodes]
        return sorted(rows, key=lambda r: (min(r[2]), r[0].path))

    def affected(self, n, depth=3, sure=True, limit=4000):
        """what could break if n changes: [(distance, Node, why, line)], nearest first"""
        ids = set(self.starts(n))
        seen, level, out = set(ids), list(ids), []
        if n.id < 0:
            files = {n.file}
        else:
            files = set()
        for d in range(1, depth + 1):
            fresh = {}
            for src, dst, how, line, _ in self.into(level, sure):
                if src not in seen and src not in fresh:
                    fresh[src] = (dst, how, line)
            if files and d == 1:
                for f, line in self.db.execute("SELECT file, line FROM imports WHERE target=?", (n.file,)):
                    if -f not in seen and -f not in fresh:
                        fresh[-f] = (n.id, "imports", line)
            if not fresh:
                break
            nodes = self.many(list(fresh) + [v[0] for v in fresh.values()])
            for i, (dst, how, line) in fresh.items():
                if i in nodes:
                    out.append((d, nodes[i], SEEN_AS.get(how, how), line, nodes.get(dst) or n))
            seen |= set(fresh)
            level = list(fresh)
            if len(seen) > limit:
                break
        out.sort(key=lambda r: (r[0], r[1].test, r[1].path, r[1].line))
        return out

    def path(self, a, b, sure=True, most=12):
        """the shortest chain of links from a to b: ("forward" | "backward" | "any", [(Node, how, line)])"""
        for way in ("forward", "backward", "any"):
            got = self._walk(set(self.starts(a)), set(self.starts(b)), way, sure, most)
            if got:
                return way, got
        if sure:
            return self.path(a, b, False, most)
        return None, []

    def _walk(self, start, goal, way, sure, most):
        if start & goal:
            i = next(iter(start & goal))
            return [(self.node(i), "", 0)]
        back = {i: None for i in start}
        level = list(start)
        for _ in range(most):
            step = []
            if way in ("forward", "any"):
                step += [(s, d, how, line, "") for s, d, how, line, _lv in self.outof(level, sure)]
            if way in ("backward", "any"):
                step += [(d, s, how, line, "by") for s, d, how, line, _lv in self.into(level, sure)]
            level = []
            for s, d, how, line, by in step:
                if d not in back:
                    back[d] = (s, how, line, by)
                    level.append(d)
                    if d in goal:
                        chain = []
                        while d is not None:
                            prev = back[d]
                            chain.append((self.node(d), (prev[1], prev[3]) if prev else ("", ""), prev[2] if prev else 0))
                            d = prev[0] if prev else None
                        return chain[::-1]
            if not level or len(back) > 60000:
                return None
        return None

    def tests(self, n, depth=3):
        """the tests that reach n: [(distance, Node)]"""
        return [(d, x) for d, x, *_ in self.affected(n, depth) if x.test]

    # ---- files -----------------------------------------------------------------------------------------------------

    def outline(self, path):
        row = self.db.execute("SELECT id, lang, lines, intent FROM files WHERE path=?", (path,)).fetchone()
        return row, self.nodes("f.path=?", (path,), "d.start, d.stop DESC")

    def importers(self, path):
        return self.db.execute("SELECT f.path, i.line FROM imports i JOIN files f ON f.id=i.file JOIN files t ON t.id=i.target "
                               "WHERE t.path=? ORDER BY f.test, f.path", (path,)).fetchall()

    def imported(self, path):
        return self.db.execute("SELECT t.path, i.line FROM imports i JOIN files f ON f.id=i.file JOIN files t ON t.id=i.target "
                               "WHERE f.path=? ORDER BY i.line", (path,)).fetchall()

    # ---- the shape of the whole ------------------------------------------------------------------------------------

    def hubs(self, limit=20, tests=False):
        """the definitions most other code leans on: [(Node, places that use it, files that use it)]"""
        rows = self.db.execute(
            "SELECT l.dst, COUNT(DISTINCT CASE l.src WHEN 0 THEN -l.file ELSE l.src END), COUNT(DISTINCT l.file) FROM links l "
            "JOIN files f ON f.id=l.file WHERE l.level=2" + ("" if tests else " AND f.test=0") +
            " GROUP BY l.dst ORDER BY 2 DESC, 3 DESC LIMIT ?", (limit * 3,)).fetchall()
        nodes = self.many([r[0] for r in rows])
        out = [(nodes[i], a, b) for i, a, b in rows if i in nodes and (tests or not nodes[i].test)]
        return out[:limit]

    def edges_of_files(self):
        """{(file, file): weight} between files, calls and imports together"""
        w = Counter()
        for a, b, n in self.db.execute("SELECT l.file, d.file, COUNT(*) FROM links l JOIN defs d ON d.id=l.dst "
                                       "WHERE l.level=2 AND l.file<>d.file GROUP BY l.file, d.file"):
            w[(min(a, b), max(a, b))] += min(n, 12)
        for a, b in self.db.execute("SELECT file, target FROM imports WHERE file<>target"):
            w[(min(a, b), max(a, b))] += 2
        return w

    def areas(self):
        """The parts the codebase falls into: [{"name", "files": [paths], "lines", "hubs": [names]}], biggest first.
        Files that call and import one another most end up together (Louvain's method, done here)."""
        stamp = self.p.get("built", "0")
        kept = self.p.get("areas")
        if kept:
            kept = json.loads(kept)
            if kept["stamp"] == stamp:
                return kept["areas"]
        files = {i: (p, ln, t) for i, p, ln, t in self.db.execute("SELECT id, path, lines, test FROM files")}
        group = louvain(list(files), self.edges_of_files())
        # a file nothing links to goes with its folder
        size = Counter(group.values())
        by_dir = defaultdict(Counter)
        for i, g in group.items():
            if size[g] > 1:
                by_dir[os.path.dirname(files[i][0])][g] += 1
        for i, g in list(group.items()):
            if size[g] == 1:
                d = os.path.dirname(files[i][0])
                while True:
                    if by_dir.get(d):
                        group[i] = by_dir[d].most_common(1)[0][0]
                        break
                    if not d:
                        group[i] = -1
                        break
                    d = os.path.dirname(d)
        parts = defaultdict(list)
        for i, g in group.items():
            parts[g].append(i)
        use = dict(self.db.execute("SELECT dst, COUNT(DISTINCT file*1000000+src) FROM links WHERE level=2 GROUP BY dst"))
        top = defaultdict(list)
        for i, name, qual, f, kind in self.db.execute("SELECT id, name, qual, file, kind FROM defs WHERE kind<>'const'"):
            if use.get(i, 0) and not files[f][2]:
                top[f].append((use[i], qual))
        out, names = [], Counter()
        for g, members in parts.items():
            paths = sorted(files[i][0] for i in members)
            hubs = list(dict.fromkeys(q for _, q in sorted((x for i in members for x in top[i]), key=lambda x: (-x[0], x[1]))))[:5]
            out.append(dict(files=paths, lines=sum(files[i][1] or 0 for i in members), hubs=hubs))
        out.sort(key=lambda a: (-a["lines"], a["files"][0]))
        for a in out:
            real = [x for x in a["files"] if not is_test(x)]
            name = folder_name(real or a["files"])
            if names[name] and a["hubs"]:
                name = f"{name} ({a['hubs'][0]})"
            names[name] += 1
            a["name"] = name if names[name] == 1 else f"{name} {names[name]}"
        self.p.set("areas", json.dumps(dict(stamp=stamp, areas=out)))
        return out

    def area_of(self):
        return {p: k for k, a in enumerate(self.areas()) for p in a["files"]}

    def bridges(self, limit=12):
        """links between areas: [(area, area, how many, one example (Node, Node))], strongest first"""
        at = self.area_of()
        count, example = Counter(), {}
        for a, b, src, dst in self.db.execute("SELECT f.path, g.path, CASE l.src WHEN 0 THEN -l.file ELSE l.src END, l.dst FROM links l "
                                              "JOIN files f ON f.id=l.file JOIN defs d ON d.id=l.dst JOIN files g ON g.id=d.file "
                                              "WHERE l.level=2 AND f.test=0 AND l.file<>d.file"):
            x, y = at.get(a), at.get(b)
            if x is not None and y is not None and x != y:
                count[(x, y)] += 1
                example.setdefault((x, y), (src, dst))
        names = [a["name"] for a in self.areas()]
        return [(names[x], names[y], n) + tuple(self.node(i) for i in example[(x, y)]) for (x, y), n in count.most_common(limit)]

    def cycles(self, limit=10):
        """files that import one another in a ring: [[paths]]"""
        graph = defaultdict(list)
        for a, b in self.db.execute("SELECT file, target FROM imports ORDER BY file, target"):
            graph[a].append(b)
        out = [c for c in components(graph) if len(c) > 1]
        names = dict(self.db.execute("SELECT id, path FROM files"))
        return sorted((sorted(names[i] for i in c) for c in out), key=lambda c: (-len(c), c))[:limit]

    def uncalled(self, limit=40):
        """functions nothing in the project is seen to call (a framework, a dynamic call or the outside world still might)"""
        rows = self.nodes("d.kind IN ('func','method') AND f.test=0 AND d.id NOT IN (SELECT dst FROM links) "
                          "AND d.name NOT IN (SELECT name FROM loose)", (), "(d.stop-d.start) DESC")
        out = []
        for n in rows:
            if n.name.startswith("__") or n.name in ("main", "init", "constructor", "setUp", "tearDown") or n.name.startswith("test"):
                continue
            if n.start < n.line:                               # decorated: something registers it
                continue
            if n.qual.split(".")[-2:-1] == [n.name]:           # a constructor: `new X` uses the class
                continue
            if re.match(r"on[a-z]", n.name) or n.name == "handler":     # a handler the page or the host runs
                continue
            if n.parent and n.kind == "func":
                continue
            out.append(n)
            if len(out) >= limit:
                break
        return out

    def untested(self, limit=15):
        """the hubs no test reaches within three steps"""
        return [(n, a, b) for n, a, b in self.hubs(60) if n.kind != "const" and not self.tests(n, 3)][:limit]

    def longest(self, limit=10):
        return self.nodes("d.kind IN ('func','method') AND f.test=0", (), "(d.stop-d.start) DESC LIMIT %d" % limit)

    def notes(self, tags=None, limit=200):
        sql = "SELECT f.path, n.line, n.tag, n.text FROM notes n JOIN files f ON f.id=n.file"
        args = []
        if tags:
            sql += f" WHERE n.tag IN ({','.join('?' * len(tags))})"
            args = list(tags)
        return self.db.execute(sql + " ORDER BY f.test, f.path, n.line LIMIT ?", args + [limit]).fetchall()

    # ---- what a change touches -------------------------------------------------------------------------------------

    def diff(self, rev="HEAD", depth=2):
        """What the work since `rev` touches: (changed definitions, affected rows, changed files the graph does not know)"""
        p = subprocess.run(["git", "-C", self.p.root, "diff", "--unified=0", "--no-color", "--no-ext-diff", "--relative", rev, "--"],
                           capture_output=True, text=True, errors="replace")
        if p.returncode:
            raise GitError(p.stderr.strip().split("\n")[0] or "git diff failed")
        changed, other, path = {}, [], None
        for line in p.stdout.split("\n"):
            if line.startswith("+++ "):
                path = line[6:].strip() if line[4:].startswith("b/") else None
                if path and not self.db.execute("SELECT 1 FROM files WHERE path=?", (path,)).fetchone():
                    other.append(path)
                    path = None
            elif path and line.startswith("@@"):
                m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
                if m:
                    a, n = int(m.group(1)), int(m.group(2) or 1)
                    for k in range(a, a + max(1, min(n, 2000))):
                        d = self.at(path, k)
                        if d:
                            changed[d.id] = d
        hit = {}
        for d in changed.values():
            for row in self.affected(d, depth):
                if row[1].id not in changed and (row[1].id not in hit or hit[row[1].id][0] > row[0]):
                    hit[row[1].id] = row
        return list(changed.values()), sorted(hit.values(), key=lambda r: (r[0], r[1].test, r[1].path, r[1].line)), other


def folder_name(paths):
    """a name for a set of files: the deepest folder that holds most of them"""
    count = Counter()
    for p in paths:
        parts = p.split("/")[:-1]
        for k in range(len(parts) + 1):
            count["/".join(parts[:k])] += 1
    best = max((d for d in count if count[d] >= 0.6 * len(paths)), key=lambda d: (d.count("/") + bool(d), count[d]), default="")
    if best:
        return best
    if len(paths) == 1:
        return paths[0]
    common = Counter(p.split("/")[0] for p in paths)
    return common.most_common(1)[0][0] if common else "top level"


def louvain(nodes, weights, rounds=12):
    """Louvain's method: {node: group}. Deterministic: nodes are taken in order, ties go to the smaller group."""
    nodes = sorted(nodes)
    links = {n: {} for n in nodes}
    for (a, b), w in weights.items():
        if a in links and b in links and a != b:
            links[a][b] = links[a].get(b, 0) + w
            links[b][a] = links[b].get(a, 0) + w
    final = {n: n for n in nodes}
    loops = {n: 0.0 for n in nodes}
    while True:
        total = sum(sum(v.values()) for v in links.values()) + 2 * sum(loops.values())
        if not total:
            return final
        degree = {n: sum(links[n].values()) + 2 * loops[n] for n in links}
        group = {n: n for n in links}
        mass = dict(degree)
        moved = False
        for _ in range(rounds):
            again = False
            for n in sorted(links):
                g = group[n]
                near = {}
                for m, w in links[n].items():
                    near[group[m]] = near.get(group[m], 0) + w
                mass[g] -= degree[n]
                best, gain = g, near.get(g, 0) - mass[g] * degree[n] / total
                for h in sorted(near):
                    score = near[h] - mass[h] * degree[n] / total
                    if score > gain + 1e-9:
                        best, gain = h, score
                mass[best] += degree[n]
                if best != g:
                    group[n] = best
                    again = moved = True
            if not again:
                break
        if not moved:
            return final
        final = {n: group[g] for n, g in final.items()}
        new = {g: {} for g in set(group.values())}
        loop2 = {g: 0.0 for g in new}
        for n, near in links.items():
            g = group[n]
            loop2[g] += loops[n]
            for m, w in near.items():
                h = group[m]
                if h == g:
                    loop2[g] += w / 2
                else:
                    new[g][h] = new[g].get(h, 0) + w
        links, loops = new, loop2


def components(graph):
    """Tarjan's strongly connected parts, without recursion"""
    index, low, on, stack, out, n = {}, {}, set(), [], [], 0
    for root in list(graph):
        if root in index:
            continue
        work = [(root, iter(graph.get(root, ())))]
        index[root] = low[root] = n
        n += 1
        stack.append(root)
        on.add(root)
        while work:
            v, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = n
                    n += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(graph.get(w, ()))))
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    part = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        part.append(w)
                        if w == v:
                            break
                    out.append(part)
    return out
