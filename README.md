# ch55 Agent Adoption and Value Tracker

A small reporting service for an enterprise agent rollout. It turns raw platform logs into
team-level adoption figures, takes value notes from team leads (each linked to a metric), flags
low-use teams for follow-up, builds a monthly summary, and offers a reporting assistant that
answers questions by calling those same team-level tools.

All data is synthetic. Platform log lines carry only a pseudonym. Reports never include it.

## Architecture and flow diagrams

Full versions with notes are in [`docs/`](docs/): [architecture](docs/architecture.md), [request flow](docs/request-flow.md), [agentic flow](docs/agentic-flow.md), and [MCP and tool invocations](docs/mcp-agent-invocations.md).

```mermaid
flowchart LR
  GW["Gateway"] --> API["FastAPI routes"]
  API --> AGENT["ReportingAgent"]
  API --> TOOLS["Aggregation, value, follow-ups"]
  AGENT --> TOOLS
  AGENT --> LLM["ChatModel (offline or Bedrock)"]
  TOOLS --> STORE["Store (memory or PostgreSQL)"]
```

```mermaid
sequenceDiagram
  participant C as "Client"
  participant API as "FastAPI"
  participant AG as "ReportingAgent"
  C->>API: POST /v1/assistant/ask
  API->>AG: ask(principal_id, question, month)
  AG-->>API: answer, tools_used
  API-->>C: 200 AskOut
```

```mermaid
stateDiagram-v2
  [*] --> Propose
  Propose --> Check: tool proposed
  Check --> Refused: not on allow-list
  Check --> RunTool: allowed
  Refused --> Propose
  RunTool --> Propose
  Propose --> Final: final answer
  Propose --> StepLimit: step limit
```

```mermaid
sequenceDiagram
  participant H as "MCP host"
  participant MS as "MCP server"
  H->>MS: value.record(principal_id, team, month, metric_id, value, note)
  MS-->>H: recorded, or refused (team lead own team only)
```

## Architecture

```
platform_log (raw, pseudonymous)  --aggregate-->  team-level usage (sessions, active_users count)
value_note (team lead, linked metric_id)          --> value totals by team and metric
usage + value + follow-ups                        --> monthly summary (idempotent job)

ReportingAgent (app/agent.py): a plain function-calling loop, no approval gate, so no LangGraph
  model proposes one tool call per step -> allow-list check -> argument filter -> role check
  -> tool result -> next step, up to ADOPTION_MAX_AGENT_STEPS, then final answer (masked)
```

| File | Role |
|---|---|
| `app/tools.py` | Aggregation, value notes, low-use follow-ups, summary job, role checks, masking |
| `app/agent.py` | `ReportingAgent`: bounded loop with an allow-list and argument filter |
| `app/llm.py` | `OfflineModel` (keyword routing, default) and `BedrockModel` (tool choice as JSON) |
| `app/store.py` | `MemoryStore` (tests) and `PostgresStore` (compose), JSONB records |
| `app/seed.py` | Synthetic teams, staff, three metrics, three months of platform logs |
| `app/main.py` | FastAPI routes, error envelope `{code, message}`, Swagger at `/docs` |
| `app/mcp_server.py` | FastMCP server with the same tool functions and the assistant |

