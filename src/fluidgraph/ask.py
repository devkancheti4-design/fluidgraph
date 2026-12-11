"""ask.py - code understanding by law, without a model.

    ask(project, question) -> what the laws do with it

The eyes measure; the laws decide. For one question:
  1. the eyes list the pieces of code that hold its words, and write one 8-bit word about each (see);
  2. the REL law reads each word and gives the piece its level;
  3. the eyes work out an answer from the best piece (self_answer);
  4. the CTRL law reads one 8-bit word about the situation: 1, the answer stands and no model is needed; anything else, the
     question goes to the model together with the pieces at the top level (three at most)."""

import re
from collections import Counter

from .laws import CTRL, REL
from .lvs import codemap as C

TOP, HAND_MAX, WINDOW = 60, 3, (5, 10)
QUOTE = re.compile(r'"([^"]+)"')
DEFLINE = re.compile(r"^\s*(?:async\s+def|def|class)\s+([A-Za-z_]\w*)")
ASSIGN = re.compile(r"^([A-Z][A-Z0-9_]{2,})\s*(?::[^=\n]+)?=(?!=)\s*(.*)$")
NUMERIC = re.compile(r"^[\s\d.eE+\-*/()_xXa-fA-F]+$")
VALUE = re.compile(r"\b([A-Z][A-Z0-9_]{2,})\b[^=\n]{0,40}=(?!=)\s*(.*?)\s*;?\s*$")
NAMES = re.compile(r"`([^`\n]{2,80})`|\b([A-Za-z_][\w]*(?:(?:\.|::)[A-Za-z_]\w*)+)\b|\b([A-Za-z_]\w*)\(\)|\b([A-Za-z]+_\w+|_\w+)\b|\b([A-Za-z]+[a-z0-9][A-Z]\w*)\b")


def norm(text):
    t = re.sub(r"(?m)^[ \t]*(?:#+|//+|/\*+|\*+/|\*)[ \t]?", " ", text)
    t = t.replace('"""', " ").replace("'''", " ")
    return re.sub(r"\s+", " ", t).strip().lower()


def question_words(q):
    return sorted(C.words_of(q, C.STOP))


def quote_of(q):
    spans = QUOTE.findall(q)
    return max(spans, key=len).strip() if spans else ""


