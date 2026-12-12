"""reach.py - which tests reach a definition, and how sure each one is.

A test reaches a definition when a chain of steps runs from the test to it. Four kinds of step:
  sure     a call the text names exactly (a sure link), or a pytest fixture the test takes by its parameter name
  likely   a call that is only likely to mean the definition
  loose    a call of the same method name whose object the text does not tell (the object is chosen at run time)
  text     a test, or a helper in a test file, whose text holds the definition's name (only as the first step)

Every test found gets an 8-bit word, and the TESTS law (laws.py) turns the word into 2 sure, 1 maybe, 0 leave out.
The route is the most trusted kind of step the test needs: SURE alone = sure, neither = likely, LOOSE alone = loose,
SURE and LOOSE together = text.

  bit 0 NEAR1  one step away, on its route
  bit 1 NEAR2  two steps away, on its route
  bit 2 SURE   } the route
  bit 3 LOOSE  }
  bit 4 IMP    the test's file imports the definition's file
  bit 5 TEXT   the test's own name or text holds the definition's name
  bit 6 ERR    the step into the definition sits in a raise statement or an except block
  bit 7 MANY   more than 30 tests are found"""

import ast
import os
import re
from collections import deque

DEPTH = 5             # steps followed back from the definition
MOST = 30000          # places visited, at most
LOOSE_MOST = 40       # a method name called loosely in more places than this says nothing about one method
FAN = 30
TEXT_MOST = 400       # a name held by more pieces than this is too common to read as a mention
NEAR1, NEAR2, SURE, LOOSE, IMP, TEXT, ERR, MANY = (1 << k for k in range(8))


def is_test_fn(n):
    return n.test and n.id > 0 and n.kind in ("func", "method") and n.name.lower().startswith("test")


