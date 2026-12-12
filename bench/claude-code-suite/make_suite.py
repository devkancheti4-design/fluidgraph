"""make_suite.py -- 32 fresh questions on scikit-learn, 8 of each kind, keys from what really ran while its tests ran:
  C  who calls X directly                 (callers, tests included; module level left out)
  E  what X calls directly                (callees inside scikit-learn)
  R  what reaches X within 3 calls        (non-test code)
  T  which tests run X                    (passed or failed tests; the earlier test's grader)
Drawn with seed suite:2026-12-12, leaving out every target used before (questions.json, reach_questions.json,
hybrid_sklearn.json); one target is used for one kind only. Picked blind to how any tool does on them."""
import json, os, random, sys
sys.path.insert(0, '../../src')
sys.dont_write_bytecode = True
from fluidgraph.store import Project
from fluidgraph.graph import Graph
W = os.environ.get('WORK', 'work')          # holds truth/sklearn.json and check/sklearn (a built graph)
T = json.load(open(W + '/truth/sklearn.json'))
calls, tests, outcome = T['calls'], T['tests'], T['outcome']
back = {}
for a, bs in calls.items():
    for b in bs:
        back.setdefault(b, set()).add(a)
used = {q['target'] for q in json.load(open('../plain-search/questions.json'))['questions']}
used |= {q['target'] for q in json.load(open('questions_reach.json'))['questions']}
used |= {r['n'] for r in json.load(open('../large-context/results.json'))}
g = Graph(Project(W + '/check/sklearn'))
defs = g.nodes("f.test=0 AND d.kind IN ('func','method')")
keys = {'%s::%s' % (n.path, n.qual) for n in g.nodes("d.kind IN ('func','method','class')")}
random.Random('suite:2026-12-12').shuffle(defs)


def reach(k):
    seen, level = set(), {k}
    for _ in range(3):
        nxt = {y for x in level for y in back.get(x, ()) if y not in seen and y != k and '/tests/' not in y and not y.endswith('::<module>')}
        seen |= nxt
        level = nxt
    return seen


def key_of(kind, k):
    if kind == 'C':
        s = {c for c in back.get(k, ()) if not c.endswith('::<module>') and c != k}
        return s if 2 <= len(s) <= 15 else None
    if kind == 'E':
        s = {c for c in calls.get(k, ()) if c in keys and c != k}
        return s if 2 <= len(s) <= 15 else None
    if kind == 'R':
        s = reach(k)
        return s if 2 <= len(s) <= 30 else None
    s = {t for t in tests.get(k, ()) if outcome.get(t) in ('passed', 'failed')}
    return s if 2 <= len(s) <= 20 else None


qs, taken, count = [], set(), {k: 0 for k in 'CERT'}
for n in defs:
    k = '%s::%s' % (n.path, n.qual)
    if k in used or k in taken:
        continue
    for kind in 'CERT':
        if count[kind] < 8:
            s = key_of(kind, k)
            if s:
                count[kind] += 1
                taken.add(k)
                qs.append(dict(id='%s%02d' % (kind, count[kind]), kind='tests' if kind == 'T' else 'callers', ask=kind,
                               pkg='sklearn', target=k, file=n.path, qual=n.qual, line=n.line, key=sorted(s)))
                break
    if all(v == 8 for v in count.values()):
        break
meta = {'sklearn': json.load(open('../plain-search/questions.json'))['meta']['sklearn']}
json.dump(dict(seed='suite:2026-12-12', questions=qs, meta=meta), open('questions_suite.json', 'w'), indent=1)
for q in qs:
    print(q['id'], q['target'][:80], len(q['key']))