class Eyes:
    def __init__(self, project):
        self.p, self.db = project, project.db
        self.text, self.place, self._norm, self._lang = {}, {}, {}, {}

    def load(self, numbers):
        need = [k for k in numbers if k not in self.text]
        for k, (path, a, b, text) in self.p.pieces(need).items():
            self.text[k], self.place[k] = text, (path, a, b)

    def n(self, k):
        if k not in self._norm:
            self._norm[k] = norm(self.text[k])
        return self._norm[k]

    def python(self, k):
        return self.place[k][0].endswith((".py", ".pyi", ".pyw"))

    def definitions(self, k):
        """(line index in the piece, "def" or "assign", name, what it is set to) for every definition the piece starts"""
        out, lines = [], self.text[k].splitlines()
        if self.python(k):
            for i, ln in enumerate(lines):
                m = DEFLINE.match(ln)
                if m:
                    out.append((i, "def", m.group(1), None))
                    continue
                m = ASSIGN.match(ln)
                if m:
                    out.append((i, "assign", m.group(1), m.group(2).split("  #", 1)[0].split(" #", 1)[0].strip()))
            return out
        path, a, b = self.place[k]
        for line, name, kind in self.db.execute("SELECT d.line, d.name, d.kind FROM defs d JOIN files f ON f.id=d.file WHERE f.path=? AND "
                                                "d.line BETWEEN ? AND ? ORDER BY d.line", (path, a, b)):
            i = line - a
            m = VALUE.search(re.sub(r"\s*(?://|/\*|#).*$", "", lines[i])) if kind == "const" and i < len(lines) else None
            if m and m.group(1) == name:
                out.append((i, "assign", name, m.group(2)))
            else:
                out.append((i, "def", name, None))
        return out

    def see(self, q):
        """[(piece, REL word, question words it holds)], best first, and what the question is"""
        qw, quote = question_words(q), norm(quote_of(q))
        held = Counter()
        for w in qw:
            for k in self.p.holding(w):
                held[k] += 1
        ranked = sorted(held.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP]
        self.load([k for k, _ in ranked])
        levels = sorted({h for _, h in ranked}, reverse=True)
        top_n = sum(1 for _, h in ranked if levels and h == levels[0])
        out = []
        for k, h in ranked:
            if not quote:
                qrel = 0
            else:
                t = self.n(k)
                qrel = 3 if quote in t else 2 if quote[:40] in t else 1
            share = min(7, (7 * h) // max(1, len(qw)))
            pos = levels.index(h)
            rank = (0 if top_n == 1 else 1) if pos == 0 else 2 if pos == 1 else 3
            out.append((k, qrel | share << 2 | rank << 5 | int(bool(self.definitions(k))) << 7, h))
        return out, dict(words=qw, quote=quote)

    def quote_line(self, k, quote):
        if not quote:
            return None
        joined, starts = "", []
        for ln in self.text[k].splitlines():
            starts.append(len(joined))
            joined += norm(ln) + " "
        at = joined.find(quote)
        if at < 0:
            at = joined.find(quote[:40])
        return None if at < 0 else max(j for j, s in enumerate(starts) if s <= at)

    def self_answer(self, k, info):
        """The eyes' own answer from piece k: (text, kind): 0 nothing, 1 a definition, 2 a number, 3 another value"""
        lines, defs = self.text[k].splitlines(), self.definitions(k)
        if not defs:
            return None, 0
        pick = None
        qi = self.quote_line(k, info["quote"])
        if qi is not None:
            if lines[qi].lstrip().startswith(("#", "//", "/*", "*", "--")):
                after = [d for d in defs if d[0] >= qi]
                pick = after[0] if after else None
            elif self.python(k) and _in_docstring(lines, qi):
                before = [d for d in defs if d[0] <= qi]
                pick = before[-1] if before else None
            else:
                same = [d for d in defs if d[0] == qi]
                before = [d for d in defs if d[0] <= qi]
                pick = same[0] if same else (before[-1] if before else None)
        if pick is None:
            qw, best_s = set(info["words"]), -1
            for j, d in enumerate(defs):
                lo = defs[j - 1][0] + 1 if j else 0
                hi = defs[j + 1][0] if j + 1 < len(defs) else len(lines)
                s = len(qw & C.words_of("\n".join(lines[lo:hi]), C.STOP))
                if s > best_s:
                    pick, best_s = d, s
        i, kind, name, expr = pick
        path, a, _ = self.place[k]
        if kind == "def":
            return f"{name} — {path}:{a + i}", 1
        numeric = bool(expr) and bool(NUMERIC.match(expr)) and any(ch.isdigit() for ch in expr)
        return f"{name} = {expr} — {path}:{a + i}", 2 if numeric else 3


def _in_docstring(lines, i):
    n = sum(ln.count('"""') + ln.count("'''") for ln in lines[:i])
    return n % 2 == 1 or lines[i].lstrip().startswith(('"""', "'''", 'r"""', "r'''"))


def ctrl_word(levels, quote, holds, kind):
    """The CTRL word, bit 0 first: 0-1 the top piece's level (0..3); 2-3 how many pieces share it; 4 the question quotes
    something; 5 the top piece holds the whole quote; 6-7 the kind of answer the eyes found."""
    top = max(0, min(3, levels[0])) if levels else 0
    ntop = min(3, sum(1 for v in levels if v == levels[0])) if levels else 0
    return top | ntop << 2 | quote << 4 | holds << 5 | kind << 6


def decide(eyes, q):
    cands, info = eyes.see(q)
    r = sorted(cands, key=lambda c: (-REL[c[1]], -c[2], c[0]))
    levels = [REL[c[1]] for c in r]
    top = r[0][0] if r else None
    answer, kind = eyes.self_answer(top, info) if r else (None, 0)
    holds = int(bool(info["quote"]) and top is not None and info["quote"] in eyes.n(top))
    w = ctrl_word(levels, int(bool(info["quote"])), holds, kind)
    alone = CTRL[w] == 1 and bool(answer)
    hand = [c[0] for c, v in zip(r, levels) if v == levels[0]][:HAND_MAX] if r and levels[0] >= 1 else []
    return dict(alone=alone, answer=answer if alone else None, hand=hand, level=levels[0] if levels else 0, word=w, top=top, **info)


def piece_text(eyes, k, words, quote):
    """A handed piece: the lines around the quote, or around the line holding most of the question's words"""
    path, a, b = eyes.place[k]
    text = eyes.text[k]
    lines = text.splitlines(True)
    head = f"--- {path}:{a}-{b} (piece {k}) ---\n"
    size = WINDOW[0] + WINDOW[1] + 1
    if len(lines) <= size:
        return head + text.rstrip("\n") + "\n"
    i = eyes.quote_line(k, quote)
    if i is None:
        qw = set(words)
        i = max(range(len(lines)), key=lambda j: (len(qw & C.words_of(lines[j], C.STOP)), -j))
    lo = max(0, i - WINDOW[0])
    hi = min(len(lines), lo + size)
    lo = max(0, hi - size)
    return head + "".join(lines[lo:hi]).rstrip("\n") + f"\n(lines {a + lo}-{a + hi - 1}; `get {k}` prints all of piece {k})\n"


def names_in(text):
    """what looks like a name of the code in plain text, in order"""
    out = []
    for m in NAMES.finditer(text):
        name = next(g for g in m.groups() if g)
        name = name.strip().rstrip("()").strip()
        if re.fullmatch(r"[A-Za-z_][\w.:#]*", name) and len(name) > 2 and name not in out:
            out.append(name)
    return out


def places(graph, text, limit=5, capitals=False):
    """the definitions the text names, when the name means exactly one: [(name, Node)]"""
    out, seen = [], set()
    for name in (names_in(text) + (re.findall(r"\b[A-Z][A-Z0-9]{3,}\b", text) if capitals else []))[:40]:
        last = re.split(r"[.:#]+", name)[-1]
        got = [n for n in graph.named(name, tests=False) if n.kind != "const" or n.name == last]
        got = [n for n in got if n.name == last]
        if len(got) == 1 and got[0].id not in seen:
            seen.add(got[0].id)
            out.append((name, got[0]))
        if len(out) >= limit:
            break
    return out


def ask(project, q, graph=None):
    """One question, answered or handed on, as text"""
    eyes = Eyes(project)
    d = decide(eyes, q)
    if d["alone"]:
        return f"ANSWER (found by law in the code itself): {d['answer']}\n"
    out = []
    if graph is not None:
        for _, n in places(graph, q, capitals=True):
            out.append(f"{n.path}:{n.line}-{n.stop}  {n.sig}")
    if d["hand"]:
        out.append("PIECES most likely to hold the answer, exact:")
        out += [piece_text(eyes, k, d["words"], d["quote"]).rstrip("\n") for k in d["hand"]]
    elif not out:
        return "NO PIECE of this project holds those words. `map` shows what there is; `find <words>` searches it.\n"
    return "\n".join(out) + "\n"
