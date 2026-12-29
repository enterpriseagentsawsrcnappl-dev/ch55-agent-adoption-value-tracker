# Architecture: ch55 Agent Adoption and Value Tracker

This diagram shows the reporting service's components. Raw platform logs are aggregated into team-level usage by `app/tools.py`, and the same tool functions serve the REST routes, the MCP server and the reporting agent. The agent's model defaults to a keyword-routing offline stand-in and calls Amazon Bedrock only when configured. Every record is kept in the local store, which stands in for the QuickSight, Glue and Athena data path named in the README.

```mermaid
flowchart LR
  GW["Gateway (X-Principal-Id header)"] --> API["app/main.py FastAPI routes"]
  MCPH["MCP host"] --> MCP["app/mcp_server.py FastMCP tools"]
  API --> TOOLS["app/tools.py aggregation, value, follow-ups, summary"]
  MCP --> TOOLS
  API --> AGENT["app/agent.py ReportingAgent"]
  MCP --> AGENT
  AGENT --> TOOLS
  AGENT --> LLM["app/llm.py ChatModel"]
  LLM --> OFF["OfflineModel (keyword routing, default)"]
  LLM --> BED["BedrockModel (Amazon Bedrock, optional)"]
  TOOLS --> STORE["app/store.py Store"]
  AGENT --> STORE
  STORE --> MEM["MemoryStore (tests)"]
  STORE --> PG["PostgresStore (compose)"]
  SEED["app/seed.py synthetic logs and staff"] --> STORE
```
