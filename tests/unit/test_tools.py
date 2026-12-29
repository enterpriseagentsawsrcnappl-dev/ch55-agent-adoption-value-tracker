from datetime import UTC, datetime

import pytest

from app import tools
from app.seed import make_platform_logs, seed
from app.store import MemoryStore
from app.tools import ToolError
from tests.unit.conftest import CARE_LEAD, CHANGE_LEAD, ENG_LEAD, SPONSOR


def _raw_total(store, team, month):
    return sum(line["sessions"] for line in store.list("platform_log") if line["team"] == team and line["month"] == month)


def test_usage_counts_match_platform_logs_within_one_percent(store):
    # PRD acceptance: usage counts match platform logs within 1%.
    for team in ("team-finance", "team-care", "team-eng", "team-hr"):
        reported = {r["team"]: r["sessions"] for r in tools.adoption_by_team(store, CHANGE_LEAD, "2026-02")}[team]
        expected = _raw_total(store, team, "2026-02")
        assert abs(reported - expected) <= 0.01 * expected


def test_collect_usage_stores_team_rows_idempotently(store):
    first = tools.collect_usage(store, CHANGE_LEAD, "2026-01")
    again = tools.collect_usage(store, CHANGE_LEAD, "2026-01")
    assert len(first) == len(again) == 4
    assert len(store.list("usage")) == 4


def test_reports_contain_no_individual_identity(store):
    # PRD acceptance: reports contain no individual user identity.
    pseudonyms = {line["pseudonym"] for line in make_platform_logs()}
    report = tools.monthly_summary(store, CHANGE_LEAD, "2026-02", 20)
    rows = tools.adoption_by_team(store, CHANGE_LEAD, "2026-02")
    blob = str(report) + str(rows)
    assert not any(p in blob for p in pseudonyms)
    assert all(set(r) <= {"team", "month", "sessions", "active_users"} for r in rows)


def test_team_lead_records_value_linked_to_a_metric(store):
    # PRD acceptance: each value note links to a metric.
    note = tools.record_value_note(store, CARE_LEAD, "team-care", "2026-03", "M-HOURS", 12.5, "Saved on rota swaps")
    assert note["metric_id"] == "M-HOURS" and note["value"] == 12.5


def test_value_note_with_unknown_metric_is_refused(store):
    with pytest.raises(ToolError) as err:
        tools.record_value_note(store, CARE_LEAD, "team-care", "2026-03", "M-MADE-UP", 1.0, "x")
    assert err.value.code == "invalid"


def test_team_lead_cannot_record_for_another_team(store):
    with pytest.raises(ToolError) as err:
        tools.record_value_note(store, CARE_LEAD, "team-eng", "2026-03", "M-HOURS", 1.0, "x")
    assert err.value.code == "forbidden"


def test_value_note_text_is_masked(store):
    note = tools.record_value_note(store, ENG_LEAD, "team-eng", "2026-03", "M-COST", 10.0, "ask dev@example.test")
    assert "example.test" not in note["note"]


def test_negative_value_is_refused(store):
    with pytest.raises(ToolError):
        tools.record_value_note(store, ENG_LEAD, "team-eng", "2026-03", "M-COST", -1.0, "x")


def test_value_totals_by_team_and_metric(store):
    value = tools.value_by_team(store, SPONSOR, "2026-02")
    assert value == [{"team": "team-care", "metric_id": "M-TICKETS", "total": 340.0, "notes": 1}]


def test_low_use_team_gets_one_follow_up(store):
    flags = tools.flag_low_use(store, CHANGE_LEAD, "2026-02", 20)
    assert [f["team"] for f in flags] == ["team-hr"]
    again = tools.flag_low_use(store, CHANGE_LEAD, "2026-02", 20)
    assert len(store.list("follow_up")) == 1 and again[0]["id"] == flags[0]["id"]


def test_monthly_summary_shows_quality_cost_and_incidents_together(store):
    summary = tools.monthly_summary(store, CHANGE_LEAD, "2026-02", 20)
    assert summary["teams"] and summary["values"] and summary["follow_up_teams"] == ["team-hr"]
    assert summary["total_sessions"] == sum(r["sessions"] for r in summary["teams"])


def test_monthly_summary_generates_unattended_and_is_idempotent(store):
    # PRD acceptance: monthly summary generates unattended (the job needs no principal).
    first = tools.run_monthly_job(store, "2026-01", 20, datetime(2026, 2, 1, tzinfo=UTC))
    second = tools.run_monthly_job(store, "2026-01", 20, datetime(2026, 2, 2, tzinfo=UTC))
    assert first == second and len(store.list("summary")) == 1


def test_team_lead_sees_only_own_team_notes(store):
    notes = tools.list_value_notes(store, CARE_LEAD, "2026-02")
    assert notes and all(n["team"] == "team-care" for n in notes)
    assert tools.list_value_notes(store, ENG_LEAD, "2026-02") == []


def test_low_use_flags_are_change_lead_only(store):
    with pytest.raises(ToolError) as err:
        tools.flag_low_use(store, CARE_LEAD, "2026-02", 20)
    assert err.value.code == "forbidden"


def test_unknown_principal_is_denied(store):
    with pytest.raises(ToolError) as err:
        tools.adoption_by_team(store, "NOBODY", "2026-02")
    assert err.value.code == "forbidden"


def test_invalid_month_is_rejected(store):
    with pytest.raises(ToolError) as err:
        tools.adoption_by_team(store, CHANGE_LEAD, "February")
    assert err.value.code == "invalid"


def test_seed_is_idempotent():
    store = MemoryStore()
    seed(store)
    seed(store)
    assert len(store.list("staff")) == 4 and len(store.list("platform_log")) == 3 * 4 * 5
