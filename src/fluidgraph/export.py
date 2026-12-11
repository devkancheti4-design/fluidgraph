"""export.py - the graph for other tools: JSON, GraphML, Graphviz, Mermaid, CSV, a wiki of Markdown pages"""

import csv
import io
import json
import os
import re
from collections import defaultdict
from xml.sax.saxutils import escape, quoteattr

HOW = {"call": "calls", "new": "creates", "base": "extends", "ref": "uses"}


def data(p, g, name):
    """the whole graph as plain data"""
    at = g.area_of()
    areas = g.areas()
    nodes, links = [], []
    for i, path, lang, lines, intent, test in p.db.execute("SELECT id, path, lang, lines, intent, test FROM files ORDER BY path"):
        nodes.append(dict(id=f"f{i}", kind="file", label=path, path=path, line=1, lang=lang, lines=lines, area=at.get(path, -1), test=bool(test),
                          doc=intent or ""))
    for n in g.nodes("1", (), "d.id"):
        nodes.append(dict(id=f"d{n.id}", kind=n.kind, label=n.qual, path=n.path, line=n.line, end=n.stop, signature=n.sig, doc=n.doc,
                          area=at.get(n.path, -1), test=bool(n.test)))
        links.append(dict(source=f"d{n.parent}" if n.parent else f"f{n.file}", target=f"d{n.id}", relation="contains", sure=True, line=n.line))
    for src, f, dst, how, level, line in p.db.execute("SELECT src, file, dst, how, level, line FROM links ORDER BY file, line"):
        links.append(dict(source=f"d{src}" if src else f"f{f}", target=f"d{dst}", relation=HOW.get(how, how), sure=level == 2, line=line))
    for f, t, line in p.db.execute("SELECT file, target, line FROM imports ORDER BY file, line"):
        links.append(dict(source=f"f{f}", target=f"f{t}", relation="imports", sure=True, line=line))
    return dict(format="fluidgraph/1", name=name, counts={k: v for k, v in p.counts().items() if k not in ("store", "langs")},
                areas=[dict(id=k, name=a["name"], files=len(a["files"]), lines=a["lines"], hubs=a["hubs"]) for k, a in enumerate(areas)],
                nodes=nodes, links=links)


def as_json(d):
    return json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n"


def as_graphml(d):
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
    for k in ("kind", "label", "path", "signature"):
        out.append(f'<key id="{k}" for="node" attr.name="{k}" attr.type="string"/>')
    out += ['<key id="line" for="node" attr.name="line" attr.type="int"/>', '<key id="area" for="node" attr.name="area" attr.type="int"/>',
            '<key id="relation" for="edge" attr.name="relation" attr.type="string"/>', '<key id="sure" for="edge" attr.name="sure" attr.type="boolean"/>',
            '<graph id="G" edgedefault="directed">']
    for n in d["nodes"]:
        out.append(f"<node id={quoteattr(n['id'])}>" + "".join(
            f'<data key="{k}">{escape(_xml(str(n[k])))}</data>' for k in ("kind", "label", "path", "line", "area", "signature") if n.get(k) not in (None, "")) + "</node>")
    for k, e in enumerate(d["links"]):
        out.append(f'<edge id="e{k}" source="{e["source"]}" target="{e["target"]}"><data key="relation">{e["relation"]}</data>'
                   f'<data key="sure">{str(e["sure"]).lower()}</data></edge>')
    return "\n".join(out + ["</graph>", "</graphml>"]) + "\n"


def _xml(text):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)


def file_links(d):
    """{(file id, file id): {relation: count}}: the graph folded to files"""
    home = {}
    by_path = {n["path"]: n["id"] for n in d["nodes"] if n["kind"] == "file"}
    for n in d["nodes"]:
        home[n["id"]] = by_path.get(n["path"])
    out = defaultdict(lambda: defaultdict(int))
    for e in d["links"]:
        a, b = home.get(e["source"]), home.get(e["target"])
        if a and b and a != b and e["relation"] != "contains":
            out[(a, b)][e["relation"]] += 1
    return out


def as_dot(d):
    label = {n["id"]: n["path"] for n in d["nodes"] if n["kind"] == "file"}
    out = ["digraph fluidgraph {", "  rankdir=LR; node [shape=box, fontsize=10];"]
    out += [f"  {i} [label={json.dumps(p)}];" for i, p in label.items()]
    for (a, b), how in sorted(file_links(d).items()):
        out.append(f"  {a} -> {b} [label={json.dumps(', '.join(f'{k} {v}' for k, v in sorted(how.items())))}];")
    return "\n".join(out + ["}"]) + "\n"


