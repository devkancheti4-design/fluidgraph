# 109 Python libraries, biggest to smallest: FluidGraph vs graphify, no model

Every Python library of at least 30 KB installed on one Mac (Python 3.14), every second one by size from torch and
transformers (about 11M tokens each) down to about 15k tokens: 109 libraries, 76.6M tokens of Python. For each: both
tools build a graph (graphify with `extract . --code-only`, no model), then 10 "who calls X?" lookups on functions drawn
with a fixed seed, both given the same `FILE:NAME`.

| | FluidGraph | graphify |
|---|---|---|
| Faster build | **107 of 109** | 2 (transformers 57 s vs 26 s, plotly 175 s vs 28 s) |
| Total build time | **329 s** | 429 s |
| Graph on disk | **425 MB** | 2,041 MB |
| Time per lookup | **0.06 s** | 0.10 s |
| Lookups that listed callers | **58%** | 39% |

| By size | Libraries | Build, total | Disk | Lookup time | Listed callers |
|---|---|---|---|---|---|
| over 1M tokens | 13 | 290 s vs 289 s | **328 MB** vs 1,632 MB | **0.07 s** vs 0.32 s | **59%** vs 35% |
| 100k to 1M | 40 | **30 s** vs 98 s | **79 MB** vs 353 MB | 0.06 s vs 0.08 s | **62%** vs 40% |
| under 100k | 56 | **9 s** vs 42 s | **18 MB** vs 56 MB | 0.06 s vs 0.06 s | **54%** vs 39% |

**Accuracy** could be graded only where the library's tests were traced (joblib, jsonschema, networkx; 30 lookups):
FluidGraph F1 0.48, graphify 0.39, better on 8, worse on 6: not a significant difference.

**What this shows:** at scale FluidGraph is faster to build (except on libraries with very large generated files), far
smaller on disk, faster to answer on big codebases, and answers "who calls" more often. It does not show that its
answers are more accurate.

**Files:** [scale_bench.py](scale_bench.py) (the whole test), [results.jsonl](results.jsonl) (one line per library,
with every lookup). **Run it again:** list your installed libraries with their sizes, install graphify in its own
environment, set `WORK` and `SITE`, and run `python3 scale_bench.py results.jsonl`.
