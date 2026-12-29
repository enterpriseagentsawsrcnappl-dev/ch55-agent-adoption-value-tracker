import asyncio

from app import mcp_server
from app.agent import ReportingAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore
from tests.unit.conftest import CHANGE_LEAD


def _tool_names():
    return {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}


def _bind():
    store = MemoryStore()
    seed(store)
    mcp_server.bind(store, ReportingAgent(store, OfflineModel(), Settings()))


def test_mcp_server_exposes_the_six_adoption_tools():
    assert _tool_names() == {"adoption.by_team", "value.by_team", "value.record", "followup.low_use",
                             "summary.monthly", "assistant.ask"}


def test_mcp_adoption_tool_returns_team_rows():
    _bind()
    result = asyncio.run(mcp_server.mcp.call_tool("adoption.by_team", {"principal_id": CHANGE_LEAD, "month": "2026-02"}))
    assert "team-care" in str(result) and "pseudonym" not in str(result)


def test_mcp_assistant_tool_uses_the_bound_agent():
    _bind()
    result = asyncio.run(mcp_server.mcp.call_tool("assistant.ask", {"principal_id": CHANGE_LEAD,
                                                                   "question": "which teams need a follow-up",
                                                                   "month": "2026-02"}))
    assert "team-hr" in str(result)
