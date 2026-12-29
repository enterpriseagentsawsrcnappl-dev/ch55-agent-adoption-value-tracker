# Request flow: ch55 assistant question

This sequence follows one call to `POST /v1/assistant/ask` through the role check, the bounded reporting loop, the team-level tools and the masked answer. The model proposes one tool call per step. The loop keeps only allow-listed tools and their declared arguments, and the principal from the verified session still applies inside each tool.

```mermaid
sequenceDiagram
  participant C as "Client"
  participant API as "app/main.py"
  participant AG as "app/agent.py ReportingAgent"
  participant M as "app/llm.py ChatModel"
  participant T as "app/tools.py"
  participant S as "app/store.py Store"
  C->>API: POST /v1/assistant/ask (X-Principal-Id, question)
  API->>AG: ask(principal_id, question, month)
  AG->>T: require_role(ALL_ROLES)
  alt unknown principal
    API-->>C: 401 {code, message}
  else known role
    loop up to max_agent_steps
      AG->>M: next_action(question, month, history)
      alt final answer
        AG-->>API: Answer (masked)
      else tool on allow-list
        AG->>T: tool(principal_id, filtered args)
        T->>S: read team-level records
        T-->>AG: team-level result
      end
    end
    API-->>C: 200 AskOut (answer, tools_used)
  end
```
