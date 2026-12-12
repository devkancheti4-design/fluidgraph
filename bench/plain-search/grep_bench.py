"""grep_bench.py -- the plain-search test: the same Claude Code, the same questions, three ways to look at the code.

    python3 -I grep_bench.py pilot | run [--par N] | report

Arms (every session is a fresh `claude -p` on Sonnet 5.5, tools Bash, Read, Grep, Glob and Skill, in its own copy of the
codebase, Claude Code's sandbox on, read-only shell commands allowed):
  plain     Claude Code as it comes: its own search and reading.
  fluid     + FluidGraph 1.0.3 installed the way its README says (`fluidgraph build`, `fluidgraph install claude`:
            hooks, MCP server, skill); `fluidgraph` commands allowed.
  graphify  + graphify 0.9.129 installed the way its Claude Code page says (`graphify extract . --code-only`,
            `graphify cluster-only . --no-label`, `graphify install --project --platform claude`, `graphify claude
            install`: skill, CLAUDE.md section, hooks); `graphify` commands allowed.
The prompt says nothing about either tool: a tool is found by the assistant the way a user's assistant would find it.
"""
import argparse, glob, json, math, os, re, shutil, subprocess, sys, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.realpath(os.environ.get('GREP_BENCH_WS', 'work'))      # no spaces: the permission rules name paths
TMPL, SESS, SETS = os.path.join(WS, 'tmpl'), os.path.join(WS, 'sess'), os.path.join(WS, 'settings')
OUT = os.path.join(HERE, 'runs')
QFILE = os.path.join(HERE, 'questions.json')
PILOT = os.path.join(HERE, 'pilot_questions.json')
MODEL = 'claude-sonnet-5-5'
ARMS = ('plain', 'fluid', 'graphify')
TIMEOUT = 1200
BUDGET = '3'
TRANSCRIPTS = os.path.expanduser('~/.claude/projects')
PRICE = {'claude-haiku-5-5': (0.1e-6, 0.5e-6, 0.01e-6, 0.2e-6), 'claude-sonnet-5-5': (2e-6, 10e-6, 0.1e-6, 4e-6),
         'claude-opus-5-5': (4e-6, 20e-6, 0.2e-6, 8e-6)}
BASE_PATH = '/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'
ARM_PATH = {'plain': '', 'fluid': os.path.join(WS, 'venv', 'bin') + ':', 'graphify': os.path.join(WS, 'gvenv', 'bin') + ':'}
READ_ONLY = ['cd', 'echo', 'grep', 'rg', 'find', 'ls', 'cat', 'head', 'tail', 'wc', 'sed -n', 'sort', 'uniq', 'tree', 'file']
ARM_CMDS = {'plain': [], 'fluid': ['fluidgraph'], 'graphify': ['graphify']}
SANDBOX = {'enabled': True, 'autoAllowBashIfSandboxed': False, 'allowUnsandboxedCommands': False}
SECRET = [HERE, os.path.join(WS, 'truth'), TMPL, SETS, os.path.join(WS, 'src'), os.path.expanduser('~/.claude')]
# (the published run also denied reads of the author's other project folders)
LOCK, STOP = threading.Lock(), threading.Event()

CALLERS = """Question about the Python code in this folder (the {pkg} package):

Which functions or methods call `{qual}` directly? It is defined in `{file}` at line {line}.

Count every caller in the folder, tests included. A call written inside a nested function, lambda or comprehension \
counts for the function it is written in. Only real calls of this definition count, not calls of other definitions \
that share its name. Read the code; do not run it.

End your reply with a line that says ANSWER: and then one caller per line, written as \
`path/to/file.py::Class.method` or `path/to/file.py::function` (the path from this folder), and nothing after the list."""

TESTS = """Question about the Python code in this folder (the {pkg} package):

If `{qual}` (defined in `{file}` at line {line}) were changed, which test functions run it, directly or through \
other code, and so would need to be run again?

Count tests in every test file of the folder. Read the code; do not run it or the tests.

End your reply with a line that says ANSWER: and then one test per line, written as \
`path/to/test_file.py::test_name` or `path/to/test_file.py::TestClass::test_name` (the path from this folder), and \
nothing after the list."""


class ApiStop(Exception):
    pass


