# How it works

1. **Read.** Python is read with Python's own parser, the other 31 languages with lighter rules. Every definition, call,
   import and base class is kept in `.fluidgraph/graph.db`, with the exact text.
2. **Link.** A name can be defined in many places. For each place a call could mean, FluidGraph notes eight facts: is it
   in the same file? is it imported? does the call name its class? A fixed table, the LINK law, turns the facts into
   *sure*, *likely* or *no link*.
3. **Answer.** Lookups read the graph. Each one first reads whatever changed since the last.

## The five laws

A law is a table of 256 answers, one for each combination of eight facts. The same facts always give the same answer, on
any machine.

| Law | It decides | Made from |
|---|---|---|
| LINK | which definition a call means | calls observed while the tests of seven Python packages ran |
| BOLT | whether a search result deserves an extra line | what an assistant opened next after its searches |
| REL | how well a piece of code fits a question | questions on eight Python codebases |
| CTRL | whether the code itself answers a question | the same questions |
| TESTS | whether a test that `tests` finds really runs a definition (sure, maybe, or left out) | which tests really entered which functions while the tests of two Python packages ran |

`fluidgraph doctor` checks that the tables are unchanged.

## What the hooks add

| When | What they add |
|---|---|
| after a search | at most 3 lines: where a definition ends and what uses it, when the BOLT law says so |
| after an edit | at most 4 lines: a signature that changed, or a definition now missing that other code uses |
| on a prompt | at most 3 lines: where a definition is, when the prompt names one that exists exactly once |

A hook says each thing once per session. It prints nothing on an error, or in a project without a graph.

## Privacy

FluidGraph makes no network calls. Everything stays in `.fluidgraph/` in your project. That folder holds a copy of your
code and keeps itself out of Git.
