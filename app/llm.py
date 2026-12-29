"""Model adapter for the reporting assistant.

The model chooses the next tool call or writes the final answer. It never sees raw logs, only the
team-level results the tools return. OfflineModel is deterministic and used for tests and the demo.
BedrockModel calls Amazon Bedrock through the Converse API when ADOPTION_MODEL_PROVIDER=bedrock.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from app.config import Settings

TOOL_NAMES = ("adoption_by_team", "value_by_team", "flag_low_use", "monthly_summary")


class ChatModel(Protocol):
    name: str

    def next_action(self, question: str, month: str | None, history: list[dict[str, Any]]) -> dict[str, Any]: ...


class OfflineModel:
    """Keyword routing, then a plain-language answer built from the tool result."""

    name = "offline-rules-v1"

    def next_action(self, question: str, month: str | None, history: list[dict[str, Any]]) -> dict[str, Any]:
        if history:
            last = history[-1]
            if "error" in last:
                return {"final": f"The request was refused: {last['error']}."}
            return {"final": _describe(last["tool"], last["result"])}
        text = question.lower()
        args: dict[str, Any] = {"month": month} if month else {}
        if "low" in text or "follow" in text or "flag" in text:
            return {"tool": "flag_low_use", "args": args}
        if "value" in text or "metric" in text or "saved" in text:
            return {"tool": "value_by_team", "args": args}
        if "summary" in text or "report" in text:
            return {"tool": "monthly_summary", "args": args}
        return {"tool": "adoption_by_team", "args": args}


def _describe(tool: str, result: Any) -> str:
    if isinstance(result, dict) and "teams" in result:
        return f"{result['month']}: {len(result['teams'])} teams, {result['total_sessions']} sessions in total."
    if not result:
        return "No rows for that month."
    if tool == "flag_low_use":
        names = ", ".join(row["team"] for row in result)
        return f"Teams below the use threshold for follow-up: {names}."
    if tool == "value_by_team":
        return "Value by team: " + "; ".join(f"{r['team']} {r['metric_id']}={r['total']}" for r in result) + "."
    return "Adoption by team: " + "; ".join(f"{r['team']} {r['sessions']} sessions" for r in result) + "."


class BedrockModel:  # pragma: no cover (needs AWS credentials; not used in tests)
    """Uses Bedrock Converse to pick a tool, as JSON. Results are still checked by the agent."""

    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def next_action(self, question: str, month: str | None, history: list[dict[str, Any]]) -> dict[str, Any]:
        prompt = (
            "You report on agent adoption by team. Tools: " + ", ".join(TOOL_NAMES) + ". "
            "Reply with JSON only: {\"tool\": name, \"args\": {\"month\": \"YYYY-MM\"}} or {\"final\": text}. "
            "Never ask for individual user identities.\n"
            f"Question: {question}\nMonth: {month}\nHistory: {json.dumps(history, default=str)}"
        )
        resp = self._client.converse(
            modelId=self._model_id,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
            inferenceConfig={"maxTokens": 200, "temperature": 0},
        )
        return json.loads(resp["output"]["message"]["content"][0]["text"])


def build_model(settings: Settings) -> ChatModel:
    if settings.model_provider == "bedrock":
        return BedrockModel(settings)
    return OfflineModel()
