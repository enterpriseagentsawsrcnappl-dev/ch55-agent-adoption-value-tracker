"""Reporting assistant: a plain function-calling loop (no approval gate, so no LangGraph).

The model proposes one tool call per step or writes the final answer. The loop:
  - runs only tools on the allow-list below;
  - keeps only the arguments each tool declares (a model cannot add a user id or a team);
  - passes the principal from the verified session, so the tool's role check still applies;
  - stops after `max_agent_steps`.
Every tool result is team-level, so the answer cannot name an individual.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from typing import Any

from app import tools
from app.config import Settings
from app.llm import ChatModel
from app.store import Store


@dataclass
class Answer:
    answer: str
    tools_used: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)


class ReportingAgent:
    def __init__(self, store: Store, model: ChatModel, settings: Settings) -> None:
        self._store = store
        self._model = model
        self._settings = settings
        threshold = settings.low_use_threshold
        self._tools: dict[str, tuple[Any, set[str]]] = {
            "adoption_by_team": (partial(tools.adoption_by_team, store), {"month"}),
            "value_by_team": (partial(tools.value_by_team, store), {"month"}),
            "flag_low_use": (partial(tools.flag_low_use, store, threshold=threshold), {"month"}),
            "monthly_summary": (partial(tools.monthly_summary, store, threshold=threshold), {"month"}),
        }

    def ask(self, principal_id: str | None, question: str, month: str | None = None) -> Answer:
        tools.require_role(self._store, principal_id, tools.ALL_ROLES)
        trace: list[str] = []
        used: list[str] = []
        history: list[dict[str, Any]] = []
        for _ in range(self._settings.max_agent_steps):
            action = self._model.next_action(question, month, history)
            if "final" in action:
                trace.append("final")
                return Answer(answer=tools.mask_pii(action["final"]), tools_used=used, trace=trace)
            name = action.get("tool")
            if name not in self._tools:
                trace.append(f"refused_tool:{name}")
                history.append({"tool": name, "error": "tool is not on the allow-list"})
                continue
            fn, allowed = self._tools[name]
            proposed = action.get("args") or {}
            dropped = sorted(set(proposed) - allowed)
            if dropped:
                trace.append(f"dropped_args:{','.join(dropped)}")
            args = {k: v for k, v in proposed.items() if k in allowed}
            if "month" in allowed and "month" not in args and month:
                args["month"] = month
            try:
                result = fn(principal_id, **args)
            except tools.ToolError as err:
                trace.append(f"tool_error:{name}:{err.code}")
                history.append({"tool": name, "error": err.message})
                continue
            used.append(name)
            trace.append(f"tool:{name}")
            history.append({"tool": name, "result": result})
        trace.append("step_limit")
        return Answer(answer="I could not finish within the step limit.", tools_used=used, trace=trace)
