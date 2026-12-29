# Agentic flow: ch55 ReportingAgent loop

This state diagram shows the bounded reporting loop in `app/agent.py`. The model either writes a final answer or proposes one tool call. Calls outside the allow-list are refused, extra arguments are dropped, and a tool error returns to the loop as history. The loop stops at `max_agent_steps`. Every tool result is team-level, so the answer cannot name an individual.

```mermaid
stateDiagram-v2
  [*] --> Propose
  Propose: model.next_action(question, month, history)
  Propose --> Final: final answer
  Propose --> Check: tool proposed
  Check: allow-list and argument filter
  Check --> Refused: tool not on allow-list
  Check --> RunTool: allowed
  Refused --> Propose
  RunTool: tool(principal_id, args) with role check
  RunTool --> Propose: result or ToolError added to history
  Final: answer masked with mask_pii
  Final --> [*]
  Propose --> StepLimit: max_agent_steps reached
  StepLimit --> [*]
```
