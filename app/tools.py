"""Tools for the adoption tracker. Plain Python; the agent, the REST API and the MCP server all call these.

Reports are team-level aggregates. No tool returns or accepts an individual user identity: platform
logs carry only a pseudonym, and the collector drops it when it aggregates.
Roles come from the verified principal (X-Principal-Id), never from the model or the request body.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from app.store import Store

ROLE_CHANGE_LEAD = "change_lead"
ROLE_TEAM_LEAD = "team_lead"
ROLE_EXEC = "executive_sponsor"
ALL_ROLES = {ROLE_CHANGE_LEAD, ROLE_TEAM_LEAD, ROLE_EXEC}
MONTH_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


class ToolError(Exception):
    """A refused or failed action. `code` maps to an HTTP status in the API."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


def mask_pii(text: str) -> str:
    return EMAIL_RE.sub("[email masked]", text)


def require_role(store: Store, principal_id: str | None, roles: set[str]) -> dict[str, Any]:
    """Deny by default: unknown principals and principals without one of `roles` are refused."""
    if not principal_id:
        raise ToolError("unauthenticated", "principal header is required")
    staff = store.get("staff", principal_id)
    if staff is None or staff["role"] not in roles:
        raise ToolError("forbidden", "principal is not allowed to perform this action")
    return staff


def validate_month(month: str) -> str:
    if not MONTH_RE.fullmatch(month or ""):
        raise ToolError("invalid", "month must look like 2026-02")
    return month


def _aggregate(store: Store, month: str) -> list[dict[str, Any]]:
    """Team-level usage for one month, computed from raw platform log lines. Pseudonyms are only counted."""
    per_team: dict[str, dict[str, Any]] = {}
    for line in store.list("platform_log"):
        if line["month"] != month:
            continue
        row = per_team.setdefault(line["team"], {"sessions": 0, "users": set()})
        row["sessions"] += line["sessions"]
        row["users"].add(line["pseudonym"])
    return [{"team": team, "month": month, "sessions": agg["sessions"], "active_users": len(agg["users"])}
            for team, agg in sorted(per_team.items())]


def collect_usage(store: Store, principal_id: str | None, month: str) -> list[dict[str, Any]]:
    """Change lead: store the month's team-level usage rows (idempotent upsert)."""
    require_role(store, principal_id, {ROLE_CHANGE_LEAD})
    validate_month(month)
    return [store.put("usage", {**row, "id": f"{row['team']}:{month}"}) for row in _aggregate(store, month)]


def adoption_by_team(store: Store, principal_id: str | None, month: str) -> list[dict[str, Any]]:
    require_role(store, principal_id, ALL_ROLES)
    validate_month(month)
    return _aggregate(store, month)


def metric_ids(store: Store) -> set[str]:
    return {m["id"] for m in store.list("metric")}


def record_value_note(store: Store, principal_id: str | None, team: str, month: str, metric_id: str,
                      value: float, note: str, now: datetime | None = None) -> dict[str, Any]:
    """A team lead records a value for their own team. Every note must link to a known metric."""
    staff = require_role(store, principal_id, {ROLE_TEAM_LEAD})
    if staff.get("team") != team:
        raise ToolError("forbidden", "team leads can only record value for their own team")
    validate_month(month)
    if metric_id not in metric_ids(store):
        raise ToolError("invalid", "metric_id must refer to a known metric")
    if value < 0:
        raise ToolError("invalid", "value cannot be negative")
    return store.put("value_note", {
        "team": team, "month": month, "metric_id": metric_id, "value": value,
        "note": mask_pii(note.strip()), "author": principal_id, "recorded_at": _now(now).isoformat(),
    })


def value_by_team(store: Store, principal_id: str | None, month: str) -> list[dict[str, Any]]:
    require_role(store, principal_id, {ROLE_CHANGE_LEAD, ROLE_EXEC})
    validate_month(month)
    return _value_totals(store, month)


