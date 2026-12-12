# FluidGraph

**A map of your code for your coding assistant.** FluidGraph reads your project and records what calls what. Then you,
or your assistant, can ask:

- **Who uses this function?**
- **What breaks if I change it?**
- **Which tests should I run?**

It runs on your machine. There is no AI model inside it, it makes no network calls, and it needs nothing but Python 3.10
or newer.

[Website](https://devkancheti4-design.github.io/fluidgraph-site/) ·
[All commands](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/commands.md) ·
[Changelog](https://github.com/devkancheti4-design/fluidgraph/blob/main/CHANGELOG.md)

```console
$ fluidgraph affected round_up
changing round_up reaches 4 places and 0 tests
directly:
  shop/cart.py:24  Cart.receipt  calls round_up
  shop/money.py:14  with_tax  calls round_up
2 steps away:
  shop/cart.py:21  Cart.total  calls with_tax
3 steps away:
  shop/cart.py:28  checkout  calls Cart.total
```

## Get started

**1. Install it.**

```bash
pip install fluidgraph
```

`uv tool install fluidgraph` and `pipx install fluidgraph` work too.

**2. Build the graph.** In your project's folder:

```bash
fluidgraph build
```

This makes a `.fluidgraph/` folder. Git ignores it.

**3. Connect your assistant.**

```bash
fluidgraph install claude
```

Use `codex`, `cursor`, `gemini`, `copilot`, `windsurf` or any of the
[41 assistants](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/assistants.md). Add `-g` to connect it
in all your projects. `fluidgraph uninstall claude` removes exactly what was added.

That's all. The graph keeps itself up to date: every lookup first reads the files that changed.

## What your assistant gets

| Part | What it does | Works with |
|---|---|---|
| **Hooks** | After your assistant searches, edits or reads your prompt, a hook may add a few lines of fact, such as where a function is used. It stays silent when it has nothing useful to add. | 7 assistants |
| **MCP server** | Six tools the assistant can call: `map`, `graph`, `find`, `get`, `ask`, `build`. | 36 assistants |
| **Skill** | A short page on the commands, read only when needed. | 40 assistants |

For example, after a search for `with_tax`, the assistant also sees:

```text
From the code graph:
shop/money.py:12-14 with_tax; used by shop/cart.py:21 total
```

And after an edit that changes a function's parameters, it sees what still calls the old form:

```text
From the code graph:
with_tax changed its signature; used by shop/cart.py:21
```

Hooks never block or replace a search, and never repeat what the assistant has already seen. If anything goes wrong,
they print nothing.

## Commands you'll use most

| Command | What it tells you |
|---|---|
| `fluidgraph map` | the whole codebase on one page |
| `fluidgraph explain NAME` | what it is, what uses it, and what it uses |
| `fluidgraph callers NAME` | everything that uses it |
| `fluidgraph affected NAME` | everything a change to it would reach |
| `fluidgraph diff` | what your uncommitted changes reach, and the tests to run |
| `fluidgraph path A B` | how two pieces of code are connected |
| `fluidgraph ask "QUESTION"` | the answer, if the code settles it; otherwise the most relevant code |
| `fluidgraph html` | an interactive map to open in your browser, saved as one offline file |

A NAME can be `round_up`, `Cart.total`, `shop/money.py:round_up` or `shop/money.py:8`.
[All commands](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/commands.md)

## How it works

1. **Read.** FluidGraph reads every file in 32 languages and records each function, class, call, import and base class.
   Python is read with Python's own parser; the other languages with simpler rules.
2. **Link.** The same name can be defined in many places. For each call, FluidGraph works out which definition it means
   and marks the link as **sure** or **likely**, or makes no link. Lookups show sure links as facts and list likely
   ones separately.
3. **Answer.** Lookups follow the links. Each one first reads whatever changed since the last.

The same code always gives the same graph, on any machine.
[More detail](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/how-it-works.md)

## How well it works

The links were checked against the calls programs really made while their own tests ran. The two packages below were
not used in building FluidGraph (26,592 call sites):

| joblib and SciPy | FluidGraph | Matching by name alone |
|---|---|---|
| Of the links drawn, how many were real calls | 95.4% | 22.2% |
| Of the real calls, how many got a link | 73.1% | 84.9% |

Matching by name alone finds more calls, but most of what it reports is wrong.

Speed: a codebase of 1,231 files and 318,408 lines builds in about 4 seconds on a laptop. A hook takes about 0.15 seconds.

### With Claude Code, against plain search and graphify

48 questions on joblib and scikit-learn, each answered by Claude Code (Sonnet 5.5) three ways, graded against what the
programs' own tests really ran ([the full test, data and scripts](https://github.com/devkancheti4-design/fluidgraph/tree/main/bench/plain-search)):

| | Answer score (F1) | Cost | Tokens | Time |
|---|---|---|---|---|
| Claude Code alone | **0.94** | $9.76 | 14.3M | 30.6 min |
| with FluidGraph | 0.84 | **$6.07** | **7.6M** | **20.0 min** |
| with graphify | 0.90 | $8.76 | 13.7M | 29.8 min |

FluidGraph made Claude Code 38% cheaper and 35% faster, but less right: it lost answers on "which tests reach this?"
questions, where Claude trusted FluidGraph's list of tests (it misses tests that reach code only at run time, and lists
tests that can reach a function rather than tests that do). On "who calls this?" questions all three were about as
right, and FluidGraph was the cheapest.

## Limits

- **It misses some calls.** In Python, the text can't always tell which class an object belongs to. When that happens,
  `callers` says so and lists the calls that might also count.
- **`tests` lists tests that can reach a definition, not tests that do.** A test that reaches it only through an
  object chosen at run time can be missing. Check the list before trusting it.
- **Only Python links were measured.** Links in the other 31 languages were only spot-checked.
- **Only Claude Code was tried for real.** Installing and removing was tested for all 41 assistants.
- **Windows is untested.**

## License

[Apache 2.0](https://github.com/devkancheti4-design/fluidgraph/blob/main/LICENSE): free to use, change and share, for
any purpose, including commercial use.
