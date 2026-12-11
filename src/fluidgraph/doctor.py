"""doctor.py - look for problems with this installation"""

import json
import os
import platform
import shutil
import sqlite3
import sys

from . import __version__, laws


def run(args):
    bad = 0

    def say(ok, text, fix=""):
        nonlocal bad
        bad += not ok
        print(("ok   " if ok else "BAD  ") + text + (f"\n     {fix}" if not ok and fix else ""))
    say(True, f"fluidgraph {__version__}, Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, {platform.system()}")
    off = laws.intact()
    say(not off, "the four laws are the proven ones" if not off else f"the laws {', '.join(off)} were changed", "install FluidGraph again")
    exe = shutil.which("fluidgraph")
    say(bool(exe), f"the command is {exe}" if exe else "the command `fluidgraph` is not on your PATH",
        f"assistants will start it as `{sys.executable} -m fluidgraph` instead; `uv tool install` or `pipx install` puts it on the PATH")
    from . import store
    root = os.path.abspath(args.root) if args.root else store.find_root(".")
    if not root or not os.path.exists(os.path.join(root, store.HOME, "graph.db")):
        say(False, "no graph covers this folder", "fluidgraph build")
        return 1
    p = store.Project(root)
    fine = p.db.execute("PRAGMA quick_check").fetchone()[0]
    say(fine == "ok", f"the graph of {root} is sound" if fine == "ok" else f"the graph of {root} is damaged: {fine}", "fluidgraph clean, then fluidgraph build")
    c = p.counts()
    say(c["files"] > 0, f"it holds {c['files']:,} files, {c['defs']:,} definitions, {c['links']:,} links", "fluidgraph build in the folder that holds the code")
    fresh, gone, _ = p.changes()
    say(True, "it is up to date" if not fresh and not gone else f"{len(fresh) + len(gone)} files changed since; the next lookup reads them")
    from . import assistants
    for glob in (False, True):
        rec = assistants.Record(root, glob)
        for path, r in sorted(rec.files.items()):
            there = os.path.exists(path)
            say(there, f"{', '.join(r['by'])}: {path}", f"it is gone; fluidgraph install{' -g' if glob else ''} {' '.join(r['by'])}")
            if there and path.endswith(".json"):
                try:
                    with open(path, encoding="utf-8") as fh:
                        json.load(fh)
                except ValueError:
                    say(False, f"{path} is not valid JSON")
    return 1 if bad else 0
