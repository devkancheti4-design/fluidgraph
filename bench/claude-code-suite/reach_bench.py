"""reach_bench.py -- Claude Code (Sonnet 5.5) on 12 "what reaches X within 3 calls" questions on scikit-learn, three ways:
plain search, FluidGraph, graphify. Runs grep_bench.py's sealed runner unchanged (same arms, settings, sandbox, budget,
grader for callers) with this prompt in place of its callers prompt.

    python3 -I reach_bench.py run --par 4 | report"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plain-search'))
import grep_bench as gb

gb.CALLERS = """Question about the Python code in this folder (the {pkg} package):

Which functions or methods reach `{qual}` (defined in `{file}` at line {line}) through a chain of at most 3 calls? \
That is: they call it, or call something that calls it, or one step further, up to 3 calls.

Count only code outside the test folders. A call written inside a nested function, lambda or comprehension counts for \
the function it is written in. Only real calls of this definition count, not calls of other definitions that share \
its name. Read the code; do not run it.

End your reply with a line that says ANSWER: and then one function per line, written as \
`path/to/file.py::Class.method` or `path/to/file.py::function` (the path from this folder), and nothing after the list."""

if __name__ == '__main__':
    cmd = sys.argv[1]
    par = int(sys.argv[sys.argv.index('--par') + 1]) if '--par' in sys.argv else 4
    if cmd == 'run':
        gb.run('reach', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'questions_reach.json'), list(gb.ARMS), par)
    else:
        gb.report('reach')
