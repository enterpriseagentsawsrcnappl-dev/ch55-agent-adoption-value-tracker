import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import ReportingAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore
from tests.unit.conftest import CARE_LEAD, CHANGE_LEAD, SPONSOR

CL = {"X-Principal-Id": CHANGE_LEAD}
TL = {"X-Principal-Id": CARE_LEAD}
EX = {"X-Principal-Id": SPONSOR}


@pytest.fixture
def client():
    store = MemoryStore()
    seed(store)
    settings = Settings(model_provider="offline")
    main._state["store"] = store
    main._state["agent"] = ReportingAgent(store, OfflineModel(), settings)
    return TestClient(main.app)


def test_health(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_missing_header_is_unauthenticated_envelope(client):
    r = client.get("/v1/adoption", params={"month": "2026-02"})
    assert r.status_code == 401 and r.json()["code"] == "unauthenticated"


def test_unknown_principal_is_forbidden(client):
    r = client.get("/v1/adoption", params={"month": "2026-02"}, headers={"X-Principal-Id": "NOBODY"})
    assert r.status_code == 403 and r.json()["code"] == "forbidden"


def test_bad_month_is_a_validation_error_in_the_envelope(client):
    r = client.get("/v1/adoption", params={"month": "Feb"}, headers=CL)
    assert r.status_code == 422 and r.json()["code"] == "invalid"


def test_adoption_endpoint_returns_team_rows_only(client):
    rows = client.get("/v1/adoption", params={"month": "2026-02"}, headers=CL).json()
    assert {r["team"] for r in rows} == {"team-finance", "team-care", "team-eng", "team-hr"}
    assert all("pseudonym" not in r for r in rows)


def test_collect_endpoint_is_change_lead_only(client):
    assert client.post("/v1/usage/collect", params={"month": "2026-02"}, headers=TL).status_code == 403
    assert client.post("/v1/usage/collect", params={"month": "2026-02"}, headers=CL).status_code == 200


def test_value_note_endpoint_creates_linked_note(client):
    body = {"team": "team-care", "month": "2026-03", "metric_id": "M-HOURS", "value": 4.0, "note": "rota swaps"}
    r = client.post("/v1/value-notes", json=body, headers=TL)
    assert r.status_code == 201 and r.json()["metric_id"] == "M-HOURS"


def test_value_note_for_unknown_metric_is_422(client):
    body = {"team": "team-care", "month": "2026-03", "metric_id": "M-NOPE", "value": 4.0, "note": "x"}
    r = client.post("/v1/value-notes", json=body, headers=TL)
    assert r.status_code == 422 and r.json()["code"] == "invalid"


def test_value_note_body_validation(client):
    r = client.post("/v1/value-notes", json={"team": "team-care", "month": "2026-03", "metric_id": "M-HOURS",
                                             "value": -1, "note": "x"}, headers=TL)
    assert r.status_code == 422 and r.json()["code"] == "invalid"


def test_follow_up_and_summary_endpoints(client):
    flags = client.post("/v1/follow-ups/low-use", params={"month": "2026-02"}, headers=CL).json()
    assert [f["team"] for f in flags] == ["team-hr"]
    summary = client.post("/v1/summaries/2026-02", headers=CL).json()
    assert summary["follow_up_teams"] == ["team-hr"]
    assert client.get("/v1/summaries", headers=EX).status_code == 200


def test_sponsor_cannot_open_follow_ups(client):
    assert client.post("/v1/follow-ups/low-use", params={"month": "2026-02"}, headers=EX).status_code == 403


def test_assistant_endpoint_answers_with_tools_used(client):
    r = client.post("/v1/assistant/ask", json={"question": "which teams need a follow-up", "month": "2026-02"}, headers=CL)
    assert r.status_code == 200 and r.json()["tools_used"] == ["flag_low_use"]


def test_assistant_question_must_not_be_empty(client):
    assert client.post("/v1/assistant/ask", json={"question": ""}, headers=CL).status_code == 422


def test_metrics_and_summaries_list(client):
    assert len(client.get("/v1/metrics", headers=CL).json()) == 3


def test_openapi_documents_every_route_with_summary_and_tags(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/me", "/v1/metrics", "/v1/adoption", "/v1/usage/collect", "/v1/value", "/v1/value-notes",
                 "/v1/follow-ups/low-use", "/v1/follow-ups", "/v1/summaries/{month}", "/v1/summaries",
                 "/v1/assistant/ask"):
        operation = next(iter(spec["paths"][path].values()))
        assert operation["summary"] and operation["tags"], path
    assert client.get("/docs").status_code == 200
