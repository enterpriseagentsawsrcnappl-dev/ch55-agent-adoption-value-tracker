"""HTTP API for the agent adoption and value tracker. Swagger UI at /docs, OpenAPI at /openapi.json.

The caller identifies itself with X-Principal-Id (set by the gateway). Reports are team-level only.
Errors use the envelope {"code", "message"}.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools
from app.agent import ReportingAgent
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store
from app.tools import ToolError

app = FastAPI(
    title="Agent Adoption and Value Tracker (ch55)",
    version="0.1.0",
    description="Team-level agent usage from platform logs, value notes linked to metrics, low-use follow-ups, "
                "a monthly summary, and a reporting assistant. No individual identities. Synthetic data only. "
                "PRD: PRD-CH55-AGENT-ADOPTION-VALUE-TRACKER.",
)

STATUS_FOR_CODE = {"unauthenticated": 401, "forbidden": 403, "not_found": 404, "conflict": 409, "invalid": 422}
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"


class ErrorOut(BaseModel):
    code: str
    message: str


class StaffOut(BaseModel):
    id: str
    name: str
    role: str
    team: str | None = None


class AdoptionOut(BaseModel):
    team: str
    month: str
    sessions: int
    active_users: int = Field(description="Count of distinct pseudonymous users; no identities are returned.")


class ValueOut(BaseModel):
    team: str
    metric_id: str
    total: float
    notes: int


class ValueNoteIn(BaseModel):
    team: str = Field(min_length=1, max_length=40)
    month: str = Field(pattern=MONTH_PATTERN, examples=["2026-02"])
    metric_id: str = Field(min_length=1, max_length=40, description="Must refer to a known metric.")
    value: float = Field(ge=0, description="Value in the metric's unit.")
    note: str = Field(min_length=1, max_length=500)


class ValueNoteOut(BaseModel):
    team: str
    month: str
    metric_id: str
    value: float
    note: str
    author: str
    recorded_at: str


class MetricOut(BaseModel):
    id: str
    name: str
    unit: str


class FollowUpOut(BaseModel):
    id: str
    team: str
    month: str
    sessions: int
    threshold: int
    status: str


class SummaryOut(BaseModel):
    id: str
    month: str
    threshold: int
    teams: list[dict[str, Any]]
    values: list[dict[str, Any]]
    follow_up_teams: list[str]
    total_sessions: int
    generated_at: str


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=300, examples=["Which teams need a follow-up?"])
    month: str | None = Field(default=None, pattern=MONTH_PATTERN)


class AskOut(BaseModel):
    answer: str
    tools_used: list[str]
    trace: list[str]


_state: dict[str, Any] = {}


def get_store() -> Store:
    return _state["store"]


def get_agent() -> ReportingAgent:
    return _state["agent"]


def get_principal(request: Request) -> str:
    principal = request.headers.get("X-Principal-Id")
    if not principal:
        raise ToolError("unauthenticated", "X-Principal-Id header is required")
    return principal


@app.on_event("startup")
def startup() -> None:
    settings: Settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    _state["store"] = store
    _state["agent"] = ReportingAgent(store, build_model(settings), settings)
    mcp_server.bind(store, _state["agent"])


@app.exception_handler(ToolError)
async def tool_error(request: Request, exc: ToolError) -> JSONResponse:
    return JSONResponse(status_code=STATUS_FOR_CODE.get(exc.code, 400), content={"code": exc.code, "message": exc.message})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0]
    where = ".".join(str(part) for part in first.get("loc", []))
    return JSONResponse(status_code=422, content={"code": "invalid", "message": f"{where}: {first.get('msg')}"})


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, Any]:
    settings = get_settings()
    return {"status": "ok", "model": settings.model_provider, "store": "postgres" if settings.database_url else "memory"}


@app.get("/v1/me", response_model=StaffOut, tags=["identity"], summary="Who the caller is and its role",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def me(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> StaffOut:
    return StaffOut(**tools.require_role(store, principal, tools.ALL_ROLES))


@app.get("/v1/metrics", response_model=list[MetricOut], tags=["value"], summary="Known value metrics",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def metrics(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> list[MetricOut]:
    tools.require_role(store, principal, tools.ALL_ROLES)
    return [MetricOut(**m) for m in store.list("metric")]


@app.get("/v1/adoption", response_model=list[AdoptionOut], tags=["adoption"],
         summary="Usage by team for a month (collected from platform logs)",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def adoption(month: str = Query(pattern=MONTH_PATTERN), principal: str = Depends(get_principal),
             store: Store = Depends(get_store)) -> list[AdoptionOut]:
    return [AdoptionOut(**r) for r in tools.adoption_by_team(store, principal, month)]


@app.post("/v1/usage/collect", response_model=list[AdoptionOut], tags=["adoption"],
          summary="Store the month's team-level usage from platform logs (change lead)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def collect(month: str = Query(pattern=MONTH_PATTERN), principal: str = Depends(get_principal),
            store: Store = Depends(get_store)) -> list[AdoptionOut]:
    return [AdoptionOut(**r) for r in tools.collect_usage(store, principal, month)]


@app.get("/v1/value", response_model=list[ValueOut], tags=["value"], summary="Value by team and metric for a month",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def value(month: str = Query(pattern=MONTH_PATTERN), principal: str = Depends(get_principal),
          store: Store = Depends(get_store)) -> list[ValueOut]:
    return [ValueOut(**r) for r in tools.value_by_team(store, principal, month)]


@app.post("/v1/value-notes", response_model=ValueNoteOut, status_code=201, tags=["value"],
          summary="Team lead records a value for their own team, linked to a metric",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def record_note(body: ValueNoteIn, principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> ValueNoteOut:
    note = tools.record_value_note(store, principal, body.team, body.month, body.metric_id, body.value, body.note)
    return ValueNoteOut(**note)


@app.get("/v1/value-notes", response_model=list[ValueNoteOut], tags=["value"],
         summary="Value notes for a month (team leads see their own team only)",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def list_notes(month: str = Query(pattern=MONTH_PATTERN), principal: str = Depends(get_principal),
               store: Store = Depends(get_store)) -> list[ValueNoteOut]:
    return [ValueNoteOut(**n) for n in tools.list_value_notes(store, principal, month)]


@app.post("/v1/follow-ups/low-use", response_model=list[FollowUpOut], tags=["follow-ups"],
          summary="Open follow-ups for teams below the low-use threshold",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def flag(month: str = Query(pattern=MONTH_PATTERN), principal: str = Depends(get_principal),
         store: Store = Depends(get_store)) -> list[FollowUpOut]:
    rows = tools.flag_low_use(store, principal, month, get_settings().low_use_threshold)
    return [FollowUpOut(**r) for r in rows]


@app.get("/v1/follow-ups", response_model=list[FollowUpOut], tags=["follow-ups"],
         summary="Follow-ups for a month", responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def follow_ups(month: str = Query(pattern=MONTH_PATTERN), principal: str = Depends(get_principal),
               store: Store = Depends(get_store)) -> list[FollowUpOut]:
    return [FollowUpOut(**f) for f in tools.list_follow_ups(store, principal, month)]


@app.post("/v1/summaries/{month}", response_model=SummaryOut, tags=["summaries"],
          summary="Build the monthly summary (idempotent; runs the same job as the scheduler)",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def build_summary(month: str, principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> SummaryOut:
    return SummaryOut(**tools.monthly_summary(store, principal, month, get_settings().low_use_threshold))


@app.get("/v1/summaries", response_model=list[SummaryOut], tags=["summaries"], summary="Stored monthly summaries",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def summaries(principal: str = Depends(get_principal), store: Store = Depends(get_store)) -> list[SummaryOut]:
    return [SummaryOut(**s) for s in tools.list_summaries(store, principal)]


@app.post("/v1/assistant/ask", response_model=AskOut, tags=["assistant"],
          summary="Ask the reporting assistant; it answers with team-level tools only",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def ask(body: AskIn, principal: str = Depends(get_principal)) -> AskOut:
    result = get_agent().ask(principal, body.question, body.month)
    return AskOut(answer=result.answer, tools_used=result.tools_used, trace=result.trace)
