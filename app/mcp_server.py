"""MCP server exposing the adoption tools (Model Context Protocol, official Python SDK / FastMCP).

Run over stdio for an MCP client:  python -m app.mcp_server
Each tool takes `principal_id`, which the host verifies; the tool checks the role before acting.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from mcp.server.fastmcp import FastMCP

from app import tools
from app.agent import ReportingAgent
from app.config import get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store

mcp = FastMCP("agent-adoption-value-tracker")
_store: Store | None = None
_agent: ReportingAgent | None = None


def bind(store: Store, agent: ReportingAgent) -> None:
    global _store, _agent
    _store, _agent = store, agent


def _s() -> Store:
    global _store, _agent
    if _store is None:
        settings = get_settings()
        store = build_store(settings.database_url)
        seed(store)
        bind(store, ReportingAgent(store, build_model(settings), settings))
    assert _store is not None
    return _store


def _a() -> ReportingAgent:
    _s()
    assert _agent is not None
    return _agent


@mcp.tool(name="adoption.by_team")
def adoption_by_team(principal_id: str, month: str) -> list[dict[str, Any]]:
    """Team-level sessions and active-user counts for a month (YYYY-MM). No individual identities."""
    return tools.adoption_by_team(_s(), principal_id, month)


@mcp.tool(name="value.by_team")
def value_by_team(principal_id: str, month: str) -> list[dict[str, Any]]:
    """Value totals by team and metric for a month. Change lead or executive sponsor."""
    return tools.value_by_team(_s(), principal_id, month)


@mcp.tool(name="value.record")
def value_record(principal_id: str, team: str, month: str, metric_id: str, value: float, note: str) -> dict[str, Any]:
    """Record a value note for the caller's own team, linked to a known metric. Team lead only."""
    return tools.record_value_note(_s(), principal_id, team, month, metric_id, value, note)


@mcp.tool(name="followup.low_use")
def followup_low_use(principal_id: str, month: str) -> list[dict[str, Any]]:
    """Open follow-ups for teams below the low-use threshold. Change lead only."""
    return tools.flag_low_use(_s(), principal_id, month, get_settings().low_use_threshold)


@mcp.tool(name="summary.monthly")
def summary_monthly(principal_id: str, month: str) -> dict[str, Any]:
    """Build (or return) the monthly summary. Change lead only."""
    return tools.monthly_summary(_s(), principal_id, month, get_settings().low_use_threshold)


@mcp.tool(name="assistant.ask")
def assistant_ask(principal_id: str, question: str, month: str | None = None) -> dict[str, Any]:
    """Ask the reporting assistant. It can only call the team-level tools on its allow-list."""
    return asdict(_a().ask(principal_id, question, month))


if __name__ == "__main__":
    mcp.run()