class Reach:
    def __init__(self, g):
        self.g, self.db = g, g.db
        self._spans, self._params = {}, None

    # ---- the steps -------------------------------------------------------------------------------------------------

    def _links(self, ids, level):
        """[(who, line, file)] that reach any of ids by a link of this level exactly (2 sure, 1 likely)"""
        out = []
        ids = [i for i in ids if i > 0]
        for k in range(0, len(ids), 500):
            part = ids[k:k + 500]
            out += self.db.execute(f"SELECT dst, CASE src WHEN 0 THEN -file ELSE src END, line, file FROM links "
                                   f"WHERE level=? AND dst IN ({','.join('?' * len(part))})", [level] + part).fetchall()
        return out

    def _loose(self, nodes):
        """[(dst, who, line, file)]: calls of a method's name whose object the text does not tell"""
        out = []
        for n in nodes:
            if n.kind != "method" or n.name.startswith("__"):
                continue
            rows = self.db.execute("SELECT CASE src WHEN 0 THEN -file ELSE src END, line, file FROM loose WHERE name=?",
                                   (n.name,)).fetchall()
            if len(rows) <= LOOSE_MOST:
                out += [(n.id, w, ln, f) for w, ln, f in rows]
        return out

    def _fixtures(self, nodes):
        """[(dst, who, 0, file)]: test functions that take a helper of a test file by its parameter name"""
        out = []
        for n in nodes:
            if not n.test or n.id <= 0 or n.kind != "func" or n.name.lower().startswith("test"):
                continue
            here = n.path.rsplit("/", 1)[0] + "/" if "/" in n.path else ""
            shared = n.path.endswith("conftest.py")
            for t in self.params().get(n.name, ()):
                tid, tpath, tfile = t
                if tpath == n.path or (shared and tpath.startswith(here)):
                    out.append((n.id, tid, 0, tfile))
        return out

    def params(self):
        if self._params is None:
            got = {}
            for i, path, sig, file in self.db.execute(
                    "SELECT d.id, f.path, d.sig, d.file FROM defs d JOIN files f ON f.id=d.file "
                    "WHERE f.test=1 AND d.kind IN ('func', 'method') AND d.sig LIKE '%(%'"):
                m = re.search(r"\((.*)\)", sig or "", re.S)
                if not m:
                    continue
                for p in m.group(1).split(","):
                    p = p.strip().lstrip("*").split(":")[0].split("=")[0].strip()
                    if p.isidentifier() and p not in ("self", "cls"):
                        got.setdefault(p, []).append((i, path, file))
            self._params = got
        return self._params

    def mentions(self, n):
        """{def id: line}: definitions in test files whose text holds n's name as a whole word"""
        got = {}
        if n.id <= 0 or len(n.name) < 4:
            return got
        word = n.name.lower().replace("_", "")
        ids = self.g.p.holding(word) if word.isalpha() else []
        if not ids or len(ids) > TEXT_MOST:
            return got
        tests = {path for path, in self.db.execute("SELECT path FROM files WHERE test=1")}
        pat = re.compile(r"(?<![\w.])" + re.escape(n.name) + r"\b|\." + re.escape(n.name) + r"\b|[\"']" + re.escape(n.name) + r"[\"']")
        for path, a, _b, body in self.g.p.pieces(ids).values():
            if path not in tests:
                continue
            for m in pat.finditer(body):
                line = a + body.count("\n", 0, m.start())
                x = self.g.at(path, line)
                if x and x.id not in got:
                    got[x.id] = (line, x.file)
        return got

    # ---- error places ----------------------------------------------------------------------------------------------

    def spans(self, file):
        """the lines of a Python file that only run on an error: raise statements and except blocks"""
        got = self._spans.get(file)
        if got is None:
            got = self._spans[file] = set()
            row = self.db.execute("SELECT path FROM files WHERE id=?", (file,)).fetchone()
            if row and row[0].endswith(".py"):
                try:
                    with open(os.path.join(self.g.p.root, row[0]), encoding="utf-8", errors="replace") as f:
                        tree = ast.parse(f.read())
                except (OSError, SyntaxError, ValueError):
                    tree = None
                for x in ast.walk(tree) if tree else ():
                    if isinstance(x, ast.Raise):
                        got.update(range(x.lineno, (x.end_lineno or x.lineno) + 1))
                    elif isinstance(x, ast.ExceptHandler) and x.body:
                        got.update(range(x.body[0].lineno, (x.body[-1].end_lineno or x.body[-1].lineno) + 1))
        return got

    def on_error(self, line, file):
        return bool(line) and line in self.spans(file)

    # ---- the walk --------------------------------------------------------------------------------------------------

    def _walk(self, start, kinds, said=None):
        """{node id: (distance, entry on error)} for every place a chain of these kinds of step reaches start from"""
        seen = {i: (0, False) for i in start}
        level = list(start)
        first = next(iter(start))
        for d in range(1, DEPTH + 1):
            nodes = self.g.many(level)
            steps = []
            if d == 1 and said:
                steps += [(first, i, line, file) for i, (line, file) in said.items()]
            for lv in (2, 1):
                if lv in kinds:
                    steps += self._links(level, lv)
            if "loose" in kinds:
                steps += self._loose(nodes.values())
            steps += self._fixtures(nodes.values())
            fresh = {}
            steps.sort(key=lambda s: (seen[s[0]][1] if d > 1 else self.on_error(s[2], s[3])))
            for dst, who, line, file in steps:
                if who in seen or who in fresh:
                    continue
                err = seen[dst][1] if d > 1 else self.on_error(line, file)
                fresh[who] = (d, err)
            if not fresh:
                break
            seen.update(fresh)
            level = list(fresh)
            if len(seen) > MOST:
                break
        return seen

    def tests(self, n):
        """[(Node test, word)] for every test a chain of steps leads from to n"""
        start = set(self.g.starts(n))
        said = self.mentions(n)
        sure = self._walk(start, (2,))
        likely = self._walk(start, (2, 1))
        loose = self._walk(start, (2, 1, "loose"))
        text = self._walk(start, (2, 1, "loose"), said)
        nodes = self.g.many([i for i in text if i not in start])
        found = [x for x in nodes.values() if is_test_fn(x)]
        imp = {f for f, in self.db.execute("SELECT file FROM imports WHERE target=?", (n.file,))} if n.id > 0 else set()
        key = re.sub(r"^_+", "", n.name).lower() if n.id > 0 else ""
        out = []
        for x in found:
            if x.id in sure:
                d, err = sure[x.id]
                w = SURE
            elif x.id in likely:
                d, err = likely[x.id]
                w = 0
            elif x.id in loose:
                d, err = loose[x.id]
                w = LOOSE
            else:
                d, err = text[x.id]
                w = SURE | LOOSE
            w |= NEAR1 if d == 1 else NEAR2 if d == 2 else 0
            w |= IMP if x.file in imp or x.file == n.file else 0
            w |= TEXT if x.id in said or (len(key) >= 4 and key in x.name.lower()) else 0
            w |= ERR if err else 0
            w |= MANY if len(found) > FAN else 0
            out.append((x, w))
        out.sort(key=lambda r: (r[0].path, r[0].line))
        return out
