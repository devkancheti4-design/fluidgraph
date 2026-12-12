# Changelog

## 1.0.4 (on GitHub, not yet on PyPI)

- `tests` finds more of the tests that really run a definition: it also follows calls whose object is chosen at run
  time, pytest fixtures a test takes by name, and tests whose text names the definition.
- A new law, TESTS, splits what it finds into **sure** and **maybe**, and leaves out tests that are only distantly
  connected (`--all` lists them). Before, every test that could reach a definition was listed as if it did.
- New benchmarks: Claude Code with four kinds of question (bench/claude-code-suite), 109 libraries at scale
  (bench/scale), and a 3-million-token question with no model (bench/large-context).

## 1.0.3

- FluidGraph is now licensed under the Apache License 2.0.
- A clearer README, and a website: https://devkancheti4-design.github.io/fluidgraph-site/

## 1.0.2

- A bare call of one of Python's own names, such as `open(...)` or `next(...)`, links to your code only when that file
  defines or imports the name. Before, it could link to a method of the same name. The same goes for JavaScript and Go.
- Calls of inherited methods are found: classes that extend `Base[T]`, calls of `super().method()`, and base classes or
  functions imported under another name.
- `callers`, `affected` and `explain` no longer say that nothing uses a definition when some uses are likely. They list
  the likely ones.
- A library imported under a name that a file of yours also has is no longer taken for your file.
- Java and languages like it: an inherited method called without a receiver links to the class that defines it.
- The LINK law was made again from calls read this way.
- When a class gets a different base class, the links of everything that inherits from it are updated.

## 1.0.1

- `build` no longer prints Python's warnings about odd escapes in the files it reads.

## 1.0.0

First release.

- The graph: definitions, calls, imports and base classes of 32 languages, kept up to date by itself.
- Lookups: callers, callees, path, affected, tests, diff, hubs, areas, cycles, unused code, notes, and `ask`.
- The bolt-on: hooks for 7 assistants that add a line after a search, after an edit or on a prompt, when it is worth it.
- 41 coding assistants, set up and taken out again with one command; an MCP server with 6 tools.
- A map to open in a browser, a report, wiki pages, and exports to JSON, GraphML, DOT, Mermaid and CSV.
