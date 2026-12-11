# Commands

A NAME is a function, class or constant: `name`, `Class.name`, `file.py:name` or `file.py:120`.

## Build

| Command | What it does |
|---|---|
| `build [PATH]` | reads a project and makes its graph, in `.fluidgraph/` |
| `build --exclude PATTERN` | leaves files out; so does a `.fluidgraphignore` file, written like `.gitignore` |
| `update` | reads what changed (every lookup does this by itself) |
| `watch` | keeps updating while you work |
| `status` | what the graph holds, and which files were left out |
| `check` | rebuilds every file from the graph and compares it byte for byte with the one on disk |
| `doctor` | checks the installation |
| `clean` | deletes the graph |
| `git-hook install` | updates after every commit, checkout and merge |

## Look up

| Command | What it answers |
|---|---|
| `map` | what is this codebase made of? |
| `ask "QUESTION"` | an answer, when the code settles it; otherwise the likeliest code |
| `explain NAME` | what is it, what uses it, what does it use? |
| `def NAME` | where is it, and how is it called? |
| `callers NAME` | what uses it? |
| `callees NAME` | what does it use? |
| `affected NAME` | what does a change reach? `--depth N` sets how far to follow |
| `tests NAME` | which tests reach it? |
| `path A B` | how are these two connected? |
| `diff [REV]` | what do my changes since REV reach, and which tests should I run? |
| `outline FILE` | what does this file define? |
| `importers FILE` | what imports this file? |
| `hubs` | which definitions does most code lean on? |
| `areas` | which files work together? |
| `cycles` | which files import each other in a circle? |
| `uncalled` | what does nothing seem to use? |
| `notes` | where are the TODOs, FIXMEs and references? |
| `files [FOLDER]` | what is in this folder? |
| `find WORDS` | which numbered pieces of code hold these words? |
| `get NAMES or PIECES` | the exact code |
| `rebuild FOLDER` | writes every file out again from the graph |

Most take `--json` for data, `--all` for the full list and `--likely` for links that are only likely.

## Write out

| Command | What it writes |
|---|---|
| `report` | a Markdown report: areas, hubs, untested code, cycles, unused code |
| `html` | a map to open in a browser, in one offline file |
| `wiki FOLDER` | one page per area |
| `export json`, `graphml`, `dot`, `mermaid` or `csv` | the graph, for other tools |
| `merge A.json B.json` | several exports as one |

`-o FILE` says where.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | here is the answer |
| 1 | an error |
| 2 | the command was not understood |
| 3 | the name is defined in several places (they are listed) |
| 4 | nothing was found |