# ------------------------------------------------------------------ grading
def parse_answer(text, pkg):
    """the lines after the last ANSWER: line, as (path, name) pairs; anything else on a line is ignored"""
    text = text or ''
    i = text.rfind('ANSWER:')
    if i < 0:
        return None
    out = []
    for line in text[i + len('ANSWER:'):].splitlines():
        line = line.strip().strip('`*-• ').strip()
        m = re.search(r'([\w./-]*\.py)\s*(?:::|:\d+:|:)\s*`?([A-Za-z_][\w.:<>]*)', line)
        if not m:
            continue
        path, name = m.group(1), m.group(2).strip(':.')
        j = path.find(pkg + '/')
        path = path[j:] if j >= 0 else path.lstrip('./')
        out.append((path, re.sub(r'\[.*$', '', name)))
    return out


def grade_callers(claims, key):
    truth = [k.split('::', 1) for k in key]
    claims = sorted(set((p, n.replace('::', '.')) for p, n in claims))
    hit, right = set(), 0
    for p, n in claims:
        ok = False
        for i, (tp, tn) in enumerate(truth):
            if p == tp and (n == tn or tn.startswith(n + '.') or n.startswith(tn + '.')):
                hit.add(i)
                ok = True
        right += ok
    return dict(claims=len(claims), right=right, neutral=0, found=len(hit), n=len(truth))


def grade_tests(claims, key, meta):
    run_files, outcome = set(meta['run_files']), meta['outcome']
    by_name = {}
    for t in outcome:
        f, rest = t.split('::', 1)
        by_name.setdefault((f, rest.split('::')[-1]), []).append(t)
    key = set(key)
    claims = sorted(set((p, n.replace('.', '::')) for p, n in claims))
    hit, right, wrong, neutral = set(), 0, 0, 0
    for p, n in claims:
        if p not in run_files:
            neutral += 1
            continue
        tid = '%s::%s' % (p, n)
        ids = [tid] if tid in outcome else by_name.get((p, n.split('::')[-1]), []) if '::' not in n else []
        if not ids:
            wrong += 1
            continue
        if all(outcome[t] == 'skipped' for t in ids):
            neutral += 1
            continue
        good = [t for t in ids if t in key]
        if good:
            right += 1
            hit.update(good)
        else:
            wrong += 1
    return dict(claims=right + wrong, right=right, neutral=neutral, found=len(hit), n=len(key))


def score(g):
    p = g['right'] / g['claims'] if g['claims'] else 0.0
    r = g['found'] / g['n'] if g['n'] else 0.0
    return dict(precision=round(p, 4), recall=round(r, 4), f1=round(2 * p * r / (p + r), 4) if p + r else 0.0)


# ------------------------------------------------------------------ one session
def parse_stream(path):
    calls, order, tools, results, init, final = {}, [], [], [], None, None
    for line in open(path, errors='replace'):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        ty = ev.get('type')
        if ty == 'system' and ev.get('subtype') == 'init':
            init = ev
        elif ty == 'assistant':
            msg = ev.get('message') or {}
            mid = msg.get('id')
            if mid not in calls:
                order.append(mid)
            calls[mid] = (msg.get('model'), msg.get('usage') or {})
            for c in msg.get('content') or []:
                if c.get('type') == 'tool_use':
                    tools.append(dict(name=c.get('name'), id=c.get('id'), input=c.get('input') or {}))
        elif ty == 'user':
            for c in (ev.get('message') or {}).get('content') or []:
                if isinstance(c, dict) and c.get('type') == 'tool_result':
                    body = c.get('content')
                    text = body if isinstance(body, str) else ''.join(x.get('text', '') for x in body or [] if isinstance(x, dict))
                    results.append(dict(id=c.get('tool_use_id'), chars=len(text), is_error=bool(c.get('is_error')), text=text[:300]))
        elif ty == 'result':
            final = ev
    return dict(init=init, final=final, calls=[calls[m] for m in order], tools=tools, results=results)


def usage(p):
    keys = ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')
    tok, cost, last = 0, 0.0, None
    for model, u in p['calls']:
        tok += sum(u.get(k, 0) or 0 for k in keys)
        if model in PRICE:
            pi, po, pr, pw = PRICE[model]
            cost += (u.get('input_tokens', 0) * pi + u.get('output_tokens', 0) * po + u.get('cache_read_input_tokens', 0) * pr
                     + u.get('cache_creation_input_tokens', 0) * pw)
        last = u
    final_ctx = sum(last.get(k, 0) or 0 for k in keys) if last else None
    return tok, cost, final_ctx