def as_mermaid(d, most=60):
    """areas and how much they use one another (a picture of the whole that still fits a page)"""
    area = {n["id"]: n["area"] for n in d["nodes"]}
    names = {a["id"]: a["name"] for a in d["areas"]}
    count = defaultdict(int)
    for e in d["links"]:
        a, b = area.get(e["source"], -1), area.get(e["target"], -1)
        if a != b and a in names and b in names and e["relation"] != "contains":
            count[(a, b)] += 1
    out = ["flowchart LR"]
    out += [f"  a{k}[\"{n.replace(chr(34), '')}\"]" for k, n in names.items()]
    out += [f"  a{a} -->|{n}| a{b}" for (a, b), n in sorted(count.items(), key=lambda x: -x[1])[:most]]
    return "\n".join(out) + "\n"


def as_csv(d):
    fh = io.StringIO()
    w = csv.writer(fh)
    label = {n["id"]: (n["label"], n["path"], n["line"]) for n in d["nodes"]}
    w.writerow(["from", "from_path", "from_line", "relation", "to", "to_path", "to_line", "at_line", "sure"])
    for e in d["links"]:
        a, b = label.get(e["source"]), label.get(e["target"])
        if a and b:
            w.writerow([a[0], a[1], a[2], e["relation"], b[0], b[1], b[2], e["line"], int(e["sure"])])
    return fh.getvalue()


def merge(graphs):
    """several projects' JSON graphs as one: every id gets its project's number, every path its project's name"""
    out = dict(format="fluidgraph/1", name=" + ".join(d["name"] for d in graphs), counts={}, areas=[], nodes=[], links=[])
    shift = 0
    for k, d in enumerate(graphs):
        for key, v in d.get("counts", {}).items():
            if isinstance(v, int):
                out["counts"][key] = out["counts"].get(key, 0) + v
        for a in d["areas"]:
            out["areas"].append(dict(a, id=a["id"] + shift, name=f"{d['name']}: {a['name']}"))
        for n in d["nodes"]:
            out["nodes"].append(dict(n, id=f"p{k}.{n['id']}", path=f"{d['name']}/{n['path']}", area=n["area"] + shift if n["area"] >= 0 else -1))
        for e in d["links"]:
            out["links"].append(dict(e, source=f"p{k}.{e['source']}", target=f"p{k}.{e['target']}"))
        shift += len(d["areas"])
    return out


def wiki(p, g, name, folder):
    """a page of Markdown for every area, with an index; returns how many pages were written"""
    os.makedirs(folder, exist_ok=True)
    areas, pages = g.areas(), []
    for k, a in enumerate(areas):
        slug = re.sub(r"[^a-z0-9]+", "-", a["name"].lower()).strip("-") or "area"
        pages.append((f"{k + 1:02d}-{slug[:50]}.md", a))
    index = [f"# {name}", "", f"{len(areas)} areas, written by FluidGraph from the source.", ""]
    for file, a in pages:
        index.append(f"- [{a['name']}]({file}): {len(a['files'])} files, {a['lines']:,} lines")
        out = [f"# {a['name']}", "", f"{len(a['files'])} files, {a['lines']:,} lines. [All areas](index.md)", ""]
        if a["hubs"]:
            out += ["## Most used", ""]
            for h in a["hubs"]:
                got = [n for n in g.named(h) if n.path in a["files"]][:1]
                for n in got:
                    out.append(f"- `{n.sig or n.qual}` ({n.path}:{n.line})" + (f": {n.doc}" if n.doc else ""))
            out.append("")
        out += ["## Files", ""]
        for path in a["files"]:
            row, defs = g.outline(path)
            top = [n for n in defs if not n.parent and n.kind != "const"]
            out.append(f"### {path}")
            out.append("")
            if row[3]:
                out += [row[3], ""]
            out += [f"- `{n.sig or n.qual}` (line {n.line})" + (f": {n.doc}" if n.doc else "") for n in top[:40]]
            if len(top) > 40:
                out.append(f"- … {len(top) - 40} more")
            out.append("")
        with open(os.path.join(folder, file), "w", encoding="utf-8") as fh:
            fh.write("\n".join(out))
    with open(os.path.join(folder, "index.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(index) + "\n")
    return len(pages) + 1
