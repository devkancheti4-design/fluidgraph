# A 3-million-token question with no model: FluidGraph vs grep

**Question:** "What reaches this function within 3 calls?", asked about 38 functions of scikit-learn (about 3.2M tokens
of Python). **Key:** the calls scikit-learn really made while its tests ran (non-test code only).

- **FluidGraph** answers with one lookup: `fluidgraph affected NAME --depth 3`. This is its hybrid design: one graph
  lookup, then only the small pieces needed.
- **grep** is done the way plain search must do it, perfectly and without tiring: grep the name, take the function
  holding each match, grep those names, three rounds, at most 300 lookups.

| Per question (mean of 38) | FluidGraph | grep, 3 rounds |
|---|---|---|
| Answer score (F1) | **0.32** | 0.08 |
| Precision | **0.48** | 0.05 |
| Recall | 0.34 | **0.75** |
| Lookups | **1** | 190 |
| Output | **1.4 KB (about 340 tokens)** | 601 KB (about 150,000 tokens) |
| Better on | **24 questions** | 12 (2 ties; sign test p = 0.065) |

Grep finds more of the real callers but buries them in about 150,000 tokens of matches per question, more than most
models can read at once. FluidGraph's answer is small but misses callers that are reached through an object chosen at
run time (it scored 0 on 13 questions, mostly such calls).

This is not a test of an assistant: a real assistant reads grep's matches and throws most of them away, so it would do
better than this grep. The test with Claude Code itself is in [../claude-code-suite](../claude-code-suite).

**Files:** [large_context.py](large_context.py) (the whole test), [results.json](results.json) (per question).
**Run it again:** build a FluidGraph graph of scikit-learn, record the truth with `truth_trace.py`
(in [../plain-search](../plain-search)), set `WORK` to the folder holding both, and run `python3 large_context.py`.
