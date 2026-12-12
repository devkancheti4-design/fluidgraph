"""suite_bench.py -- Claude Code (Sonnet 5.5) on 32 questions of four kinds on scikit-learn (suite_questions.json), three
ways: plain search, FluidGraph 1.0.4, graphify. Runs grep_bench.py's sealed runner unchanged (same settings, sandbox,
budget, graders); only the FluidGraph arm's command now comes from a 1.0.4 install, and the callers prompt is chosen by
the question's kind (C who calls, E what it calls, R what reaches it within 3 calls). Tests questions use the runner's
own tests prompt.

    python3 -I suite_bench.py run --par 4"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'plain-search'))
import grep_bench as gb

gb.ARM_PATH['fluid'] = os.path.join(gb.WS, 'venv104', 'bin') + ':'
TAIL = """End your reply with a line that says ANSWER: and then one function per line, written as \
`path/to/file.py::Class.method` or `path/to/file.py::function` (the path from this folder), and nothing after the list."""
P = {'C': gb.CALLERS,
     'E': """Question about the Python code in this folder (the {pkg} package):

Which functions, methods or classes of this folder does `{qual}` (defined in `{file}` at line {line}) call directly?

Count only calls written in its own body (a call inside a nested function, lambda or comprehension written in its body \
counts), and only of definitions in this folder, not of Python's or other packages' own functions. Read the code; do \
not run it.

""" + TAIL,
     'R': """Question about the Python code in this folder (the {pkg} package):

Which functions or methods reach `{qual}` (defined in `{file}` at line {line}) through a chain of at most 3 calls? \
That is: they call it, or call something that calls it, or one step further, up to 3 calls.

Count only code outside the test folders. A call written inside a nested function, lambda or comprehension counts for \
the function it is written in. Only real calls of this definition count, not calls of other definitions that share \
its name. Read the code; do not run it.

""" + TAIL}
ASK = {(q['file'], q['qual']): q['ask'] for q in json.load(open(os.path.join(HERE, 'questions_suite.json')))['questions']}


class ByKind(str):
    def format(self, **kw):
        return P[ASK[(kw['file'], kw['qual'])]].format(**kw)


gb.CALLERS = ByKind('')

if __name__ == '__main__':
    if sys.argv[1] == 'run':
        par = int(sys.argv[sys.argv.index('--par') + 1]) if '--par' in sys.argv else 4
        data = json.load(open(os.path.join(HERE, 'questions_suite.json')))
        data['meta'] = json.load(open(os.path.join(HERE, '..', 'plain-search', 'questions.json')))['meta']
        tmp = os.path.join(HERE, '.questions_suite_with_meta.json')
        json.dump(data, open(tmp, 'w'))
        gb.run('suite', tmp, list(gb.ARMS), par)
