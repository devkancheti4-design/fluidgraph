"""make_questions.py -- the questions of the plain-search test and their keys, from the answer-key traces (truth/*.json)
and the code itself. No model.

    python3 -I make_questions.py SRC_ROOT TRUTH_DIR OUT.json PKG [PKG ...]

SRC_ROOT/PKG/PKG is the code as the sessions see it (the folder holds the package folder). Two kinds of question per
package, 12 of each, drawn with a fixed seed:

callers  "which functions call T directly?"  Key: the functions whose code called T while the tests ran. Drawn only
         where every call in the project written with T's name ran in the tests (so a caller the tests never ran cannot
         be missing from the key), with 2 to 15 callers, every one a function or method. Half have a name defined more
         than once in the project, half a name defined once.
tests    "which tests exercise T?"  Key: the tests that ran (passed or failed) and entered T, in setup, call or
         teardown. 2 to 20 of them. Half are called directly by some test, half are reached only through other code.
"""
import ast, json, os, random, re, sys
from collections import defaultdict

SEED = 'grep:2026-12-12'
N = 12


def is_test(path):
    b = os.path.basename(path)
    return '/tests/' in path or '/test/' in path or b.startswith('test_') or b == 'conftest.py'


def index(root, pkg):
    """every def (file, qualname, short, line), every call site (file:line:col -> short name) of the package"""
    defs, sites = [], {}
    base = os.path.join(root, pkg)
    for d, _, fs in os.walk(os.path.join(base, pkg)):
        for f in sorted(fs):
            if not f.endswith('.py'):
                continue
            p = os.path.join(d, f)
            rel = os.path.relpath(p, base)
            try:
                tree = ast.parse(open(p, encoding='utf-8').read(), p)
            except (SyntaxError, UnicodeDecodeError, ValueError):
                continue

            def walk(node, prefix):
                for ch in ast.iter_child_nodes(node):
                    if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        q = prefix + ch.name
                        defs.append((rel, q, ch.name, ch.lineno))
                        walk(ch, q + '.')
                    elif isinstance(ch, ast.ClassDef):
                        walk(ch, prefix + ch.name + '.')
                    else:
                        walk(ch, prefix)
            walk(tree, '')
            for n in ast.walk(tree):
                if isinstance(n, ast.Call):
                    f_ = n.func
                    name = f_.id if isinstance(f_, ast.Name) else f_.attr if isinstance(f_, ast.Attribute) else None
                    if name:
                        sites['%s:%s:%s' % (rel, n.lineno, n.col_offset)] = name
    return defs, sites


def norm_caller(key):
    """a call inside a lambda or generator counts for the function it is written in"""
    path, q = key.split('::', 1)
    parts = [p for p in q.split('.') if not p.startswith('<')]
    return '%s::%s' % (path, '.'.join(parts)) if parts else '%s::<module>' % path


def build(root, truth_dir, pkg, rng):
    defs, sites = index(root, pkg)
    t = json.load(open(os.path.join(truth_dir, pkg + '.json')))
    executed = set(t['executed'])
    by_name = defaultdict(list)
    for d in defs:
        by_name[d[2]].append(d)
    defkeys = {'%s::%s' % (d[0], d[1]) for d in defs}
    classes = set()
    for d in defs:
        q = d[1].split('.')
        for i in range(1, len(q)):
            classes.add('%s::%s' % (d[0], '.'.join(q[:i])))
    callers_of = defaultdict(set)
    for caller, callees in t['calls'].items():
        for c in callees:
            callers_of[c].add(caller)
    name_sites = defaultdict(list)
    for k, name in sites.items():
        name_sites[name].append(k)
    ran = {k for k, v in t['outcome'].items() if v in ('passed', 'failed')}
    test_funcs = {k for k in defkeys if is_test(k.split('::')[0])}

    cand_callers, cand_tests = [], []
    for rel, q, short, line in defs:
        key = '%s::%s' % (rel, q)
        if is_test(rel) or short.startswith('__') or short.startswith('test'):
            continue
        # callers
        ns = name_sites.get(short, [])
        T = {norm_caller(c) for c in callers_of.get(key, ())}
        if ns and all(s in executed for s in ns) and 2 <= len(T) <= 15 and all(x in defkeys for x in T):
            cand_callers.append(dict(kind='callers', target=key, file=rel, qual=q, line=line,
                                     shared=len(by_name[short]) > 1, key=sorted(T)))
        # tests
        S = sorted(set(t['tests'].get(key, ())) & ran)
        if 2 <= len(S) <= 20:
            direct = any(norm_caller(c) in test_funcs or is_test(c.split('::')[0]) for c in callers_of.get(key, ()))
            cand_tests.append(dict(kind='tests', target=key, file=rel, qual=q, line=line, direct=direct, key=S))

    def draw(cands, flag):
        a = sorted([c for c in cands if c[flag]], key=lambda c: c['target'])
        b = sorted([c for c in cands if not c[flag]], key=lambda c: c['target'])
        rng.shuffle(a)
        rng.shuffle(b)
        return a[:N // 2] + b[:N - min(N // 2, len(a))], len(a), len(b)
    qc, ca, cb = draw(cand_callers, 'shared')
    used = {q['target'] for q in qc}
    qt, ta, tb = draw([c for c in cand_tests if c['target'] not in used], 'direct')
    print('%s: callers candidates %d shared + %d unique; tests candidates %d direct + %d indirect' % (pkg, ca, cb, ta, tb))
    run_files = sorted({k.split('::')[0] for k in t['outcome']})
    for q in qc + qt:
        q['pkg'] = pkg
    return qc + qt, dict(run_files=run_files, outcome=t['outcome'], defs=sorted(defkeys))


def main():
    root, truth_dir, out = sys.argv[1:4]
    rng = random.Random(SEED)
    qs, meta = [], {}
    for pkg in sys.argv[4:]:
        q, m = build(root, truth_dir, pkg, rng)
        qs += q
        meta[pkg] = m
    for i, q in enumerate(qs, 1):
        q['id'] = 'Q%02d' % i
    json.dump(dict(seed=SEED, questions=qs, meta=meta), open(out, 'w'), indent=1)
    for q in qs:
        print(q['id'], q['pkg'], q['kind'], q['target'], len(q['key']),
              'shared' if q.get('shared') else 'direct' if q.get('direct') else '')


if __name__ == '__main__':
    main()
