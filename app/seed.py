"""Demo data: synthetic teams, staff, metrics and platform logs. Logs carry only pseudonyms."""

from __future__ import annotations

import hashlib

from app.store import Store

TEAMS = [
    {"id": "team-finance", "name": "Finance Operations"},
    {"id": "team-care", "name": "Customer Care"},
    {"id": "team-eng", "name": "Engineering"},
    {"id": "team-hr", "name": "HR Services"},
]
STAFF = [
    {"id": "CL-001", "name": "Synthetic Change Lead", "role": "change_lead", "team": None},
    {"id": "TL-CARE", "name": "Synthetic Care Lead", "role": "team_lead", "team": "team-care"},
    {"id": "TL-ENG", "name": "Synthetic Engineering Lead", "role": "team_lead", "team": "team-eng"},
    {"id": "EX-001", "name": "Synthetic Sponsor", "role": "executive_sponsor", "team": None},
]
METRICS = [
    {"id": "M-HOURS", "name": "Hours saved", "unit": "hours"},
    {"id": "M-TICKETS", "name": "Tickets closed", "unit": "tickets"},
    {"id": "M-COST", "name": "Cost avoided", "unit": "USD"},
]
MONTHS = ["2026-01", "2026-02", "2026-03"]
SESSIONS_BASE = {"team-finance": 140, "team-care": 96, "team-eng": 64, "team-hr": 12}
USERS_PER_TEAM = 5


def make_platform_logs() -> list[dict]:
    """Raw log lines: one per team, month and pseudonymous user. The sessions per team sum to the base."""
    logs = []
    for mi, month in enumerate(MONTHS):
        for team, base in SESSIONS_BASE.items():
            total = base + 3 * mi
            for i in range(USERS_PER_TEAM):
                share = total // USERS_PER_TEAM + (1 if i < total % USERS_PER_TEAM else 0)
                pseudonym = hashlib.sha256(f"{team}:{i}".encode()).hexdigest()[:12]
                logs.append({"id": f"{month}:{team}:{i}", "team": team, "month": month,
                             "pseudonym": pseudonym, "sessions": share})
    return logs


def seed(store: Store) -> None:
    if store.list("staff"):
        return
    for team in TEAMS:
        store.put("team", team)
    for person in STAFF:
        store.put("staff", person)
    for metric in METRICS:
        store.put("metric", metric)
    for line in make_platform_logs():
        store.put("platform_log", line)
    store.put("value_note", {"team": "team-care", "month": "2026-02", "metric_id": "M-TICKETS", "value": 340.0,
                             "note": "Macro library cut triage time.", "author": "TL-CARE", "recorded_at": "2026-03-01T09:00:00+00:00"})
