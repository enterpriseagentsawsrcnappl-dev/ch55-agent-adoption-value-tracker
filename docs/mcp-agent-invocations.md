# MCP and tool invocations: ch55

This sequence shows how an MCP host calls the tools in `app/mcp_server.py`. Each tool takes `principal_id`, and the role check in `app/tools.py` runs before any data is read. `value.record` checks the team lead's own team and a known metric. `assistant.ask` runs the same bounded loop as the REST route, so its tool calls are also limited to the allow-list.

```mermaid
sequenceDiagram
  participant H as "MCP host"
  participant MS as "app/mcp_server.py"
  participant T as "app/tools.py"
  participant AG as "app/agent.py ReportingAgent"
  H->>MS: adoption.by_team(principal_id, month)
  MS->>T: adoption_by_team (role check)
  MS-->>H: team-level rows, no pseudonyms
  H->>MS: value.record(principal_id, team, month, metric_id, value, note)
  MS->>T: record_value_note (team lead own team, known metric)
  alt team or metric not allowed
    T-->>MS: ToolError
    MS-->>H: refused
  else allowed
    MS-->>H: value note linked to metric
  end
  H->>MS: assistant.ask(principal_id, question, month)
  MS->>AG: ask(principal_id, question, month)
  AG->>T: allow-listed tools only, role check inside each
  MS-->>H: answer and tools_used
```
