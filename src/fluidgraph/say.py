"""say.py - the graph's answers as short text: one fact a line, a place first, so an agent can open it directly"""

import re
from collections import OrderedDict

from .lvs import codemap as C
from .lvs import langs as L

LIMIT = 60                       # lines of one answer, unless more are asked for


def sig(n):
    return re.sub(r"^(?:export\s+|default\s+|public\s+|async\s+(?=def\b))+", "", n.sig) if n.sig else n.qual


def place(n, span=False):
    if n.id < 0:
        return n.path
    return f"{n.path}:{n.line}" + (f"-{n.stop}" if span and n.stop > n.line else "")


def line(n, span=True):
    if n.id < 0:
        return f"{n.path}  (file)"
    inside = n.qual.rsplit(".", 1)[0] if "." in n.qual else ""
    return f"{place(n, span)}  {sig(n)}" + (f"  (in {inside})" if inside else "")


def who(n):
    """a definition by name: what calls it is easier to read than its whole signature"""
    return f"{n.path}  top level" if n.id < 0 else n.qual


def cap(rows, limit, what="more"):
    if limit and len(rows) > limit:
        return rows[:limit] + [f"… {len(rows) - limit} {what} (--all shows them)"]
    return rows


def grouped(rows, limit):
    """[(Node, hows, lines, level)] as lines, one file after another"""
    by = OrderedDict()
    for n, hows, lines, level in rows:
        by.setdefault(n.path, []).append((n, hows, lines, level))
    out = []
    for path, items in by.items():
        for n, hows, lines, level in items:
            at = ",".join(map(str, lines[:6])) + ("…" if len(lines) > 6 else "")
            how = "" if hows == ["call"] else "  " + "+".join({"call": "calls", "new": "creates", "base": "extends", "ref": "uses"}.get(h, h) for h in hows)
            out.append(f"{path}:{at}  {'(top level)' if n.id < 0 else n.qual}{how}" + ("" if level == 2 else "  (likely)"))
    return cap(out, limit)


def loose(g, n, most=8):
    """one line on the calls of that name that the source text does not settle; empty when there are none"""
    rows = g.loose(n)
    if not rows:
        return ""
    at = [f"{p}:{ln}" for p, ln, _ in rows]
    return (f"may also mean it ({len(rows)} call{'s' * (len(rows) != 1)} of .{n.name} on an object of unknown class): " + ", ".join(at[:most] if most else at)
            + (f", … {len(at) - most} more" if most and len(at) > most else ""))


def likely(g, n, most=8):
    """one line on the uses that are likely but not certain; empty when there are none"""
    rows = g.likely(n)
    if not rows:
        return ""
    at = [f"{x.path}:{lines[0]} {'(top level)' if x.id < 0 else x.qual}" for x, _, lines, _ in rows]
    return f"likely to use it too ({many(len(at), 'place')}): " + ", ".join(at[:most] if most else at) + (f", … {len(at) - most} more" if most and len(at) > most else "")


def unsure(g, n, most=8):
    """the uses the source text does not settle: the likely ones, then the open ones"""
    return [x for x in (likely(g, n, most), loose(g, n, most)) if x]


def nothing(g, n):
    """what to say when no use is certain"""
    return f"nothing in this project is certain to use {n.qual}" if unsure(g, n) else f"nothing in this project is seen to use {n.qual}"


