# Claude Code alone, with FluidGraph 1.0.4, and with graphify: four kinds of question

**Result: the same accuracy, and FluidGraph is the cheapest.** 32 fresh questions on scikit-learn (8 of each kind),
each answered by Claude Code on Sonnet 5.5 three ways, 96 sessions, graded against what really ran.

| Kind (8 questions each) | Claude Code alone | + FluidGraph 1.0.4 | + graphify 0.9.129 |
|---|---|---|---|
| Who calls X directly? | 0.61, $0.80 | **0.70**, **$0.66** | 0.69, $0.67 |
| What does X call directly? | **0.92**, $0.53 | 0.87, $0.49 | 0.87, **$0.46** |
| What reaches X within 3 calls? | **0.39**, $0.82 | 0.35, **$0.62** | 0.38, $0.80 |
| Which tests run X? | **0.92**, $1.73 | 0.89, **$1.31** | **0.92**, $1.70 |
| **All 32** | 0.71, $3.88, 5.03M tokens, 12.9 min | 0.70, **$3.07, 3.28M tokens, 9.6 min** | 0.72, $3.63, 4.66M tokens, 12.1 min |

Each cell: answer score (F1, the mean over questions) and cost.

- **FluidGraph vs Claude Code alone:** as right (better on 5 questions, worse on 5); cheaper on 23 of 32 (sign test
  p = 0.02), 35% fewer tokens, 26% less time.
- **FluidGraph vs graphify:** as right (3 better, 4 worse); 15% cheaper and 30% fewer tokens in total, but cheaper on
  only 17 of 32 questions, which is not a significant difference.
- **graphify vs Claude Code alone:** as right (4 better, 2 worse); cheaper on 20 of 32 (p = 0.22).

## A second, smaller run: 12 "what reaches it within 3 calls" questions

Run first, with the same three arms (FluidGraph 1.0.3 here), 36 sessions:

| | F1 | Cost | Tokens | Time |
|---|---|---|---|---|
| Claude Code alone | 0.68 | $1.23 | 1.34M | 4.8 min |
| + FluidGraph 1.0.3 | **0.71** | **$0.97** | **1.18M** | **3.5 min** |
| + graphify | 0.69 | $1.15 | 1.43M | 4.6 min |

No difference here is significant (12 questions).

## How it was run

- **Codebase:** scikit-learn 1.8.0 as installed by pip (Python 3.14), without compiled files: 644 files, about 3.2M
  tokens of Python.
- **Answer keys from the running program.** `truth_trace.py` (in [../plain-search](../plain-search)) records every call
  scikit-learn makes into itself, and which tests entered each function, while scikit-learn's own tests run.
  - *Who calls X:* the functions that really called X (module level left out), 2 to 15.
  - *What X calls:* the definitions in scikit-learn that X really called, 2 to 15.
  - *What reaches X:* non-test functions that reached X within 3 calls, 2 to 30.
  - *Which tests:* tests that entered X and passed or failed, 2 to 20; graded as in the first test (a test listed from
    a file that did not run, or that was skipped, counts as neither right nor wrong).
- **Questions** ([make_suite.py](make_suite.py), [make_reach.py](make_reach.py); fixed seeds; all keys in
  [questions_suite.json](questions_suite.json) and [questions_reach.json](questions_reach.json)): drawn blind to how
  any tool does on them, leaving out every target used in the earlier tests.
- **Sessions:** the runner of the first test, unchanged ([../plain-search/grep_bench.py](../plain-search/grep_bench.py)):
  a fresh `claude -p` per question and arm (Claude Code 2.1.316, Sonnet 5.5, tools Bash, Read, Grep, Glob, Skill), in its
  own copy of the codebase, read-only commands only, the answer keys unreadable, a $3 cap per session. Only the question
  text differs by kind ([suite_bench.py](suite_bench.py), [reach_bench.py](reach_bench.py)), and the FluidGraph arm
  runs 1.0.4.
- **Arms:** *alone* has nothing added; *FluidGraph* was installed the way its README says (`fluidgraph build`,
  `fluidgraph install claude`: hooks, MCP server, skill); *graphify* 0.9.129 likewise (`graphify extract . --code-only`,
  `graphify install --project --platform claude`, `graphify claude install`).
- **Grading:** a listed function is right if it is in the key (a nested function counts for the one around it);
  F1 from precision and recall per question, then averaged.
- **Files:** [results.csv](results.csv) (one row per session), [answers.jsonl](answers.jsonl) (each session's answer,
  grade and tool calls).

## Run it again

1. Install scikit-learn, FluidGraph and graphify; record the truth with `truth_trace.py` on scikit-learn's tests.
2. Build the three arm folders as described in [../plain-search/README.md](../plain-search/README.md).
3. `python3 suite_bench.py run --par 4` (and `python3 reach_bench.py run --par 4`). Each needs the `claude` CLI signed in.

## Limits

- One model (Sonnet 5.5), one codebase, 32 + 12 questions: small differences in accuracy cannot be told apart here.
- Costs are Claude Code's own reported cost per session at API prices.
- Questions about Python call structure only.
