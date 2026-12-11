"""report.py - REPORT.md: the codebase on a page or two, for a person or an agent that has never seen it"""

import time

from . import say
from .lvs import langs as L


def report(p, g, name):
    c = p.counts()
    kinds = ", ".join(f"{L.BY_KEY[k].name if k in L.BY_KEY else 'Python'} {n}" for k, n in c["langs"].most_common())
    out = [f"# {name}", "",
           f"{c['files']:,} files ({kinds}), {c['lines']:,} lines, {c['defs']:,} definitions, {c['links']:,} links "
           f"({c['sure']:,} sure), {c['imports']:,} imports. Written {time.strftime('%d %B %Y, %H:%M')} by FluidGraph, from the source alone: "
           "no model was used.", ""]
    areas = g.areas()
    out += ["## Areas", "", "Files that call and import one another most. Start here.", "",
            "| Area | Files | Lines | Most used there |", "|---|---:|---:|---|"]
    for a in areas[:20]:
        out.append(f"| {a['name']} | {len(a['files'])} | {a['lines']:,} | {', '.join(f'`{h}`' for h in a['hubs'][:4])} |")
    if len(areas) > 20:
        out.append(f"| … {len(areas) - 20} smaller | {sum(len(a['files']) for a in areas[20:])} | {sum(a['lines'] for a in areas[20:]):,} | |")
    hubs = g.hubs(20)
    if hubs:
        out += ["", "## Hubs", "", "The definitions most other code leans on. A change here reaches furthest.", "",
                "| Definition | Where | Places that use it | Files |", "|---|---|---:|---:|"]
        out += [f"| `{n.qual}` | {n.path}:{n.line} | {a} | {b} |" for n, a, b in hubs]
    bridges = g.bridges(10)
    if bridges:
        out += ["", "## Where areas meet", "", "| From | To | Links | For example |", "|---|---|---:|---|"]
        out += [f"| {a} | {b} | {n} | `{x.qual if x.id > 0 else x.path}` → `{y.qual}` |" for a, b, n, x, y in bridges if x and y]
    rings = g.cycles(5)
    if rings:
        out += ["", "## Import rings", "", "Files that import one another in a circle.", ""]
        for r in rings:
            out.append(f"- {len(r)} files: " + ", ".join(r[:8]) + (", …" if len(r) > 8 else ""))
    bare = g.untested(12)
    if bare:
        out += ["", "## Hubs no test reaches", "", "Within three links of any test file.", ""]
        out += [f"- `{n.qual}` ({n.path}:{n.line}), used in {a} places" for n, a, _ in bare]
    idle = g.uncalled(15)
    if idle:
        out += ["", "## Functions nothing here is seen to call", "", "A framework, a dynamic call or an outside user still might.", ""]
        out += [f"- `{n.qual}` ({n.path}:{n.line}, {n.stop - n.start + 1} lines)" for n in idle]
    long = [n for n in g.longest(8) if n.stop - n.start > 60]
    if long:
        out += ["", "## Longest functions", ""]
        out += [f"- `{n.qual}` ({n.path}:{n.line}): {n.stop - n.start + 1} lines" for n in long]
    notes = g.notes(("TODO", "FIXME", "XXX", "HACK", "BUG", "WHY", "SAFETY", "WARNING", "IMPORTANT", "RATIONALE", "DECISION"), 25)
    if notes:
        out += ["", "## Notes left in the code", ""]
        out += [f"- **{tag}** {path}:{line}: {text}" for path, line, tag, text in notes]
    out += ["", "## Ask it", "", "```", f"fluidgraph explain {hubs[0][0].qual if hubs else '<name>'}", f"fluidgraph affected {hubs[0][0].qual if hubs else '<name>'}",
            'fluidgraph ask "where is ... decided?"', "```", ""]
    return "\n".join(out)


def summary(p, g, name):
    """what `build` prints when it is done"""
    c = p.counts()
    out = [f"{name}: {c['files']:,} files, {c['lines']:,} lines -> {c['defs']:,} definitions, {c['links']:,} links ({c['sure']:,} sure), "
           f"{c['pieces']:,} numbered pieces; {c['store'] / 1e6:,.1f} MB in {say.cut(p.path, 80)}"]
    if c["left_out"]:
        out.append(f"  left out: {c['left_out']} files that are generated, minified or not UTF-8 (`fluidgraph status` lists them)")
    return "\n".join(out)