def settings_for(arm, d, others):
    allow = ['Bash(%s:*)' % c for c in READ_ONLY + ARM_CMDS[arm]]
    if arm == 'fluid':
        allow.append('mcp__fluidgraph')
    deny = []
    for p in SECRET + sorted(x for x in others if x != d):
        p = os.path.realpath(p)
        for v in {p, p.replace('/private/tmp/', '/tmp/', 1)}:
            deny += ['Read(/%s/**)' % v, 'Edit(/%s/**)' % v]
    return {'sandbox': SANDBOX, 'permissions': {'allow': allow, 'deny': sorted(set(deny)), 'defaultMode': 'default'}}


def tool_use(p):
    res = {r['id']: r for r in p['results']}
    by, refused = Counter(), []
    for t in p['tools']:
        r = res.get(t['id']) or {}
        name = t['name']
        if name == 'Bash':
            cmd = str(t['input'].get('command', '')).strip()
            name = 'Bash ' + (cmd.split()[0] if cmd else '')
        if r.get('is_error'):
            refused.append([name, str(t['input'])[:160], r.get('text', '')[:160]])
            name += ' (error)'
        by[name] += 1
    return dict(by), refused


def guard(p, where):
    f = (p or {}).get('final') or {}
    res = str(f.get('result') or '')
    if f.get('is_error') and ('hit your' in res or 'limit' in res.lower() or res.startswith('API Error')):
        STOP.set()
        raise ApiStop('%s: %s' % (where, res[:200]))


def run_one(name, q, arm, meta, live):
    tag = '%s_%s' % (q['id'], arm)
    rec_dir = os.path.join(OUT, name, tag)
    done = os.path.join(rec_dir, 'record.json')
    if os.path.exists(done):
        return json.load(open(done))
    if STOP.is_set():
        return None
    shutil.rmtree(rec_dir, ignore_errors=True)
    os.makedirs(rec_dir)
    d = os.path.join(SESS, '%s_%s' % (name, tag))
    shutil.rmtree(d, ignore_errors=True)
    subprocess.run(['cp', '-Rpc', os.path.join(TMPL, arm, q['pkg']), d], check=True)
    if arm == 'graphify':
        open(os.path.join(d, 'graphify-out', '.graphify_root'), 'w').write(d)
    with LOCK:
        live.add(d)
        others = set(live)
    prompt = (CALLERS if q['kind'] == 'callers' else TESTS).format(pkg=q['pkg'], qual=q['qual'], file=q['file'], line=q['line'])
    os.makedirs(SETS, exist_ok=True)
    sp = os.path.join(SETS, '%s_%s.json' % (name, tag))
    json.dump(settings_for(arm, d, others), open(sp, 'w'), indent=1)
    open(os.path.join(rec_dir, 'prompt.txt'), 'w').write(prompt)
    shutil.copy(sp, os.path.join(rec_dir, 'settings.json'))
    env = {k: os.environ[k] for k in ('HOME', 'USER', 'LOGNAME', 'SHELL', 'TMPDIR') if k in os.environ}
    env['PATH'] = ARM_PATH[arm] + os.path.dirname(shutil.which('claude')) + ':' + BASE_PATH
    mcp = ['--mcp-config', os.path.join(d, '.mcp.json')] if arm == 'fluid' else []
    cmd = ['claude', '-p', prompt, '--model', MODEL, '--output-format', 'stream-json', '--verbose',
           '--setting-sources', 'project', '--strict-mcp-config', *mcp, '--permission-mode', 'default',
           '--max-budget-usd', BUDGET, '--tools', 'Bash,Read,Grep,Glob,Skill', '--settings', sp]
    out = os.path.join(rec_dir, 'stream.jsonl')
    t0 = time.time()
    with open(out, 'w') as fo:
        try:
            r = subprocess.run(cmd, cwd=d, env=env, stdout=fo, stderr=subprocess.PIPE, text=True,
                               stdin=subprocess.DEVNULL, timeout=TIMEOUT)
            err = r.stderr[-2000:]
        except subprocess.TimeoutExpired:
            err = 'TIMEOUT %d s' % TIMEOUT
    wall = round(time.time() - t0, 1)
    with LOCK:
        live.discard(d)
    p = parse_stream(out)
    try:
        guard(p, rec_dir)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    f = p['final'] or {}
    claims = parse_answer(f.get('result'), q['pkg'])
    g = (grade_callers if q['kind'] == 'callers' else lambda c, k: grade_tests(c, k, meta[q['pkg']]))(claims or [], q['key'])
    tok, tcost, final_ctx = usage(p)
    tools, refused = tool_use(p)
    init = p['init'] or {}
    rec = dict(id=q['id'], arm=arm, pkg=q['pkg'], kind=q['kind'], target=q['target'], wall_secs=wall,
               ended=f.get('subtype') or ('killed' if err.startswith('TIMEOUT') else 'no result'),
               is_error=bool(f.get('is_error')), turns=f.get('num_turns'), err=err[-300:],
               answered=claims is not None, grade=g, **score(g), claims=claims,
               cost=f.get('total_cost_usd'), transcript_cost=round(tcost, 6), billed_tokens=tok, final_context=final_ctx,
               models=sorted({m for m, _ in p['calls'] if m}), tools=tools, refused=len(refused), refused_first=refused[:6],
               init_tools=init.get('tools'), init_mcp=init.get('mcp_servers'), init_skills=init.get('skills'),
               session_id=f.get('session_id') or init.get('session_id'))
    json.dump(rec, open(done, 'w'), indent=1)
    with LOCK:
        print('%-5s %-4s %-8s %-7s %-8s F1 %.2f (p %.2f r %.2f)  $%.3f  %7s tok  %4.0fs  %s%s' % (
            name, q['id'], arm, q['pkg'], q['kind'], rec['f1'], rec['precision'], rec['recall'], rec['cost'] or 0,
            tok, wall, rec['ended'], '  refused %d' % len(refused) if refused else ''), flush=True)
    return rec


