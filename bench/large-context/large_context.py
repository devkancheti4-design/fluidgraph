"""hybrid_test.py -- a large-context question with no assistant: "what reaches X within 3 call steps?" on scikit-learn
(about 3.2M tokens of code). Truth: the calls really made while its tests ran (truth/sklearn.json).
  FluidGraph   one lookup: `affected X --depth 3` (sure links)
  grep         the plain-search way, done perfectly and tirelessly: grep the name, take the function holding each
               match, grep those names, three rounds, at most 300 lookups. Counted: lookups, bytes of output, and what it ends with.
Targets: 40 non-test functions with 1..10 real callers, drawn with a fixed seed."""
import json, os, random, re, subprocess, sys, time
sys.path.insert(0, '../../src')
sys.dont_write_bytecode = True
from fluidgraph.store import Project
from fluidgraph.graph import Graph
W = os.environ.get('WORK', 'work')          # truth/sklearn.json, check/sklearn (built graph), dev/fgw.py (runs fluidgraph)
ROOT = W + '/check/sklearn'
calls = json.load(open(W + '/truth/sklearn.json'))['calls']
back = {}
for a, bs in calls.items():
    for b in bs:
        back.setdefault(b, set()).add(a)
g = Graph(Project(ROOT))
files = {}
for dp, dn, fn in os.walk(ROOT + '/sklearn'):
    dn[:] = [d for d in dn if d not in ('tests', '__pycache__')]
    for f in fn:
        if f.endswith('.py'):
            p = os.path.join(dp, f)
            files[os.path.relpath(p, ROOT)] = open(p, encoding='utf-8', errors='replace').read().split('\n')


def key(n):
    return '%s::%s' % (n.path, n.qual)


def truth(k, depth=3):
    seen, level = set(), {k}
    for _ in range(depth):
        nxt = set()
        for x in level:
            for y in back.get(x, ()):
                if y not in seen and y != k and '/tests/' not in y and not y.endswith('::<module>'):
                    nxt.add(y)
        seen |= nxt
        level = nxt
    return seen


def grep_bfs(n, depth=3):
    found, names, done, lookups, out = set(), {n.name}, set(), 0, 0
    for _ in range(depth):
        nxt = set()
        for name in sorted(names - done):
            if lookups >= 300:
                break
            done.add(name)
            lookups += 1
            pat = re.compile(r'\b%s\b' % re.escape(name))
            for path, lines in files.items():
                for i, ln in enumerate(lines, 1):
                    if pat.search(ln):
                        out += len('%s:%d:%s\n' % (path, i, ln))
                        x = g.at(path, i)
                        if x and x.id > 0 and x.line != i and key(x) != key(n):
                            if key(x) not in found:
                                found.add(key(x))
                                nxt.add(x.name)
        names = nxt
    return found, lookups, out


def prf(got, want):
    r = len(got & want)
    p = r / len(got) if got else 0
    q = r / len(want) if want else 0
    return p, q, (2 * p * q / (p + q) if p + q else 0)


defs = [n for n in g.nodes("f.test=0 AND d.kind IN ('func','method')") if 1 <= len(back.get(key(n), ())) <= 10]
random.Random('hybrid:2026-12-12').shuffle(defs)
rows = []
for n in defs[:40]:
    want = truth(key(n))
    if not want:
        continue
    fg = {key(x) for d, x, *_ in g.affected(n, 3) if x.id > 0 and not x.test}
    o = subprocess.run([sys.executable, '-I', W + '/dev/fgw.py', 'affected', '--depth', '3', '--', '%s:%d' % (n.path, n.line)],
                       cwd=ROOT, capture_output=True, text=True).stdout
    gr, lk, gb = grep_bfs(n)
    rows.append(dict(n=key(n), want=len(want), fg=prf(fg, want), fgb=len(o.encode()), gr=prf(gr, want), grl=lk, grb=gb))
    print('%-70s real %3d | FluidGraph F1 %.2f, 1 lookup, %6d B | grep F1 %.2f, %4d lookups, %8d B' % (
        key(n)[:70], len(want), rows[-1]['fg'][2], rows[-1]['fgb'], rows[-1]['gr'][2], lk, gb), flush=True)
m = lambda f: sum(f(r) for r in rows) / len(rows)
print('\n%d questions. FluidGraph: P %.2f R %.2f F1 %.2f, 1 lookup, %d bytes (%.0f tokens) each.' % (
    len(rows), m(lambda r: r['fg'][0]), m(lambda r: r['fg'][1]), m(lambda r: r['fg'][2]), m(lambda r: r['fgb']), m(lambda r: r['fgb']) / 4))
print('%d questions. grep x3:   P %.2f R %.2f F1 %.2f, %.0f lookups, %d bytes (%.0f tokens) each.' % (
    len(rows), m(lambda r: r['gr'][0]), m(lambda r: r['gr'][1]), m(lambda r: r['gr'][2]), m(lambda r: r['grl']), m(lambda r: r['grb']), m(lambda r: r['grb']) / 4))
json.dump(rows, open('results.json', 'w'))
