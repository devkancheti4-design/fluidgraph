# Claude Code with FluidGraph, with graphify, and with plain search

**The question:** when Claude Code answers the questions a code graph is built for (*who calls this?*, *which tests
reach this?*), does a graph make it more right, or cheaper, than Claude Code's own search?

**The short answer** (48 questions, 144 sessions, 12 December 2026):

| | Answer score (F1) | Perfect answers | Cost | Tokens | Time |
|---|---|---|---|---|---|
| Claude Code alone (plain search) | **0.94** | **33 of 48** | $9.76 | 14.3M | 30.6 min |
| Claude Code + FluidGraph 1.0.3 | 0.84 | 27 of 48 | **$6.07** | **7.6M** | **20.0 min** |
| Claude Code + graphify 0.9.129 | 0.90 | 30 of 48 | $8.76 | 13.7M | 29.8 min |

- **FluidGraph made Claude Code 38% cheaper, with 47% fewer tokens, and 35% faster, but less right.** It was cheaper
  on 39 of 48 questions (sign test p < 0.0001). Its answers were worse on 11 questions and better on 2 (p = 0.02).
- **Graphify was about as right as plain search and not clearly cheaper.** It was cheaper on 22 questions and dearer
  on 26 (p = 0.67). On "who calls this?" questions it cost more than plain search (dearer on 19 of 24, p = 0.007).
- **FluidGraph against graphify:** FluidGraph was cheaper on 40 of 48 questions (p < 0.0001). On "which tests reach
  this?" questions graphify was more right (better on 8, worse on 1, p = 0.04).

F1 combines precision (how many claimed answers were right) and recall (how many right answers were found); 1 is
perfect. Cost is what Claude Code reported for each session.

## By kind of question

| | Who calls this? (24) | | Which tests reach this? (24) | |
|---|---|---|---|---|
| | F1 | Cost | F1 | Cost |
| Plain search | 0.95 | $1.65 | 0.93 | $8.11 |
| FluidGraph | 0.93 | $1.56 | 0.76 | $4.51 |
| graphify | 0.92 | $1.86 | 0.88 | $6.90 |

On *who calls this?* the three were close; FluidGraph was cheaper than plain search on 18 of 24 questions (p = 0.02)
and faster on 20. On *which tests reach this?* FluidGraph cost 44% less than plain search but its answers were
clearly worse (0.76 against 0.93).

## Why FluidGraph lost answers

Eight of the eleven questions it lost ask which tests reach a function. In each, Claude asked FluidGraph and trusted
the list it gave:

- **It misses tests that reach code only at run time.** `get_memmapping_reducers` is reached in the tests through
  `Parallel`, whose backend is chosen at run time. FluidGraph listed only `test_memmapping.py`, a file outside the
  traced test run, and none of the four tests that reach it. Plain search read the code and found all four.
- **It lists tests that can reach a function, not tests that do.** `_signature_str` runs only when `filter_args` is
  given bad arguments. FluidGraph listed every test of `filter_args`: 51 tests, of which 3 really run it.

The three *who calls this?* questions it lost were close calls on methods chosen at run time (`cv.get_n_splits()`).

## How it was run

- **Codebases:** joblib (72 files, 24,686 lines) and scikit-learn (644 files, 373,579 lines), as installed by pip,
  without compiled files. Neither was used to make FluidGraph's link table.
- **Answer keys from the running program, not from any tool.** [truth_trace.py](truth_trace.py) records, while each
  package's own tests run, every call from the package into the package and, for each function, the tests (setup,
  call and teardown) that entered it.
- **Questions** ([make_questions.py](make_questions.py), fixed seed; all 48 with their keys in
  [questions.json](questions.json)), 12 of each kind per codebase:
  - *Who calls T directly?* Drawn only where every call written with T's name ran during the tests, so the key cannot
    miss a caller. 2 to 15 callers; half with a name defined more than once where there were enough.
  - *Which test functions run T?* 2 to 20 tests in the key; half called by a test directly, half only through other
    code. A claimed test in a test file the key's run did not run is neither right nor wrong.
- **Sessions** ([grep_bench.py](grep_bench.py)): a fresh `claude -p` (Claude Code 2.1.316) on Sonnet 5.5 for each
  question and arm, in its own copy of the codebase; tools Bash, Read, Grep, Glob and Skill; Claude Code's sandbox on;
  read-only shell commands only; reading the keys denied. The prompt is the same in every arm and names neither tool:
  it asks the question, says to read the code and not run it, and gives the answer format.
- **Each tool installed the way its own documentation says:**
  - FluidGraph: `fluidgraph build`, `fluidgraph install claude` (hooks, MCP server, skill).
  - graphify: `graphify extract . --code-only`, `graphify cluster-only . --no-label`, `graphify install --project
    --platform claude`, `graphify claude install` (skill, CLAUDE.md section, hooks). Its MCP server is optional in its
    docs and was not installed. Its communities were not named by a model, since that needs an API key.
- Both tools were used: FluidGraph in 45 of 48 sessions, graphify in 36.
- Grading needs no model: the lines after `ANSWER:` are read as `path::name` and compared with the key. Every answer,
  grade and tool count is in [answers.jsonl](answers.jsonl); one row per session in [results.csv](results.csv).
- A pilot on two questions outside the test set checked the mechanics. The one change after it was to allow `cd` and
  `echo` in every arm. The protocol, questions and keys were fixed before the test ran; every session ran once.

## Limits

- One model (Sonnet 5.5), two Python codebases, 48 questions. Other models, languages and kinds of question may differ.
- The keys are what the tests ran. A call or test path the tests never ran is not in them; tests in files the traced
  run did not run were left out of grading.
- Claude Code alone did well here because Sonnet read the code carefully; a weaker model, or a much larger codebase,
  may change the picture in either direction.