def run(name, qfile, arms, par, only=None):
    data = json.load(open(qfile))
    qs = [q for q in data['questions'] if not only or q['id'] in only]
    jobs = [(q, a) for q in qs for a in arms]
    live = set()

    def one(job):
        try:
            return run_one(name, job[0], job[1], data['meta'], live)
        except ApiStop as e:
            with LOCK:
                print('%s %s %s API STOP: %s' % (name, job[0]['id'], job[1], e), flush=True)
            return None
    with ThreadPoolExecutor(par) as ex:
        recs = [r for r in ex.map(one, jobs) if r]
    print('%s: %d of %d sessions recorded%s' % (name, len(recs), len(jobs),
                                               '  (stopped on an API error: run the same command again)' if STOP.is_set() else ''))


# ------------------------------------------------------------------ report
def sign_p(w, l):
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def report(name):
    data = json.load(open(QFILE))
    recs = {}
    for f in glob.glob(os.path.join(OUT, name, '*', 'record.json')):
        r = json.load(open(f))
        recs[(r['id'], r['arm'])] = r
    ids = [q['id'] for q in data['questions']]
    full = [i for i in ids if all((i, a) in recs for a in ARMS)]
    print('%d of %d questions have all three arms' % (len(full), len(ids)))
    for scope, sel in (('all', lambda r: True), ('callers', lambda r: r['kind'] == 'callers'),
                       ('tests', lambda r: r['kind'] == 'tests')):
        print('\n== %s ==' % scope)
        for a in ARMS:
            rs = [recs[(i, a)] for i in full if sel(recs[(i, a)])]
            if not rs:
                continue
            n = len(rs)
            print('%-9s n %2d  F1 %.3f  precision %.3f  recall %.3f  cost $%.2f  tokens %9d  secs %6.0f  answered %d' % (
                a, n, sum(r['f1'] for r in rs) / n, sum(r['precision'] for r in rs) / n, sum(r['recall'] for r in rs) / n,
                sum(r['cost'] or 0 for r in rs), sum(r['billed_tokens'] for r in rs), sum(r['wall_secs'] for r in rs),
                sum(r['answered'] for r in rs)))
        for a, b in (('fluid', 'plain'), ('graphify', 'plain'), ('fluid', 'graphify')):
            rows = [(recs[(i, a)], recs[(i, b)]) for i in full if sel(recs[(i, a)])]
            for m, better in (('f1', 1), ('cost', -1), ('billed_tokens', -1), ('wall_secs', -1)):
                w = sum(1 for x, y in rows if ((x[m] or 0) - (y[m] or 0)) * better > 0)
                l = sum(1 for x, y in rows if ((x[m] or 0) - (y[m] or 0)) * better < 0)
                print('  %-8s vs %-8s %-13s better on %2d, worse on %2d, tied %2d  sign test p %.4f' % (
                    a, b, m, w, l, len(rows) - w - l, sign_p(w, l)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('pilot', 'run', 'report'))
    ap.add_argument('--par', type=int, default=3)
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--arms', nargs='*', default=list(ARMS))
    a = ap.parse_args()
    if a.cmd == 'pilot':
        run('pilot', PILOT, a.arms, a.par, a.only)
    elif a.cmd == 'run':
        run('test', QFILE, a.arms, a.par, a.only)
    else:
        report('test')


if __name__ == '__main__':
    main()