def explain(g, n, limit=12):
    out = [line(n)]
    if n.doc:
        out.append("  " + n.doc)
    if n.id < 0:
        row, defs = g.outline(n.path)
        out.append(f"  {len(defs)} definitions, imported by {len(g.importers(n.path))} files, imports {len(g.imported(n.path))}")
    area = next((a["name"] for a in g.areas() if n.path in a["files"]), None)
    if area:
        out.append(f"  area: {area}")
    kids = [k for k in g.nodes("d.parent=?", (n.id,), "d.line") if k.kind != "const"] if n.id > 0 else []
    if kids:
        out.append("  holds: " + ", ".join(k.name for k in kids[:30]) + (f", … {len(kids) - 30} more" if len(kids) > 30 else ""))
    up = [x for x in g.callees(n) if "base" in x[1]]
    if up:
        out.append("  extends: " + ", ".join(x[0].qual for x in up))
    into = g.callers(n)
    down = [x for x in into if "base" in x[1]]
    if down:
        out.append("  extended by: " + ", ".join(x[0].qual for x in down[:12]) + (f", … {len(down) - 12} more" if len(down) > 12 else ""))
    real, test = [x for x in into if not x[0].test], [x for x in into if x[0].test]
    out.append(f"  used in {len(real)} place{'s' * (len(real) != 1)}" + (f" and {len(test)} test{'s' * (len(test) != 1)}" if test else ""))
    out += ["    " + x for x in grouped(real, limit)]
    out += ["  " + x for x in unsure(g, n, 4)]
    calls = [x for x in g.callees(n) if x[1] != ["base"]]
    if calls:
        out.append(f"  uses {len(calls)}")
        out += ["    " + f"{place(x[0])}  {x[0].qual}" for x in calls[:limit]] + ([f"    … {len(calls) - limit} more"] if len(calls) > limit else [])
    for ln, tag, text in g.db.execute("SELECT line, tag, text FROM notes WHERE file=? AND line BETWEEN ? AND ? ORDER BY line LIMIT 6",
                                      (n.file, n.start, n.stop)):
        out.append(f"  {tag} (line {ln}): {text}")
    return out


