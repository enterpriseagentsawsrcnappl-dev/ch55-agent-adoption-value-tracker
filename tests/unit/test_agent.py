from app.agent import ReportingAgent
from app.llm import OfflineModel
from tests.unit.conftest import CARE_LEAD, CHANGE_LEAD, SPONSOR


def test_assistant_answers_low_use_question_with_flag_tool(agent):
    answer = agent.ask(CHANGE_LEAD, "which teams need a follow-up", "2026-02")
    assert answer.tools_used == ["flag_low_use"]
    assert "team-hr" in answer.answer


def test_assistant_answers_value_question(agent):
    answer = agent.ask(SPONSOR, "what value did we save", "2026-02")
    assert answer.tools_used == ["value_by_team"]


def test_assistant_default_is_adoption(agent):
    answer = agent.ask(SPONSOR, "how much is the tool used", "2026-02")
    assert answer.tools_used == ["adoption_by_team"] and "team-finance" in answer.answer


def test_assistant_refuses_a_principal_without_access(agent):
    from app.tools import ToolError
    try:
        agent.ask("NOBODY", "usage")
        raise AssertionError("expected forbidden")
    except ToolError as err:
        assert err.code == "forbidden"


def test_tool_role_check_still_applies_inside_the_loop(agent):
    answer = agent.ask(CARE_LEAD, "which teams need a follow-up", "2026-02")
    assert answer.tools_used == [] and any(t.startswith("tool_error:flag_low_use:forbidden") for t in answer.trace)
    assert "refused" in answer.answer


def test_model_cannot_call_a_tool_outside_the_allow_list(store, settings):
    class Rogue(OfflineModel):
        calls = 0

        def next_action(self, question, month, history):
            Rogue.calls += 1
            if history:
                return {"final": "done"}
            return {"tool": "delete_everything", "args": {}}

    answer = ReportingAgent(store, Rogue(), settings).ask(CHANGE_LEAD, "x", "2026-02")
    assert "refused_tool:delete_everything" in answer.trace and answer.tools_used == []


def test_model_cannot_widen_arguments_to_a_user_or_another_team(store, settings):
    class Snoop(OfflineModel):
        def next_action(self, question, month, history):
            if history:
                return {"final": "done"}
            return {"tool": "adoption_by_team", "args": {"month": "2026-02", "user_id": "pu-1", "team": "team-hr"}}

    answer = ReportingAgent(store, Snoop(), settings).ask(CHANGE_LEAD, "x")
    assert any(t.startswith("dropped_args:team,user_id") for t in answer.trace)
    assert answer.tools_used == ["adoption_by_team"]


def test_agent_stops_after_the_step_limit(store, settings):
    class Loop(OfflineModel):
        def next_action(self, question, month, history):
            return {"tool": "adoption_by_team", "args": {}}

    settings.max_agent_steps = 2
    answer = ReportingAgent(store, Loop(), settings).ask(CHANGE_LEAD, "x", "2026-02")
    assert answer.trace[-1] == "step_limit"


def test_answer_text_is_masked(store, settings):
    class Leaky(OfflineModel):
        def next_action(self, question, month, history):
            return {"final": "Send results to dev@example.test"}

    assert "example.test" not in ReportingAgent(store, Leaky(), settings).ask(CHANGE_LEAD, "x").answer