Roles (from the store, from the `X-Principal-Id` header set by the gateway):
`change_lead` (adoption, follow-ups, summaries), `team_lead` (records value for own team only,
sees own team's notes), `executive_sponsor` (reads value and summaries). Unknown principals are
refused.

Team-level only: no tool or response contains a pseudonym. Each team report row has `team`,
`month`, `sessions` and `active_users` (a count of distinct pseudonyms). Follow-ups are per team,
not per person, and nothing in the project scores individuals.

Low use: a team with fewer sessions than `ADOPTION_LOW_USE_THRESHOLD` (default 20) gets one open
follow-up for that month. Re-running adds nothing.

## Endpoints

Swagger UI: `http://localhost:19055/docs`. OpenAPI: `/openapi.json` (13 paths).

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/health/live` | none | Liveness |
| GET | `/health/ready` | none | Readiness |
| GET | `/v1/me` | any | Caller and role |
| GET | `/v1/metrics` | any | Known metrics |
| GET | `/v1/adoption?month=YYYY-MM` | any | Team usage for a month |
| POST | `/v1/usage/collect?month=` | change lead | Store the month's team usage rows |
| GET | `/v1/value?month=` | change lead, sponsor | Value totals by team and metric |
| POST | `/v1/value-notes` | team lead | Record value for own team, linked to `metric_id` (201) |
| GET | `/v1/value-notes?month=` | any | Notes (team leads see own team only) |
| POST | `/v1/follow-ups/low-use?month=` | change lead | Open follow-ups for low-use teams |
| GET | `/v1/follow-ups?month=` | change lead | Follow-ups for a month |
| POST | `/v1/summaries/{month}` | change lead | Build the monthly summary (idempotent) |
| GET | `/v1/summaries` | change lead, sponsor | Stored summaries |
| POST | `/v1/assistant/ask` | any | Ask the reporting assistant |

Error codes: 401 `unauthenticated`, 403 `forbidden`, 404 `not_found`, 409 `conflict`, 422 `invalid`.

## MCP tools

| Tool | Arguments | Role |
|---|---|---|
| `adoption.by_team` | `principal_id`, `month` | any |
| `value.by_team` | `principal_id`, `month` | change lead, sponsor |
| `value.record` | `principal_id`, `team`, `month`, `metric_id`, `value`, `note` | team lead (own team) |
| `followup.low_use` | `principal_id`, `month` | change lead |
| `summary.monthly` | `principal_id`, `month` | change lead |
| `assistant.ask` | `principal_id`, `question`, `month?` | any |

Run over stdio with `python -m app.mcp_server`.

## Run with Docker Compose

```
docker compose up --build
curl http://localhost:19055/health/live
curl -H "X-Principal-Id: CL-001" "http://localhost:19055/v1/adoption?month=2026-02"
curl -H "X-Principal-Id: CL-001" -H "Content-Type: application/json" \
     -d '{"question":"which teams need a follow-up","month":"2026-02"}' http://localhost:19055/v1/assistant/ask
```

Ports: API `19055`, Postgres `25055` (pgvector image, local demo password only).

## Tests

```
pytest -q tests/unit --cov=app --cov-report=term
```

Measured: **44 tests passed**, total line coverage **93%** of `app/`. The PostgresStore class and the
Bedrock adapter are excluded with `# pragma: no cover`; PostgresStore is exercised by the compose check.

Acceptance criteria as tests: `test_reports_contain_no_individual_identity`,
`test_usage_counts_match_platform_logs_within_one_percent`, `test_value_note_with_unknown_metric_is_refused`
(each value note links to a metric), `test_monthly_summary_generates_unattended_and_is_idempotent`.
Safety rules have tests: team leads cannot write for another team, change leads only for follow-ups,
the model cannot call a tool outside the allow-list, cannot add `user_id` or `team` arguments, the
role check still applies inside the loop, the step limit holds, and answers are masked.

Verified in Docker Compose (this project): `GET /health/live` returned `{"status":"ok"}` (200);
`GET /v1/me` as `CL-001` returned the change lead (200); `GET /v1/adoption?month=2026-02` returned four
team rows with no pseudonyms (200); `POST /v1/follow-ups/low-use?month=2026-02` opened `team-hr`
(15 sessions, threshold 20) (200); `POST /v1/assistant/ask` returned the follow-up answer with
`tools_used: ["flag_low_use"]` (200); `GET /v1/value` as the sponsor returned the care-team value
row (200); `/openapi.json` listed 13 paths.

## Not exercised

- AWS services named for this project are not called by any test or by the default configuration:
  Amazon QuickSight, AWS Glue, Amazon Athena, Amazon S3 and Amazon DynamoDB. Usage is read from the
  local record store (Postgres or memory), not from a Glue or Athena data lake.
- Amazon Bedrock (`BedrockModel`) is implemented for tool choice but needs AWS credentials; tests
  use `OfflineModel`.
- "Monthly summary generates unattended": the job itself is tested as a function that needs no
  principal and is idempotent. No EventBridge or cron schedule is wired.
- "Usage counts match platform logs within 1%": tested on synthetic logs that the collector sums
  exactly. Not tested against real platform logs.
- No dashboards (QuickSight), no load test, no infrastructure as code, and no production readiness
  claimed from these tests.
