# FluidGraph

A graph of your codebase that bolts onto your coding assistant.

It knows what calls a function, what a change would break and which tests to run. It reads your source with fixed rules:
no model, no network, no dependencies.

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

## Install

```bash
uv tool install fluidgraph
```

or `pipx install fluidgraph`, or `pip install fluidgraph`. Then, in your project:

```bash
fluidgraph build
```

```bash
fluidgraph install claude
```

`install` takes any of [41 assistants](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/assistants.md): Claude Code, Codex, Cursor, Gemini CLI, GitHub Copilot,
VS Code, Windsurf, Cline, Zed, Kiro and more. Add `-g` to set it up for all your projects. `fluidgraph uninstall` takes
out exactly what was added.

## What the assistant gets

| | What it does | Where |
|---|---|---|
| **Hooks** | After a search, an edit or a prompt, they add a line of fact when one is worth it. Otherwise they are silent. | 7 assistants |
| **MCP server** | Six tools: `map`, `graph`, `find`, `get`, `ask`, `build` | 36 assistants |
| **Skill** | A short page on the commands, read only when needed | 40 assistants |

After a search, a hook might add:

```text
From the code graph:
shop/money.py:12-14 with_tax; used by shop/cart.py:21 total
```

After an edit that changes a function's parameters:

```text
From the code graph:
with_tax changed its signature; used by shop/cart.py:21
```

Hooks never block or replace a search, and never repeat what it already showed. If anything goes wrong, they print nothing.

## What you get

| | |
|---|---|
| `fluidgraph map` | the whole codebase on one page |
| `fluidgraph explain NAME` | what it is, what uses it, what it uses |
| `fluidgraph affected NAME` | everything a change would reach |
| `fluidgraph diff` | what your uncommitted work reaches, and the tests to run |
| `fluidgraph path A B` | how two things connect |
| `fluidgraph ask "..."` | an answer, when the code settles it; otherwise the likeliest code |
| `fluidgraph html` | a map to open in a browser, in one offline file |

[All the commands](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/commands.md) · [How it works](https://github.com/devkancheti4-design/fluidgraph/blob/main/docs/how-it-works.md)

The graph stays up to date by itself: each lookup first reads whatever changed.

## Measured

Each link in the graph was checked against what programs really called while their own tests ran. These two packages were
not used in making the rules (26,592 call sites):

| joblib and SciPy | FluidGraph | Matching by name alone |
|---|---|---|
| Links that were right | 95.4% | 22.2% |
| Real calls found | 73.1% | 84.9% |

A codebase of 1,231 files and 318,408 lines builds in about 4 seconds on a laptop. A hook takes about 0.15 seconds.

**Not measured yet: whether it saves tokens or improves an assistant's work compared with plain search.**

## Limits

- **It misses some calls.** Python can't always tell from the text which class an object belongs to. `callers` says so,
  and lists calls that might also count.
- **Only Python links were measured.** Python is read with its own parser. The other 31 languages are read with lighter
  rules, and their links were only spot-checked.
- **The assistants' settings are tested, but not inside every assistant.** Installing and removing was tested for all 41.
  Only Claude Code was run for real.
- **Windows is untested.**

## License

Free for personal use, study, non-commercial research and open-source work, and for a 30-day commercial trial. Other use
needs a paid license: see [LICENSE](https://github.com/devkancheti4-design/fluidgraph/blob/main/LICENSE).