def many(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def affected(n, rows, limit):
    out = [f"changing {n.qual} reaches {many(len([r for r in rows if not r[1].test]), 'place')} and {many(len([r for r in rows if r[1].test]), 'test')}"]
    last = None
    real = [r for r in rows if not r[1].test]
    body = []
    for d, x, why, ln, dst in real:
        if d != last:
            body.append({1: "directly:"}.get(d, f"{d} steps away:"))
            last = d
        body.append(f"  {x.path}:{ln}  {'(top level)' if x.id < 0 else x.qual}  {why} {dst.qual if dst.id > 0 else dst.path}")
    out += cap(body, limit)
    tests = OrderedDict()
    for d, x, *_ in rows:
        if x.test:
            tests.setdefault(x.path, []).append("" if x.id < 0 else x.qual)
    if tests:
        out.append(f"tests that reach it ({many(len(tests), 'file')}):")
        out += cap([f"  {p}  {', '.join([q for q in qs if q][:6])}" + (f", … {len(qs) - 6} more" if len(qs) > 6 else "") for p, qs in tests.items()],
                   max(10, limit // 3) if limit else 0)
    return out


def path(way, chain):
    if not chain:
        return ["no chain of links joins them"]
    word = {"forward": "calls down to", "backward": "is reached from", "any": "is joined to"}[way]
    out = [f"{chain[0][0].qual} {word} {chain[-1][0].qual} in {len(chain) - 1} step{'s' * (len(chain) != 2)}:"]
    say = {"call": "calls", "new": "creates", "base": "extends", "ref": "uses"}
    for k, (n, how, ln) in enumerate(chain):
        kind, by = how if isinstance(how, tuple) else (how, "")
        verb = say.get(kind, kind)
        step = "" if not k else (f"<- {verb} the one above, line {ln}: " if by else f"-> {verb} at line {ln}: ")
        out.append("  " + step + line(n, False))
    return out


def outline(path_, row, defs):
    out = [f"{path_}: {row[2]:,} lines" + (f". {row[3]}" if row[3] else "")]
    depth = {}
    for n in defs:
        depth[n.id] = depth.get(n.parent, -1) + 1
        if n.kind == "const" and depth[n.id]:
            continue
        out.append(f"{'  ' * (depth[n.id] + 1)}{n.line}-{n.stop}  {sig(n)}")
    return out


# ---- lvs's map of the whole ------------------------------------------------------------------------------------------

BUDGET, COLLAPSE = 4000, 60
FOLDER_INDEX = ("__init__.py", "index.ts", "index.tsx", "index.js", "index.jsx", "index.mjs", "mod.ts", "mod.rs", "lib.rs", "main.rs", "doc.go",
                "package-info.java", "index.php", "README.md")


def cut(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


def file_rows(p, paths=None):
    rows = p.db.execute("SELECT f.path, f.intent, f.bytes, MIN(q.id), MAX(q.id) FROM files f LEFT JOIN pieces q ON q.file=f.id GROUP BY f.id "
                        "ORDER BY f.path").fetchall()
    return rows if paths is None else [r for r in rows if r[0] in paths]


def shared(paths):
    common = []
    for level in zip(*(x.split("/")[:-1] for x in paths)):
        if len(set(level)) > 1:
            break
        common.append(level[0])
    return "".join(x + "/" for x in common)


def listing(rows, root, budget=BUDGET):
    """files, or with many of them each top folder, in the most detail that fits the budget"""
    groups = OrderedDict()
    for r in rows:
        rel = r[0][len(root):]
        key = rel.split("/")[0] + "/" if len(rows) > COLLAPSE and "/" in rel else rel
        groups.setdefault(key, []).append(r)
    items = []
    for key, members in groups.items():
        if key.endswith("/"):
            first = next((m for name in FOLDER_INDEX for m in members if m[0] == root + key + name), None) or next((m for m in members if m[1]), members[0])
            items.append((key, f" ({len(members)} files, {sum(m[2] for m in members) / 1000:,.0f} KB)", first[1], None))
        else:
            m = members[0]
            items.append((key, "", m[1], (m[3], m[4])))
    for folder, file, numbers in ((80, 80, True), (60, 60, False), (60, 0, False), (40, 0, False)):
        out, bare = [], []
        for name, size, intent, nums in items:
            width = folder if nums is None else file
            if nums is not None and not width:
                bare.append(name)
                continue
            out.append(f"  {name}{size}" + (f": {cut(intent, width)}" if intent else "")
                       + (f" -> pieces {nums[0]}-{nums[1]}" if numbers and nums and nums[0] else ""))
        if bare:
            out.append("  " + ", ".join(bare))
        text = "\n".join(out)
        if len(text.encode()) <= budget:
            return text
    kept, size = [], 0
    for x in out:
        x = cut(x, 900)
        size += len(x.encode()) + 1
        if size > budget:
            kept.append(f"  … {len(out) - len(kept)} more: `files <folder>` opens one")
            break
        kept.append(x)
    return "\n".join(kept)


def the_map(p, g, name):
    rows = file_rows(p)
    c = p.counts()
    root = shared([r[0] for r in rows])
    kinds = ", ".join(f"{L.BY_KEY[k].name if k in L.BY_KEY else 'Python'} {n}" for k, n in c["langs"].most_common())
    out = [f"{name}: {c['files']:,} files ({kinds}), {c['lines']:,} lines, {c['defs']:,} definitions, {c['sure']:,} links, "
           f"{c['pieces']:,} exact numbered pieces." + (f" Paths are inside {root}" if root else ""), listing(rows, root, 2600)]
    areas = g.areas()
    if len(areas) > 1:
        out.append("Areas (files that work together): " + "; ".join(
            f"{a['name']} ({len(a['files'])} files" + (f": {', '.join(a['hubs'][:3])}" if a["hubs"] else "") + ")" for a in areas[:12]))
    hubs = g.hubs(10)
    if hubs:
        out.append("Most used: " + ", ".join(f"{n.qual} ({a})" for n, a, _ in hubs))
    out.append("Look up: files <folder> | find <words> | get <piece numbers> | def, callers, callees, affected, path, explain <name> | ask <question>")
    return "\n".join(out) + "\n"


def files(p, folder, page=1):
    rows = file_rows(p)
    want = folder.strip().strip("/")
    want = "" if want == "." else want
    got = [r for r in rows if ("/" not in r[0] if not want else r[0] == want or r[0].startswith(want + "/") or ("/" + want + "/") in ("/" + r[0]))]
    if not got:
        return f"no files under {folder}\n"
    root = shared([r[0] for r in got]) if len(got) > COLLAPSE else ""
    body = listing(got, root, 10 ** 9).split("\n")
    pages, size = [[]], 0
    for x in body:
        if pages[-1] and size + len(x.encode()) > BUDGET:
            pages.append([])
            size = 0
        pages[-1].append(x)
        size += len(x.encode()) + 1
    n = max(1, min(page, len(pages)))
    return (f"{want or 'top level'}: {len(got)} files" + (f", inside {root}" if root else "") + (f", page {n} of {len(pages)}" if len(pages) > 1 else "")
            + "\n" + "\n".join(pages[n - 1]) + ("\n" if n == len(pages) else f"\n  (more: page {n + 1})\n"))


def forms(q):
    parts = re.findall(r"[a-z0-9]+", q.lower())
    joined = "".join(parts)
    return joined, {x for x in parts if len(x) >= 3 and x != joined}


def find(p, words, within=None):
    """Each word gets its own short list of pieces, with the line that mentions it and the definition it sits in"""
    keep = None
    if within is not None:
        want = "" if within.strip() in (".", "") else within.strip().strip("/")
        ids = [i for i, x in p.db.execute("SELECT id, path FROM files") if not want or x == want or x.startswith(want + "/")
               or ("/" + want + "/") in ("/" + x) or x.endswith("/" + want)]
        keep = set()
        for i in ids:
            keep.update(k for k, in p.db.execute("SELECT id FROM pieces WHERE file=?", (i,)))
    exact, partial, use = {}, {}, {}

    def hold(form):
        got = p.starting(form)
        return got if keep is None else got & keep
    for q in words:
        whole, parts = forms(q)
        exact[q] = hold(whole) if whole else set()
        partial[q] = set().union(*(hold(x) for x in parts)) - exact[q] if parts else set()
        use[q] = [whole] if exact[q] else sorted(parts)
    per = 15 if len(words) == 1 else 4
    out = []
    for q in words:
        got = exact[q] or partial[q]
        if not got:
            out.append(f"{q}: nothing mentions it" + (f" in {within}" if within else ""))
            continue
        best = sorted(got, key=lambda k: (-sum(k in exact[o] for o in words), k))[:per]
        out.append(f"{q}: {len(got)} piece{'s' * (len(got) != 1)}" + ("" if exact[q] else " (only parts of the word match)")
                   + (f", first {per}" if len(got) > per else ""))
        for k, (path_, a, b, text) in p.pieces(best).items():
            at, shown = 0, ""
            for i, ln in enumerate(C.lines_of(text)):
                if any(w.startswith(f) for f in use[q] for w in C.words_of(ln, ())):
                    at, shown = i, ln.strip()
                    break
            owner = p.db.execute("SELECT d.qual, d.line FROM defs d JOIN files f ON f.id=d.file WHERE f.path=? AND d.start<=? AND d.stop>=? AND "
                                 "d.kind<>'const' ORDER BY d.start DESC LIMIT 1", (path_, a + at, a + at)).fetchone()
            out.append(f"  {k:>6}  {path_}:{a + at}  {cut(shown, 110)}" + (f"  (in {owner[0]})" if owner and owner[1] != a + at else ""))
    return "\n".join(out) + "\n"


def get(p, numbers):
    got = p.pieces(numbers)
    out = [f"--- {path_}:{a}-{b} (piece {k}) ---\n" + text + ("" if text.endswith("\n") else "\n") for k, (path_, a, b, text) in got.items()]
    lost = [k for k in numbers if k not in got]
    if lost:
        out.append(f"no piece {', '.join(map(str, lost))} (a piece gets a new number when its file changes: `find` gives the new one)\n")
    return "".join(out)


def source(p, n):
    """a definition's exact code"""
    text = "".join(p.lines(n.path, n.start, n.stop))
    return f"--- {n.path}:{n.start}-{n.stop} ---\n" + text + ("" if text.endswith("\n") else "\n")
