"""make_reach.py -- 12 fresh "what reaches X within 3 call steps" questions on scikit-learn for Claude Code.
Key: the non-test functions that really reached X within 3 calls while scikit-learn's tests ran (truth/sklearn.json).
Targets: non-test functions with 1..10 real direct callers and 2..30 within 3 steps, drawn with a fixed seed, leaving
out the 38 already used in the no-assistant test (hybrid_sklearn.json). Picked blind to how any tool does on them."""
import json, os, random, sys
sys.path.insert(0, '../../src')
sys.dont_write_bytecode = True
from fluidgraph.store import Project
from fluidgraph.graph import Graph
W = os.environ.get('WORK', 'work')
calls = json.load(open(W + '/truth/sklearn.json'))['calls']
back = {}
for a, bs in calls.items():
    for b in bs:
        back.setdefault(b, set()).add(a)
used = {r['n'] for r in json.load(open('../large-context/results.json'))}


def reach(k):
    seen, level = set(), {k}
    for _ in range(3):
        nxt = {y for x in level for y in back.get(x, ()) if y not in seen and y != k and '/tests/' not in y
               and not y.endswith('::<module>')}
        seen |= nxt
        level = nxt
    return seen


g = Graph(Project(W + '/check/sklearn'))
defs = [n for n in g.nodes("f.test=0 AND d.kind IN ('func','method')") if 1 <= len(back.get('%s::%s' % (n.path, n.qual), ())) <= 10]
random.Random('reach:2026-12-12').shuffle(defs)
qs = []
for n in defs:
    k = '%s::%s' % (n.path, n.qual)
    if k in used:
        continue
    want = reach(k)
    if 2 <= len(want) <= 30:
        qs.append(dict(id='R%02d' % (len(qs) + 1), kind='callers', pkg='sklearn', target=k, file=n.path, qual=n.qual,
                       line=n.line, key=sorted(want)))
    if len(qs) == 12:
        break
json.dump(dict(seed='reach:2026-12-12', questions=qs, meta={}), open('questions_reach.json', 'w'), indent=1)
for q in qs:
    print(q['id'], q['target'], len(q['key']))
