"""githook.py - keep the graph up to date after every commit, checkout and merge"""

import os
import stat
import subprocess

from . import assistants

EVENTS = ("post-commit", "post-checkout", "post-merge")
START, END = "# >>> fluidgraph >>>", "# <<< fluidgraph <<<"


def folder(root):
    p = subprocess.run(["git", "-C", root, "rev-parse", "--git-path", "hooks"], capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"fluidgraph: {root} is not a git repository")
    return os.path.abspath(os.path.join(root, p.stdout.strip()))


def strip(text):
    out, skip = [], False
    for ln in text.split("\n"):
        if ln.strip() == START:
            skip = True
        elif ln.strip() == END:
            skip = False
        elif not skip:
            out.append(ln)
    return "\n".join(out)


def run(args):
    from . import store
    root = os.path.abspath(args.root) if args.root else (store.find_root(".") or os.getcwd())
    where = folder(root)
    cmd = assistants.line_of(assistants.command(True) + ["update", root, "-q"])
    block = f"{START}\n({cmd} >/dev/null 2>&1 &)\n{END}\n"
    for event in EVENTS:
        path = os.path.join(where, event)
        text = assistants.read(path) or ""
        have = START in text
        if args.action == "status":
            print(f"{event}: {'installed' if have else 'not installed'}")
            continue
        clean = strip(text)
        if args.action == "install":
            if text and not text.startswith("#!"):
                print(f"{event}: {path} is not a script this can add to; left alone")
                continue
            if text and "sh" not in text.split("\n")[0]:
                print(f"{event}: {path} is not a shell script; add this line yourself: {cmd}")
                continue
            clean = clean.rstrip("\n") + "\n" if clean.strip() else "#!/bin/sh\n"
            # before any `exit` the hook ends with
            lines = clean.split("\n")
            assistants.write(path, "\n".join(lines[:1]) + "\n" + block + "\n".join(lines[1:]))
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            print(f"{event}: installed")
        elif have:
            if clean.strip() in ("", "#!/bin/sh"):
                os.remove(path)
            else:
                assistants.write(path, clean)
            print(f"{event}: removed")
    return 0
