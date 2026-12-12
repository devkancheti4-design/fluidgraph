# Benchmarks

Every number FluidGraph claims comes from one of these folders. Each holds the questions with their answer keys, every
answer, the scripts that produced them, and a README that says how to run it again. Answer keys come from the running
program (calls recorded while the codebase's own tests ran), never from any of the tools being compared.

| Folder | What it asks | Who answers | Result in one line |
|---|---|---|---|
| [claude-code-suite](claude-code-suite) | 32 questions of 4 kinds + 12 "what reaches it" questions on scikit-learn | Claude Code (Sonnet 5.5): alone, with FluidGraph 1.0.4, with graphify | Same accuracy (F1 0.70 / 0.70 / 0.72); FluidGraph 21% cheaper than Claude Code alone with 35% fewer tokens (cheaper on 23 of 32, p = 0.02) |
| [plain-search](plain-search) | 48 questions (who calls it, which tests reach it) on joblib and scikit-learn | Claude Code (Sonnet 5.5): alone, with FluidGraph 1.0.3, with graphify | FluidGraph 1.0.3 38% cheaper but less right (F1 0.84 vs 0.94); its `tests` list was the weak spot, fixed in 1.0.4 |
| [large-context](large-context) | 38 "what reaches it within 3 calls" questions on scikit-learn (3.2M tokens) | No model: FluidGraph vs grep done round by round | 1 lookup and ~340 tokens vs ~190 lookups and ~150,000 tokens; F1 0.32 vs 0.08 |
| [scale](scale) | 109 Python libraries, 76.6M tokens of code | No model: FluidGraph vs graphify | Faster build on 107 of 109, 4.8x less disk, "who calls" lookups answered 58% vs 39% |

What the numbers support, and what they don't:

- **Supported:** with FluidGraph, Claude Code answers code-structure questions as well as it does alone and as well as
  with graphify, for less: 21% cheaper and 35% fewer tokens than alone (p = 0.02). FluidGraph builds faster, takes far
  less disk, and on a 3-million-token codebase answers "what reaches this?" in one lookup that grep needs ~190 for.
- **Not supported:** that FluidGraph makes Claude Code more *accurate* than Claude Code alone or than graphify. In every
  test with Claude Code the accuracy differences are small and not significant, and in the first test (1.0.3) Claude
  Code alone was more right.
