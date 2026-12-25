# 355 Find it in the manual in my own words

Manual search matches exact words. On a four-page sample (Dec 25), 5 of 7 everyday questions found nothing: "the gripper won't shut" does not find "Clamp does not close", and no Spanish question finds an English manual. One of the 5 was a punctuation bug, fixed on its own. The model may rephrase and try again, but without AI on, or when it guesses wrong, a person is told the manual does not cover it.

Pattern: search by words and by meaning together, then refuse when both are weak (Typed Agentic RAG and Local Hybrid Search in github.com/Shubhamsaboo/awesome-llm-apps, Apache-2.0). Take the pattern, not the code or their frameworks.

1. First, without AI: word stems, accents, and a reviewed list of plant words that mean the same (clamp/gripper/jaw, slip/slippage, shake/vibration), English and Spanish. Ship this even if step 2 is off.
2. Then by meaning: small embeddings per manual passage, made when the file is read, behind the same AI switch and per-company limits. There is no table for passages yet. (`catalog_part.embedding` in migration 0001 has never been filled: leave it, and say in the PR whether to drop it.) Provider behind an interface like `LLMClient`; a fake for tests. Sending text to a provider follows the company's AI setting; off means step 1 only.
3. Fault codes and catalog numbers always match exactly and come first. A near code is never offered as the code.
4. Every result shows the page and the exact words from it. Weak on both: "not in the manuals on file", as now.
5. Same search for line main notes, past fixes and work orders, so an answer in one is not missed.

Measure before and after with a set of at least 60 questions (English and Spanish, with and without an answer): right page in the first 3, wrong answers given, time, and cost per 1000 pages. Put the table in the PR. Refusals must not get worse.

Owns: `troubleshoot/tools.py` search, a search module, the embedding job, store and migration 0355, evals, tests. RLS on anything new; no reading across companies.

Done means: tests first, FakeLLM and fake embeddings only, synthetic manuals labelled as sample, no key-shaped literals, update the matching `map/` card and `CONTEXT.md`. Normal PR; read CI with gh, fix and push until green. Report under 200 words.
