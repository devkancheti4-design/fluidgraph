"""truth_trace.py -- the answer key for the plain-search test, taken from the running program while the package's own
tests run (sys.monitoring), no model and no guess.

    python3 -I truth_trace.py OUT.json PKGDIR -- <pytest arguments>

OUT = {"calls": {"file::caller": ["file::callee", ...]},      every call made from PKGDIR's code into PKGDIR's code
       "tests": {"file::function": ["file::Test::name", ...]},  the tests (setup, call, teardown) that entered it
       "outcome": {"file::Test::name": "passed"|"failed"|"skipped"},
       "executed": ["file:line:col", ...]}                     every call site of PKGDIR that ran
Paths are relative to PKGDIR's parent (so they start with the package's name); qualnames drop '<locals>'."""
import functools, json, os, re, sys, types

out, pkg = sys.argv[1], os.path.realpath(sys.argv[2])
args = sys.argv[4:]
BASE = os.path.dirname(pkg) + os.sep
ROOT = pkg + os.sep
M = sys.monitoring
TOOL = 4
M.use_tool_id(TOOL, 'truth')
REL = {}


def rel(fn):
    r = REL.get(fn)
    if r is None:
        rp = os.path.realpath(fn) if fn else ''
        r = REL[fn] = rp[len(BASE):] if rp.startswith(ROOT) else ''
    return r


def qual(code):
    return code.co_qualname.replace('.<locals>', '')


def desc(c, depth=0):
    if depth > 6:
        return None
    if isinstance(c, types.MethodType):
        return desc(c.__func__, depth + 1)
    if isinstance(c, functools.partial):
        return desc(c.func, depth + 1)
    if isinstance(c, types.FunctionType):
        w = getattr(c, '__wrapped__', None)
        if w is not None:
            d = desc(w, depth + 1)
            if d:
                return d
        r = rel(c.__code__.co_filename)
        return '%s::%s' % (r, qual(c.__code__)) if r else None
    if isinstance(c, type):
        m = sys.modules.get(c.__module__)
        f = getattr(m, '__file__', None) if m is not None else None
        r = rel(f) if f else ''
        return '%s::%s' % (r, c.__qualname__.replace('.<locals>', '')) if r else None
    w = getattr(c, '__wrapped__', None)
    if w is not None and callable(w):
        d = desc(w, depth + 1)
        if d:
            return d
    f = getattr(type(c), '__call__', None)
    return desc(f, depth + 1) if isinstance(f, types.FunctionType) else None


CALLS, SEEN, TESTS, OUTCOME, SITES, POS = {}, set(), {}, {}, set(), {}
CUR = [None]
EXEC = set()


def on_call(code, offset, callable_, arg0):
    r = rel(code.co_filename)
    if not r:
        return M.DISABLE
    if (code, offset) not in SITES:
        SITES.add((code, offset))
        p = POS.get(code)
        if p is None:
            p = POS[code] = list(code.co_positions())
        ln, _, col, _ = p[offset // 2]
        EXEC.add('%s:%s:%s' % (r, ln, col))
    f = callable_.__func__ if isinstance(callable_, types.MethodType) else callable_
    if isinstance(f, types.FunctionType):
        k = (code, f)
        if k in SEEN:
            return
        SEEN.add(k)
    try:
        d = desc(callable_)
    except Exception:
        d = None
    if d:
        CALLS.setdefault('%s::%s' % (r, qual(code)), set()).add(d)


def on_start(code, offset):
    r = rel(code.co_filename)
    if r and CUR[0]:
        TESTS.setdefault('%s::%s' % (r, qual(code)), set()).add(CUR[0])
    return M.DISABLE


def test_id(item):
    path = rel(str(item.path))
    name = item.nodeid.split('::', 1)[1] if '::' in item.nodeid else item.name
    return '%s::%s' % (path or str(item.path), re.sub(r'\[.*\]$', '', name))


class Plugin:
    import pytest

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item, nextitem):
        CUR[0] = test_id(item)
        M.restart_events()
        yield
        CUR[0] = None

    def pytest_runtest_logreport(self, report):
        t = CUR[0]
        if not t:
            return
        o = 'failed' if report.failed else 'skipped' if report.skipped else 'passed'
        if OUTCOME.get(t) in (None, 'passed') or o == 'failed':
            if not (o == 'skipped' and OUTCOME.get(t) == 'passed'):
                OUTCOME[t] = o


M.register_callback(TOOL, M.events.CALL, on_call)
M.register_callback(TOOL, M.events.PY_START, on_start)
M.set_events(TOOL, M.events.CALL | M.events.PY_START)
import pytest  # noqa: E402
try:
    rc = pytest.main(args, plugins=[Plugin()])
finally:
    M.set_events(TOOL, 0)
    json.dump({'calls': {k: sorted(v) for k, v in CALLS.items()}, 'tests': {k: sorted(v) for k, v in TESTS.items()},
               'outcome': OUTCOME, 'executed': sorted(EXEC)}, open(out, 'w'))
