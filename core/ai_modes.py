"""
core/ai_modes.py — the MarkVII 100 AI modes, named in one place.

The five ways to put this assistant to work, each already built elsewhere in
the tree. This registry exists so the HUD, the readme and any future settings
page quote the same names from the same place instead of each writing its own.
"""

from __future__ import annotations

from dataclasses import dataclass

MARK = "MARK VII 100"


@dataclass(frozen=True)
class AIMode:
    key: str
    name: str
    one_liner: str
    where: str


MODES: tuple[AIMode, ...] = (
    AIMode(
        "voice", "Voice mode",
        "The original live session: native audio in and out, screen and camera in context.",
        "core/gemini.py, providers/engine_pipeline.py",
    ),
    AIMode(
        "agent", "Agent mode",
        "Autonomous multi-step work on a time budget, announced by voice and interruptible.",
        "core/tasks/agents.py, agents/*.md",
    ),
    AIMode(
        "research", "Research mode",
        "The quote-checking pipeline: plan, investigate, review, write, verify.",
        "core/tasks/research.py",
    ),
    AIMode(
        "local", "Local & third-party model mode",
        "Whisper, Ollama, LM Studio, llama.cpp, vLLM, or any OpenAI-protocol API — nothing leaves the machine.",
        "providers/",
    ),
    AIMode(
        "web_search", "Multi-mode web search",
        "Four search modes in one tool: news, research, price, compare.",
        "actions/web_search.py",
    ),
    AIMode(
        "coder", "Coder mode",
        "The built-in coding agent: builds, runs and fixes whole projects from one request.",
        "actions/dev_agent.py, actions/code_helper.py",
    ),
)


def names() -> tuple[str, ...]:
    return tuple(mode.name for mode in MODES)


def summary() -> str:
    """One line for the activity log: every mode, by name."""
    return f"{MARK} AI modes active: " + ", ".join(names())
