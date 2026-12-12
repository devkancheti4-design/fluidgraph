"""cli.py - the command line

Exit codes: 0 an answer; 1 something went wrong; 2 a wrong command line; 3 the name is defined in several places;
4 nothing found."""

import argparse
import json
import os
import sys
import time

from . import __version__

HELP = """\
build and keep
  build [PATH]          read a project and make its graph (.fluidgraph/, about a second per 5 MB of code)
  update                read what changed since (every lookup does this by itself)
  watch                 keep updating while you work
  status | check | doctor | clean

look up
  map                   the whole codebase on one page
  ask "QUESTION"        what the code itself answers, found by law; else the pieces most likely to hold the answer
  explain NAME          a definition: what it is, what uses it, what it uses
  def | callers | callees | affected | tests NAME
  path A B              how two things are connected
  importers | outline FILE
  hubs | areas | cycles | uncalled | notes
  diff [REV]            what your changes since REV (HEAD) reach, and the tests to run
  files FOLDER | find WORDS | get NAMES-or-PIECES | rebuild FOLDER

write out
  report [-o FILE]      REPORT.md          html [-o FILE]   a map to open in a browser
  export FORMAT         json graphml dot mermaid csv       wiki FOLDER      merge A.json B.json

assistants
  install [NAMES]       set up Claude Code, Codex, Cursor, Gemini CLI, Copilot and 30 more (`assistants` lists them)
  uninstall [NAMES]     take it all out again
  mcp                   serve the graph to an assistant over MCP
  git-hook install      update after every commit, checkout and merge

A NAME is a function, class or constant: name, Class.name, file.py:name or file.py:120. Add --json to most lookups for data,
--all for everything, --likely for links the law calls only likely."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.stderr.write(f"fluidgraph: {message}\n(fluidgraph --help lists the commands)\n")
        raise SystemExit(2)


def parser():
    ap = Parser(prog="fluidgraph", description="A graph of your codebase for coding assistants: made by law, without a model.",
                epilog=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, usage="fluidgraph COMMAND ...")
    ap.add_argument("--version", action="version", version=f"fluidgraph {__version__}")
    sub = ap.add_subparsers(dest="cmd", metavar="COMMAND", help="one of those below; `fluidgraph COMMAND --help` says more", required=True, parser_class=Parser)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", help="the project folder (default: found from the current folder)")

    def add(name, text, *args, parents=(), **kw):
        p = sub.add_parser(name, description=text, parents=[common, *parents], **kw)
        for a in args:
            names, opts = (a[:-1], a[-1]) if isinstance(a[-1], dict) else (a, {})
            p.add_argument(*names, **opts)
        return p
    look = argparse.ArgumentParser(add_help=False)
    look.add_argument("--json", action="store_true", help="the answer as JSON")
    look.add_argument("--all", action="store_true", help="every line of the answer")
    look.add_argument("--likely", action="store_true", help="also the links the law calls only likely")
    look.add_argument("--no-refresh", action="store_true", help="do not look for changed files first")
    quiet = argparse.ArgumentParser(add_help=False)
    quiet.add_argument("-q", "--quiet", action="store_true")

    add("build", "Read a project and make its graph.", ("path", dict(nargs="?", default=".")),
        ("--exclude", dict(nargs="*", default=None, metavar="NAME", help="files or folders to leave out (kept for later updates)")),
        ("--lang", dict(nargs="*", default=None, metavar="LANG", help="only these languages")),
        ("--jobs", dict(type=int, help="processes to read with")), ("--no-report", dict(action="store_true", help="do not write REPORT.md")),
        parents=[quiet])
    add("update", "Read what changed since the last time.", ("path", dict(nargs="?")), parents=[quiet])
    add("watch", "Keep the graph up to date while you work.", ("--every", dict(type=float, default=2.0, metavar="SECONDS")), parents=[quiet])
    add("status", "What the graph holds, and whether it is up to date.")
    add("check", "Exit 1 if the graph is not up to date or does not rebuild every file byte for byte.")
    add("doctor", "Look for problems with this installation.")
    add("clean", "Delete the project's graph (.fluidgraph/).")
    add("map", "The whole codebase on one page.", parents=[look])
    add("ask", "Ask about the code.", ("question", dict(nargs="+")), parents=[look])
    for name, text in (("explain", "What a definition is, what uses it, what it uses."), ("def", "Where a name is defined."),
                       ("callers", "What uses a definition."), ("callees", "What a definition uses."), ("tests", "The tests that reach a definition.")):
        add(name, text, ("name", dict(nargs="+")), parents=[look])
    add("affected", "What a change to a definition or file could break.", ("name", dict(nargs="+")),
        ("--depth", dict(type=int, default=3)), parents=[look])
    add("path", "How two things are connected.", ("a", {}), ("b", {}), parents=[look])
    add("importers", "The files that import a file.", ("file", {}), parents=[look])
    add("outline", "What a file defines.", ("file", {}), parents=[look])
    for name, text in (("hubs", "The definitions most other code leans on."), ("uncalled", "Functions nothing here is seen to call.")):
        add(name, text, ("--limit", dict(type=int, default=20)), parents=[look])
    add("areas", "The parts the codebase falls into.", parents=[look])
    add("cycles", "Files that import one another in a ring.", parents=[look])
    add("notes", "TODO, FIXME, WHY and other notes in comments.", ("tags", dict(nargs="*")), parents=[look])
    add("diff", "What your changes reach, and the tests to run.", ("rev", dict(nargs="?", default="HEAD")),
        ("--depth", dict(type=int, default=2)), parents=[look])
    add("files", "A folder's files.", ("folder", dict(nargs="?", default=".")), ("--page", dict(type=int, default=1)), parents=[look])
    add("find", "The numbered pieces that mention these words.", ("words", dict(nargs="+")),
        ("--in", dict(dest="within", metavar="FOLDER")), parents=[look])
    add("get", "The exact code of definitions (by name) or pieces (by number).", ("what", dict(nargs="+")), parents=[look])
    add("rebuild", "Write every file back, byte for byte, from the graph alone.", ("out", {}))
    add("report", "Write REPORT.md.", ("-o", "--out", {}))
    add("html", "Write the map as one web page that needs no internet.", ("-o", "--out", {}))
    add("export", "The graph for other tools.", ("format", dict(choices=("json", "graphml", "dot", "mermaid", "csv"))), ("-o", "--out", {}))
    add("wiki", "A page of Markdown for every area.", ("folder", dict(nargs="?", default="fluidgraph-wiki")))
    add("merge", "Join several exported JSON graphs into one.", ("graphs", dict(nargs="+")), ("-o", "--out", {}))
    for name, text in (("install", "Set up coding assistants."), ("uninstall", "Take FluidGraph out of coding assistants.")):
        p = add(name, text, ("names", dict(nargs="*", metavar="ASSISTANT", help="which ones (default: the ones found here); `all` for every one")),
                ("-g", "--global", dict(dest="glob", action="store_true", help="for all your projects, not only this one")),
                ("--dry-run", dict(action="store_true", help="say what would change, change nothing")))
        if name == "install":
            for part in ("skill", "mcp", "hooks"):
                p.add_argument(f"--no-{part}", action="store_true")
    add("assistants", "The coding assistants FluidGraph can set up.", ("--json", dict(action="store_true")))
    add("git-hook", "Update after every commit, checkout and merge.", ("action", dict(choices=("install", "remove", "status"))))
    add("hook", "(called by assistants)", ("assistant", {}), ("event", {}))
    add("mcp", "Serve the graph over MCP (stdio).")
    return ap


def open_graph(args, refresh=True):
    from . import graph, store
    p = store.Project(os.path.abspath(args.root)) if args.root else store.Project.find(".")
    if refresh and not getattr(args, "no_refresh", False):
        p.refresh()
    return p, graph.Graph(p)


def name_of(p):
    return p.get("name") or os.path.basename(p.root) or p.root


def as_dict(n):
    return dict(name=n.name, qual=n.qual, kind=n.kind, path=n.path, line=n.line, start=n.start, end=n.stop, signature=n.sig, doc=n.doc, test=bool(n.test))


def put(args, lines, data=None):
    if getattr(args, "json", False) and data is not None:
        print(json.dumps(data, ensure_ascii=False, indent=1))
    elif isinstance(lines, str):
        sys.stdout.write(lines)
    else:
        print("\n".join(lines))


def write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"wrote {path} ({len(text.encode()):,} bytes)")


# ---- commands --------------------------------------------------------------------------------------------------------

def do_build(args):
    from . import graph, report, store
    root = os.path.abspath(args.root or args.path)
    if not os.path.isdir(root):
        raise SystemExit(f"fluidgraph: {root} is not a folder")
    if root in (os.path.expanduser("~"), os.path.abspath(os.sep)):
        raise SystemExit(f"fluidgraph: {root} is not a project; name the project's folder")
    say = None if args.quiet else (lambda t: store.note(f"  {t} …"))
    p = store.Project(root, create=True)
    p.set("name", os.path.basename(root) or root)
    if args.exclude is not None:
        p.set("exclude", json.dumps(args.exclude))
    if args.lang is not None:
        from .lvs import langs as L
        bad = [x for x in args.lang if x not in L.BY_KEY and x != "python"]
        if bad:
            raise SystemExit(f"fluidgraph: unknown language {', '.join(bad)} (known: python, {', '.join(sorted(L.BY_KEY))})")
        p.set("langs", json.dumps(args.lang))
    done = p.update(full=True, jobs=args.jobs, say=say)
    p.db.execute("VACUUM")
    g = graph.Graph(p)
    if not done["read"]:
        print("no source files found here (FluidGraph reads Python, TypeScript, JavaScript, Go, Rust, Java, C, C++, C# and 23 more)")
        return 4
    if not args.no_report:
        with open(os.path.join(p.home, "REPORT.md"), "w", encoding="utf-8") as fh:
            fh.write(report.report(p, g, name_of(p)))
    if not args.quiet:
        print(report.summary(p, g, name_of(p)) + f" ({done['seconds']:.1f} s)")
        print("  next: `fluidgraph map`, or `fluidgraph install` to set up your coding assistants")


def do_update(args):
    if args.path:
        args.root = args.path
    p, _ = open_graph(args, refresh=False)
    done = p.update(say=None)
    if not args.quiet:
        print(f"{done['read']} files read, {done['removed']} removed, {done['relinked']} linked again ({done['seconds']:.2f} s)")


def do_watch(args):
    p, _ = open_graph(args, refresh=False)
    print(f"watching {p.root} (Ctrl-C stops)", flush=True)
    try:
        while True:
            done = p.update()
            if (done["read"] or done["removed"]) and not args.quiet:
                print(time.strftime("%H:%M:%S"), f"{done['read']} read, {done['removed']} removed, {done['relinked']} linked again "
                      f"({done['seconds']:.2f} s)", flush=True)
            time.sleep(max(0.3, args.every))
    except KeyboardInterrupt:
        print()


def do_status(args):
    p, g = open_graph(args, refresh=False)
    from . import report
    print(report.summary(p, g, name_of(p)))
    fresh, gone, _ = p.changes()
    print(f"  {'up to date' if not fresh and not gone else f'{len(fresh)} files changed and {len(gone)} gone since'}; "
          f"last built {time.strftime('%d %B %Y, %H:%M', time.localtime(float(p.get('built', 0))))}")
    left = json.loads(p.get("left_out", "{}"))
    for path, (_, why) in sorted(left.items())[:40]:
        print(f"  left out: {path} ({why})")
    return 0


def do_check(args):
    import hashlib
    import zlib
    p, g = open_graph(args, refresh=False)
    fresh, gone, _ = p.changes()
    bad = 0
    for i, path, sha in p.db.execute("SELECT id, path, sha FROM files").fetchall():
        h = hashlib.sha256()
        for (body,) in p.db.execute("SELECT body FROM pieces WHERE file=? ORDER BY a", (i,)):
            h.update(zlib.decompress(body))
        bad += h.hexdigest() != sha
    n = p.counts()["files"]
    print(f"{n - bad} of {n} files rebuild byte for byte; {len(fresh)} changed and {len(gone)} gone since the last build")
    return 1 if bad or fresh or gone else 0


def do_doctor(args):
    from . import doctor
    return doctor.run(args)


def do_clean(args):
    import shutil
    from . import store
    root = os.path.abspath(args.root) if args.root else store.find_root(".")
    if not root or not os.path.exists(os.path.join(root, store.HOME, "graph.db")):
        raise store.Missing(root or os.getcwd())
    home = os.path.join(root, store.HOME)
    kept = os.path.join(home, "installed.json")
    for name in os.listdir(home):
        path = os.path.join(home, name)
        if path != kept and name != ".gitignore":
            shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)
    if os.path.exists(kept):
        print(f"deleted the graph in {home}. Assistants set up here still call FluidGraph: `fluidgraph uninstall` takes it out.")
        return
    shutil.rmtree(home)
    print(f"deleted {home}")


def do_map(args):
    from . import say
    p, g = open_graph(args)
    put(args, say.the_map(p, g, name_of(p)), dict(name=name_of(p), counts=p.counts(), areas=g.areas()) if args.json else None)


def do_ask(args):
    from . import ask
    p, g = open_graph(args)
    for q in args.question:
        if len(args.question) > 1:
            print(f"# {q}")
        put(args, ask.ask(p, q, g))


def several(args, g, fn):
    """run a question for each name given; several definitions of one name are listed, not guessed"""
    from . import graph, say
    code = 0
    for name in args.name:
        try:
            fn(g.one(name))
        except graph.Ambiguous as e:
            if args.all:
                for n in e.nodes:
                    print(f"## {say.line(n)}")
                    fn(n)
                continue
            if args.json:
                print(json.dumps(dict(ambiguous=name, definitions=[as_dict(n) for n in e.nodes]), indent=1))
            else:
                print(f"{name} is defined in {len(e.nodes)} places. Name one as file:name or file:line (--all answers for each):")
                print("\n".join("  " + x for x in say.cap([say.line(n) for n in e.nodes], 30)))
            code = 3
    return code


def do_explain(args):
    from . import say
    p, g = open_graph(args)
    return several(args, g, lambda n: put(args, say.explain(g, n, 0 if args.all else 12), dict(
        as_dict(n), callers=[as_dict(x[0]) for x in g.callers(n)], callees=[as_dict(x[0]) for x in g.callees(n)]) if args.json else None))


def do_def(args):
    from . import graph, say
    p, g = open_graph(args)
    code = 0
    for name in args.name:
        got = g.named(name)
        if not got:
            raise graph.NotFound(name, g.near(name))
        put(args, say.cap([say.line(n) for n in got], 0 if args.all else 40), [as_dict(n) for n in got])
        code = code or (3 if len([n for n in got if not n.test]) > 1 else 0)
    return code


def do_callers(args, which="callers"):
    from . import say
    p, g = open_graph(args)

    def show(n):
        rows = getattr(g, which)(n, not args.likely)
        if which == "callees":
            rows = rows or g.callees(n, False)
            rows_out = [f"{say.place(x[0])}  {x[0].qual}" + ("" if x[3] == 2 else "  (likely)") for x in rows]
            put(args, say.cap(rows_out, 0 if args.all else 60) or [f"{n.qual} uses nothing in this project"], [as_dict(x[0]) for x in rows])
            return
        real, test = [x for x in rows if not x[0].test], [x for x in rows if x[0].test]
        out = say.grouped(real, 0 if args.all else 60)
        if test:
            out += say.grouped(test, 0) if args.all else [f"and {len(test)} tests in {len({x[0].path for x in test})} files"]
        maybe = say.unsure(g, n, 0 if args.all else 8)
        put(args, (out or [say.nothing(g, n)]) + (maybe[1:] if args.likely and g.likely(n) else maybe),
            [dict(as_dict(x[0]), at=x[2], how=x[1], sure=x[3] == 2) for x in g.callers(n, False)])
    return several(args, g, show)


def do_callees(args):
    return do_callers(args, "callees")


def do_tests(args):
    from . import laws, reach, say
    p, g = open_graph(args)
    r = reach.Reach(g)

    def show(n):
        found = [(x, laws.TESTS[w & 255]) for x, w in r.tests(n)]
        if args.all:
            found = [(x, max(v, 1)) for x, v in found]
        out, data = [], []
        for level, head in ((2, "sure"), (1, "maybe (reached only through a call chosen at run time, or it names it; open to check)")):
            by = {}
            for x, v in found:
                if v == level:
                    by.setdefault(x.path, []).append(x.qual)
            if by:
                out.append(head + ":")
                for path, qs in by.items():
                    more = 0 if args.all else max(0, len(qs) - 8)
                    out.append(f"  {path}  {', '.join(qs[:len(qs) - more])}" + (f", … {more} more" if more else ""))
        left = sum(1 for _, v in found if v < 1)
        if left:
            out.append(f"({left} more tests are only distantly connected; --all lists them)")
        out = say.cap(out, 0 if args.all else 40)
        data = [dict(as_dict(x), sure=v == 2) for x, v in found if v >= 1]
        put(args, out or [f"no test is seen to reach {n.qual}; tests built at run time are not seen, so search the tests for its name"], data)
    return several(args, g, show)


def do_affected(args):
    from . import say
    p, g = open_graph(args)

    def show(n):
        rows = g.affected(n, args.depth, not args.likely)
        maybe = say.unsure(g, n, 0 if args.all else 6)
        put(args, (say.affected(n, rows, 0 if args.all else 50) if rows else [say.nothing(g, n)]) + (maybe[1:] if args.likely and g.likely(n) else maybe),
            [dict(as_dict(x), distance=d, why=why, at=ln) for d, x, why, ln, _ in rows])
    return several(args, g, show)


def do_path(args):
    from . import say
    p, g = open_graph(args)
    way, chain = g.path(g.one(args.a), g.one(args.b), not args.likely)
    put(args, say.path(way, chain), dict(way=way, chain=[dict(as_dict(n), line_of_link=ln) for n, _, ln in chain]))
    return 0 if chain else 4


def one_file(p, g, path):
    from . import graph
    got = p.inside(path)
    if not got:
        near = [x for x, in p.db.execute("SELECT path FROM files WHERE path LIKE ? LIMIT 6", ("%" + os.path.basename(path) + "%",))]
        raise graph.NotFound(path, near)
    return got


def do_importers(args):
    p, g = open_graph(args)
    path = one_file(p, g, args.file)
    rows = g.importers(path)
    put(args, [f"{a}:{ln}" for a, ln in rows] or [f"no file of this project imports {path}"], [dict(path=a, line=ln) for a, ln in rows])


def do_outline(args):
    from . import say
    p, g = open_graph(args)
    path = one_file(p, g, args.file)
    row, defs = g.outline(path)
    put(args, say.outline(path, row, defs), [as_dict(n) for n in defs])


def do_hubs(args):
    p, g = open_graph(args)
    rows = g.hubs(args.limit)
    put(args, [f"{n.path}:{n.line}  {n.qual}  used in {a} places, {b} files" for n, a, b in rows] or ["no links yet"],
        [dict(as_dict(n), places=a, files=b) for n, a, b in rows])


def do_uncalled(args):
    p, g = open_graph(args)
    rows = g.uncalled(args.limit)
    put(args, [f"{n.path}:{n.line}  {n.qual}  {n.stop - n.start + 1} lines" for n in rows] or ["every function is called somewhere"], [as_dict(n) for n in rows])


def do_areas(args):
    p, g = open_graph(args)
    rows = g.areas()
    put(args, [f"{a['name']}: {len(a['files'])} files, {a['lines']:,} lines" + (f"; most used: {', '.join(a['hubs'])}" if a["hubs"] else "") for a in rows], rows)


def do_cycles(args):
    p, g = open_graph(args)
    rows = g.cycles(50)
    put(args, [f"{len(c)} files: " + " ".join(c) for c in rows] or ["no files import one another in a ring"], rows)


def do_notes(args):
    p, g = open_graph(args)
    rows = g.notes([t.upper() for t in args.tags], 100000 if args.all else 100)
    put(args, [f"{path}:{ln}  {tag}: {text}" for path, ln, tag, text in rows] or ["no notes"],
        [dict(path=path, line=ln, tag=tag, text=text) for path, ln, tag, text in rows])


def do_diff(args):
    from . import say
    p, g = open_graph(args)
    changed, rows, other = g.diff(args.rev, args.depth)
    if args.json:
        return put(args, [], dict(changed=[as_dict(n) for n in changed], affected=[dict(as_dict(x), distance=d, why=why) for d, x, why, _, _ in rows], other=other))
    if not changed:
        print("no definition changed" + (f" ({len(other)} changed files are outside the graph)" if other else ""))
        return 4
    print(f"changed ({len(changed)}):")
    print("\n".join("  " + x for x in say.cap([say.line(n) for n in changed], 0 if args.all else 40)))
    real = [r for r in rows if not r[1].test]
    tests = sorted({r[1].path for r in rows if r[1].test} | {n.path for n in changed if n.test})
    if real:
        print(f"reaches ({len(real)}):")
        print("\n".join("  " + x for x in say.cap([f"{x.path}:{ln}  {say.who(x)}  {why} {dst.qual}" for _, x, why, ln, dst in real], 0 if args.all else 40)))
    if tests:
        print(f"tests to run ({len(tests)} files):")
        print("\n".join("  " + x for x in say.cap(tests, 0 if args.all else 40)))


def do_files(args):
    from . import say
    p, _ = open_graph(args)
    put(args, say.files(p, args.folder, args.page))


def do_find(args):
    from . import say
    p, _ = open_graph(args)
    put(args, say.find(p, args.words, args.within))


def do_get(args):
    from . import graph, say
    p, g = open_graph(args)
    code, numbers = 0, [int(x) for x in args.what if x.isdigit()]
    if numbers:
        put(args, say.get(p, numbers))
    for name in (x for x in args.what if not x.isdigit()):
        try:
            put(args, say.source(p, g.one(name)))
        except graph.Ambiguous as e:
            print(f"{name} is defined in {len(e.nodes)} places. Name one as file:name or file:line:")
            print("\n".join("  " + x for x in say.cap([say.line(n) for n in e.nodes], 30)))
            code = 3
    return code


def do_rebuild(args):
    import zlib
    p, _ = open_graph(args, refresh=False)
    n = 0
    for i, path in p.db.execute("SELECT id, path FROM files").fetchall():
        target = os.path.join(args.out, path)
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        with open(target, "wb") as fh:
            for (body,) in p.db.execute("SELECT body FROM pieces WHERE file=? ORDER BY a", (i,)):
                fh.write(zlib.decompress(body))
        n += 1
    print(f"wrote {n} files into {args.out}")


def do_report(args):
    from . import report
    p, g = open_graph(args)
    write(args.out or os.path.join(p.home, "REPORT.md"), report.report(p, g, name_of(p)))


def do_html(args):
    from . import page
    p, g = open_graph(args)
    write(args.out or os.path.join(p.home, "map.html"), page.page(p, g, name_of(p)))


def do_export(args):
    from . import export
    p, g = open_graph(args)
    d = export.data(p, g, name_of(p))
    text = getattr(export, "as_" + args.format)(d)
    if args.out:
        write(args.out, text)
    else:
        sys.stdout.write(text)


def do_wiki(args):
    from . import export
    p, g = open_graph(args)
    print(f"wrote {export.wiki(p, g, name_of(p), args.folder)} pages into {args.folder}")


def do_merge(args):
    from . import export
    graphs = []
    for path in args.graphs:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        if not str(d.get("format", "")).startswith("fluidgraph/"):
            raise SystemExit(f"fluidgraph: {path} is not a graph made by `fluidgraph export json`")
        graphs.append(d)
    text = export.as_json(export.merge(graphs))
    if args.out:
        write(args.out, text)
    else:
        sys.stdout.write(text)


def do_install(args):
    from . import assistants
    return assistants.run(args, "install")


def do_uninstall(args):
    from . import assistants
    return assistants.run(args, "uninstall")


def do_assistants(args):
    from . import assistants
    return assistants.show(args)


def do_git_hook(args):
    from . import githook
    return githook.run(args)


def do_hook(args):
    from . import hooks
    return hooks.run(args.assistant, args.event)


def do_mcp(args):
    from . import mcp
    return mcp.main(args)


def main(argv=None):
    import sqlite3
    from . import graph, store
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    if args.cmd == "hook":                                # a hook must never get in anyone's way
        try:
            return do_hook(args)
        except Exception:
            return 0
    try:
        return globals()["do_" + args.cmd.replace("-", "_")](args) or 0
    except store.Missing as e:
        sys.stderr.write(f"fluidgraph: no graph covers {e}. Run `fluidgraph build` in the project's folder first.\n")
        return 1
    except graph.Ambiguous as e:
        from . import say
        print(f"{e.name} is defined in {len(e.nodes)} places. Name one as file:name or file:line:")
        print("\n".join("  " + x for x in say.cap([say.line(n) for n in e.nodes], 30)))
        return 3
    except graph.NotFound as e:
        print(f"nothing here is called {e.name}" + (f". Close: {', '.join(e.near)}" if e.near else ""))
        return 4
    except graph.GitError as e:
        sys.stderr.write(f"fluidgraph: git could not compare the work: {e}\n")
        return 1
    except (store.Busy, sqlite3.OperationalError) as e:
        sys.stderr.write(f"fluidgraph: the graph is in use or cannot be written ({e})\n")
        return 1
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except OSError:
            pass
        return 0
    except KeyboardInterrupt:
        return 130
    except OSError as e:
        sys.stderr.write(f"fluidgraph: {e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
