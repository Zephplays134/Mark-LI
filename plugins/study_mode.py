"""
plugins/study_mode.py — the MARK 100 addon's quiz-drill system.

"Quiz me on the water cycle" builds a short quiz with the model and puts it
on the board with player.show_quiz; the user answers at their own pace and
the finished result comes back to the conversation on its own. When they
report a score ("3 of 5 correct"), the model calls this tool again with
result='N of M correct' and the streak is kept in long-term memory, so the
next ask can open with it ("Back to 4 in a row, sir").

TWO RULES FROM AGENTS.md
    Model calls go through core.gemini (imported inside run(), so importing
    this file for tests never touches the network), and the plugin never
    touches a Qt widget: the board is reached only through the thread-safe
    player methods.
"""
from __future__ import annotations

import re
from datetime import date

_QUIZ_PROMPT = (
    "Write a short quiz on the topic below for a curious adult. Reply ONLY "
    "with JSON: {{\"questions\": [{{\"question\": str, \"options\": [str] or "
    "[] for a typed answer, \"answer\": str, \"note\": str (one sentence "
    "shown after answering)}}]}}. {count} questions, each answerable in a "
    "few words, mixed difficulty, no numbering inside the text.\n\nTopic: "
    "{topic}"
)

_RESULT_RE = re.compile(r"(\d+)\s*(?:/|of)\s*(\d+)", re.I)


def _validate_quiz(data) -> list[dict]:
    """Keep well-formed questions; anything else is dropped. [] → unusable."""
    rows = []
    if isinstance(data, dict):
        rows = data.get("questions") or []
    elif isinstance(data, list):
        rows = data
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        question = str(row.get("question") or "").strip()
        answer = str(row.get("answer") or "").strip()
        if not question or not answer:
            continue
        options = [str(o).strip() for o in (row.get("options") or [])
                   if str(o).strip()]
        out.append({"question": question, "options": options,
                    "answer": answer})
        note = str(row.get("note") or "").strip()
        if note:
            out[-1]["note"] = note
        if len(out) >= 10:
            break
    return out


def _grader(questions: list[dict]):
    """Exact, case-insensitive marking for option quizzes; None otherwise."""
    answers = {q["question"]: q["answer"] for q in questions
               if q.get("options")}
    if not answers:
        return None

    def grade(question: str, given: str):
        want = answers.get(question)
        if want is None or given is None:
            return None
        return str(given).strip().lower() == want.strip().lower()
    return grade


def _bump_streak(previous: str, score: int, total: int):
    """(new streak text, spoken line). Half right or better keeps a streak."""
    fields = dict(re.findall(r"(\w+)=([^ ]+)", previous or ""))
    try:
        streak = int(fields.get("streak", "0"))
        best = int(fields.get("best", "0"))
        rounds = int(fields.get("rounds", "0"))
    except ValueError:
        streak = best = rounds = 0
    kept = total > 0 and score * 2 >= total
    streak = streak + 1 if kept else 0
    best = max(best, streak)
    rounds += 1
    new = f"streak={streak} best={best} rounds={rounds} last={date.today().isoformat()}"
    if kept:
        spoken = (f"Streak saved: {streak} round{'s' if streak != 1 else ''} "
                  f"in a row, best {best}.")
    else:
        spoken = f"Round logged — the streak resets to 0. Best so far {best}."
    return new, spoken


def _record_result(result: str, remember=None) -> str:
    m = _RESULT_RE.search(str(result))
    if not m:
        return ("Tell me the score like '3 of 5 correct' and I will keep "
                "the streak.")
    score, total = int(m.group(1)), int(m.group(2))
    if total <= 0 or not 0 <= score <= total:
        return f"'{result}' does not work as a score. {_RESULT_HELP if False else 'Try something like 3 of 5 correct.'}"
    previous = ""
    if remember is not None:
        try:
            memory = remember("load")
            previous = str((memory or {}).get("notes", {}).get(
                "study_streak", {}).get("value", ""))
        except Exception:
            previous = ""
    new, spoken = _bump_streak(previous, score, total)
    if remember is not None:
        try:
            remember("save", new)
        except Exception:
            pass
    return spoken


_RESULT_HELP = "Try something like 3 of 5 correct."


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}

    result = str(params.get("result") or "").strip()
    if result:
        def remember(action, value=""):
            import memory.memory_manager as mm
            if action == "load":
                return mm.load_memory()
            return mm.remember("study_streak", value, category="notes")
        return _record_result(result, remember)

    topic = str(params.get("topic") or "").strip()
    if not topic:
        return ("Tell me a topic to drill — 'quiz me on Spanish verbs' — "
                "and I will put one on the board.")
    try:
        count = int(params.get("count") or 5)
    except (TypeError, ValueError):
        count = 5
    count = max(1, min(10, count))

    gemini = None
    try:
        from core import gemini
        gemini = gemini
    except Exception:
        gemini = None
    data = None
    if gemini is not None:
        try:
            data = gemini.as_json(_QUIZ_PROMPT.format(topic=topic, count=count),
                                  tier=gemini.FAST, timeout_ms=45_000)
        except Exception:
            data = None
    questions = _validate_quiz(data)
    if not questions:
        return (f"Sir, I could not build a quiz on {topic} just now — the "
                f"model is not answering. Ask me again in a minute.")

    if player is not None:
        try:
            player.show_quiz(topic, questions, grade=_grader(questions))
        except Exception:
            pass
    return (f"Quiz on {topic} is on your screen: {len(questions)} questions. "
            f"Answer at your own pace and tell me your score when you are "
            f"done, and I will keep the streak.")


PLUGIN = {
    "name": "study_mode",
    "description": (
        "Quiz drills with a streak. Trigger on 'quiz me on <topic>', 'study "
        "mode', 'test my knowledge of <topic>'. Builds the quiz on the board "
        "with show_quiz; after the user reports a score, call this tool "
        "AGAIN with result='N of M correct' to keep their streak. Not for "
        "general questions — it always drills."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {"type": "STRING",
                      "description": "What to drill, e.g. 'Spanish verbs'"},
            "count": {"type": "INTEGER",
                      "description": "Questions per round, 3 to 10. Default 5."},
            "result": {"type": "STRING",
                       "description": ("After a finished round: 'N of M "
                                       "correct'")},
        },
        "required": [],
    },
}
