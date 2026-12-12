"""scale_bench.py -- FluidGraph vs graphify on 100 installed Python libraries, biggest to smallest, no model anywhere.

Per library: build time, graph size on disk, what each found; then 10 "who calls X?" lookups on functions drawn with a
fixed seed (both tools get FILE:NAME): answer size, time per lookup, whether it answered. On the six libraries whose
tests were traced, both tools' callers are graded against the calls that really ran (precision, recall, F1).
Each library's copy and both graphs are deleted as soon as it is measured.

    python3 -I scale_bench.py OUT.jsonl"""
import json, os, random, re, shutil, sqlite3, subprocess, sys, time
sys.path.insert(0, '../../src')
sys.dont_write_bytecode = True
from fluidgraph.store import Project
from fluidgraph.graph import Graph
S = os.environ.get('WORK', 'work')          # see README: library list, graphify venv, truths
SP = os.environ.get('SITE', '')
WORK = S + '/scale/work'
FG = [sys.executable, '-I', S + '/grep/dev/fgw.py']
GENV = dict(HOME=S + '/grep/ghome', PATH=S + '/grep/gvenv/bin:/usr/bin:/bin')
GR = [S + '/grep/gvenv/bin/graphify']
TRUTH = {'sklearn': S + '/grep/truth/sklearn.json', 'joblib': S + '/grep/truth/joblib.json',
         'jsonschema': S + '/grep/dev/jsonschema.json', 'networkx': S + '/grep/dev/networkx.json',
         'shapely': S + '/grep/held/shapely.json', 'mpmath': S + '/grep/held/mpmath.json'}
OUT = sys.argv[1]
WHERE = {}
LOC = re.compile(r'([\w./-]+\.py):(\d+)')


def pick():
    rows = [l.split(None, 2) for l in open(S + '/pk_uniq.txt')]
    for b, n, path in rows:
        WHERE[n] = path.strip()
    rows = [(int(b), n) for b, n, _ in rows if n not in ('_pytest', 'pip', 'setuptools', 'pkg_resources')]
    spread = rows[::2][:100]
    have = {n for _, n in spread}
    for _, n in rows:
        if n in TRUTH and n not in have:
            spread[-1 - len([x for x in TRUTH if x in have and False])] = next(r for r in rows if r[1] == n)
            have.add(n)
    return sorted(set(spread), reverse=True)


def run(cmd, cwd, env=None, limit=1800):
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=limit)
        return p.returncode, p.stdout + p.stderr, time.time() - t
    except subprocess.TimeoutExpired:
        return -9, 'timeout', time.time() - t


def du(p):
    n = 0
    for dp, _, fn in os.walk(p):
        for f in fn:
            try:
                n += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return n


def callers_of(back, k):
    return {c for c in back.get(k, ()) if not c.endswith('::<module>')}


def grade(got, want):
    r = len(got & want)
    p = r / len(got) if got else 0.0
    q = r / len(want) if want else 0.0
    return dict(p=p, r=q, f1=2 * p * q / (p + q) if p + q else 0.0)


def one(size, name):
    d = os.path.join(WORK, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    subprocess.run(['rsync', '-a', '--exclude', '__pycache__', '--exclude', '*.so', '--exclude', '*.dylib', '--exclude', '*.pyd',
                    WHERE[name], d + '/'], capture_output=True)    # 23: some files unreadable; measure what copied
    rec = dict(name=name, py_bytes=size, tokens=size // 4)
    rc, out, t = run(FG + ['build'], d)
    rec['fg'] = dict(ok=rc == 0, secs=round(t, 2), disk=du(os.path.join(d, '.fluidgraph')))
    if rc == 0:
        db = sqlite3.connect('file:%s/.fluidgraph/graph.db?mode=ro' % d, uri=True)
        rec['fg'].update(defs=db.execute('SELECT COUNT(*) FROM defs').fetchone()[0],
                         links=db.execute('SELECT COUNT(*) FROM links').fetchone()[0])
        db.close()
    rc, out, t = run(GR + ['extract', '.', '--code-only'], d, GENV)
    m = re.search(r'(\d+) nodes, (\d+) edges', out)
    e = re.search(r'(\d+) code file\(s\) yielded no symbols', out)
    rec['gr'] = dict(ok=rc == 0 and bool(m), secs=round(t, 2), disk=du(os.path.join(d, 'graphify-out')),
                     nodes=int(m.group(1)) if m else 0, edges=int(m.group(2)) if m else 0, empty_files=int(e.group(1)) if e else 0)
    if rec['fg']['ok'] and rec['gr']['ok']:
        g = Graph(Project(d))
        defs = [n for n in g.nodes("f.test=0 AND d.kind IN ('func','method') AND length(d.name) >= 4")]
        random.Random('scale:' + name).shuffle(defs)
        back = None
        if name in TRUTH and os.path.exists(TRUTH[name]):
            back = {}
            for a, bs in json.load(open(TRUTH[name]))['calls'].items():
                for b in bs:
                    back.setdefault(b, set()).add(a)
            known = [n for n in defs if callers_of(back, '%s::%s' % (n.path, n.qual))]
            defs = known[:10] + [n for n in defs if n not in known][:max(0, 10 - len(known))]
        qs = []
        for n in defs[:10]:
            q = dict(target='%s::%s' % (n.path, n.qual))
            for tool, cmd, env in (('fg', FG + ['callers', '--', '%s:%s' % (n.path, n.qual)], None),
                                   ('gr', GR + ['callers', '%s:%s' % (n.path, n.qual)], GENV)):
                rc, out, t = run(cmd, d, env, 300)
                locs = {(p, int(l)) for p, l in LOC.findall(out)} - {(n.path, n.line)}
                fns = set()
                for p, l in locs:
                    x = g.at(p, l)
                    if x and x.id > 0 and not (x.path == n.path and x.qual == n.qual):
                        fns.add('%s::%s' % (x.path, x.qual))
                ambiguous = bool(re.search(r'ambiguous|defined in \d+ places', out, re.I))
                q[tool] = dict(bytes=len(out.encode()), secs=round(t, 2), found=len(fns), ambiguous=ambiguous, rc=rc)
                if back is not None:
                    want = callers_of(back, q['target'])
                    if want:
                        q[tool].update(grade(fns, want), real=len(want))
            qs.append(q)
        rec['lookups'] = qs
    shutil.rmtree(d, ignore_errors=True)
    with open(OUT, 'a') as f:
        f.write(json.dumps(rec) + '\n')
    fq = rec.get('lookups', [])
    print('%-22s %7.1fk tok | FG %6.1fs %7.1f MB | GR %6.1fs %7.1f MB | lookups FG %.2fs %5dB  GR %.2fs %5dB' % (
        name, rec['tokens'] / 1e3, rec['fg']['secs'], rec['fg']['disk'] / 1e6, rec['gr']['secs'], rec['gr']['disk'] / 1e6,
        sum(q['fg']['secs'] for q in fq) / max(1, len(fq)), sum(q['fg']['bytes'] for q in fq) / max(1, len(fq)),
        sum(q['gr']['secs'] for q in fq) / max(1, len(fq)), sum(q['gr']['bytes'] for q in fq) / max(1, len(fq))), flush=True)


done = {json.loads(l)['name'] for l in open(OUT)} if os.path.exists(OUT) else set()
for size, name in pick():
    if name not in done:
        try:
            one(size, name)
        except Exception as ex:
            print(name, 'FAILED', type(ex).__name__, ex, flush=True)
            shutil.rmtree(os.path.join(WORK, name), ignore_errors=True)
print('DONE', flush=True)