def flag_low_use(store: Store, principal_id: str | None, month: str, threshold: int) -> list[dict[str, Any]]:
    """Open one follow-up per team whose sessions are below the threshold. Re-running adds nothing new."""
    require_role(store, principal_id, {ROLE_CHANGE_LEAD})
    validate_month(month)
    return _open_follow_ups(store, month, threshold)


def _open_follow_ups(store: Store, month: str, threshold: int) -> list[dict[str, Any]]:
    flags = []
    for row in _aggregate(store, month):
        if row["sessions"] >= threshold:
            continue
        flag_id = f"{row['team']}:{month}"
        existing = store.get("follow_up", flag_id)
        flags.append(existing or store.put("follow_up", {
            "id": flag_id, "team": row["team"], "month": month, "sessions": row["sessions"],
            "threshold": threshold, "status": "open",
        }))
    return sorted(flags, key=lambda f: f["team"])


def list_value_notes(store: Store, principal_id: str | None, month: str) -> list[dict[str, Any]]:
    """Team leads see only their own team's notes; change leads and sponsors see all teams."""
    staff = require_role(store, principal_id, ALL_ROLES)
    validate_month(month)
    notes = [n for n in store.list("value_note") if n["month"] == month]
    if staff["role"] == ROLE_TEAM_LEAD:
        notes = [n for n in notes if n["team"] == staff.get("team")]
    return notes


def list_follow_ups(store: Store, principal_id: str | None, month: str) -> list[dict[str, Any]]:
    require_role(store, principal_id, {ROLE_CHANGE_LEAD})
    validate_month(month)
    return sorted((f for f in store.list("follow_up") if f["month"] == month), key=lambda f: f["team"])


def build_summary(store: Store, month: str, threshold: int, now: datetime | None = None) -> dict[str, Any]:
    """Team-level monthly summary: adoption, value and follow-ups together. No individual identities."""
    validate_month(month)
    adoption = _aggregate(store, month)
    values = [{"team": v["team"], "metric_id": v["metric_id"], "total": v["total"], "notes": v["notes"]}
              for v in _value_totals(store, month)]
    flags = [f["team"] for f in store.list("follow_up") if f["month"] == month]
    adoption.sort(key=lambda r: r["team"])
    return {
        "id": month, "month": month, "threshold": threshold, "teams": adoption, "values": values,
        "follow_up_teams": sorted(flags), "total_sessions": sum(r["sessions"] for r in adoption),
        "generated_at": _now(now).isoformat(),
    }


def _value_totals(store: Store, month: str) -> list[dict[str, Any]]:
    totals: dict[tuple[str, str], dict[str, Any]] = {}
    for note in store.list("value_note"):
        if note["month"] != month:
            continue
        entry = totals.setdefault((note["team"], note["metric_id"]),
                                  {"team": note["team"], "metric_id": note["metric_id"], "total": 0.0, "notes": 0})
        entry["total"] = round(entry["total"] + note["value"], 2)
        entry["notes"] += 1
    return sorted(totals.values(), key=lambda r: (r["team"], r["metric_id"]))


def monthly_summary(store: Store, principal_id: str | None, month: str, threshold: int,
                    now: datetime | None = None) -> dict[str, Any]:
    """Build and store the summary for a month. Returns the stored one if it already exists."""
    require_role(store, principal_id, {ROLE_CHANGE_LEAD})
    return run_monthly_job(store, month, threshold, now)


def run_monthly_job(store: Store, month: str, threshold: int, now: datetime | None = None) -> dict[str, Any]:
    """Unattended job: collect usage, flag low use, build and store the summary. Safe to re-run."""
    validate_month(month)
    existing = store.get("summary", month)
    if existing is not None:
        return existing
    for row in _aggregate(store, month):
        store.put("usage", {**row, "id": f"{row['team']}:{month}"})
    _open_follow_ups(store, month, threshold)
    return store.put("summary", build_summary(store, month, threshold, now))


def list_summaries(store: Store, principal_id: str | None) -> list[dict[str, Any]]:
    require_role(store, principal_id, {ROLE_CHANGE_LEAD, ROLE_EXEC})
    return sorted(store.list("summary"), key=lambda s: s["month"])
