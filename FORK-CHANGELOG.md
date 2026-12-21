# Fork changelog

Changes this fork (Zephplays134/Mark-LI) carries on top of the upstream Mark
LVIII release. The upstream app itself is described in readme.md.

## MARK 100 addon R1 — 2026-12-20

Speed and smarts on top of Mark LVIII (and today's safety-center and
memory-learning upgrades):

- **Repeat-ask caches** in `actions/web_search.py`: the tool's finished
  answers are served again for 2 minutes (`answer_cache_minutes`) and raw
  DuckDuckGo results for 10 minutes (`search_cache_minutes`), so a question
  asked twice is instant and stops burning the grounding quota and the
  rate-limit budget. Configurable under `"mark100"` in `config/api_keys.json`;
  `0` disables.
- **Parallel comparisons**: `_compare` fetches every item at once (was one
  after another).
- **New `calculator` tool** (`actions/calculator.py`): exact on-device
  arithmetic, percentages, unit conversions (length, mass, volume, speed,
  temperature) and date differences, with a whitelist evaluator (no imports,
  no calls, no file access) and a `core/prompt.txt` [PRECISION] block that
  routes every numeric request to it.
- Version marker: `MARK LVIII 100 R1`.
- Tests: `python3 tools/test_mark100.py`.

Honest note: "100x" is not a measurement anyone took. The measured-style gains
here are: repeat asks answered without the network, comparisons fetched in
parallel, and math computed exactly instead of predicted.
