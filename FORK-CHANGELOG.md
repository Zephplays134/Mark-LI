# Fork changelog

## MARK 100 addon R3 — 2026-12-21

- **C.Y.B.E.R HUD skin.** `gui/theme.py` now ships a skin pass toward the C.Y.B.E.R HUD look: deeper background, brighter panel borders. It is the default (`config/api_keys.json` → `"mark100": {"hud_skin": "cyber"}`); set `"hud_skin": "classic"` to go back to the stock Mark LVIII palette. The skin rewrites the palette defaults before any accent re-derivation, so picking an accent colour still hue-shifts the whole theme on top of it.
- **Status snapshot cache.** `actions/system_monitor.py`: rapid-fire "system status" asks inside 5 seconds answer from one probe instead of one each (`"system_status_cache_seconds"`, 0 disables).
- **Tests:** tools/test_mark100.py now carries 13 tests, all passing.



## MARK 100 addon R2 — 2026-12-21

- **Startup sweep runs in parallel.** The six readiness checks in `core/startup_health.py` used to run back to back; startup waited for the sum of their times. They now run at once in their own threads, the report waits only for the slowest one, and a check that stalls longer than 15 seconds reports CHECK FAILED instead of holding up the window.
- **Calculator speaks data and time.** `actions/calculator.py` now converts data sizes (kb/mb/gb/tb, decimal, plus KiB/MiB/GiB/TiB binary) and time spans (msec/s/min/h/days/weeks). "2 gb to mb", "3 hours to min" and friends are exact on-device. Milliseconds are spelled "msec" so they never collide with m/s (speed).
- **Tests:** tools/test_mark100.py now carries 12 tests, all passing.
- R1 (2026-12-20) below.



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

## MARK 100 addon R4 — 2026-12-26

Three new systems on top of R1-R3 (all stdlib, no new dependencies):

- **World clock** (`actions/world_clock.py`): "time in tokyo", "time difference
  between london and tokyo" and "9am new york to london" are now computed
  on-device with Python's own zone data (about 70 cities and their common
  aliases), so the model stops guessing hours. Where the machine has no zone
  database (Windows without `tzdata`), it answers from standard offsets and
  says so. `core/prompt.txt` carries a [TIMEZONE] block that routes every
  time-zone question to it.
- **Study drills** (`plugins/study_mode.py`): "quiz me on Spanish verbs"
  builds a short quiz on the board (`player.show_quiz`), marks option
  questions itself, and keeps a streak in long-term memory when the user
  reports a score. Model unavailable → a spoken error, never a crash.
- **Fo bridge** (`plugins/fo_bridge.py`): "ask Fo to ..." hands the request
  to the user's Wajo assistant by opening a pre-filled email draft in their
  own mail program (default `pdiger12093@fo.wajo.ai`, override under
  `mark100` → `fo_email`). Nothing sends by itself; the reply lands in the
  inbox they send it from.
- Version marker: `MARK LVIII 100 R4`.
- Tests: `python3 tools/test_mark100.py` now carries 35 tests, all passing.
