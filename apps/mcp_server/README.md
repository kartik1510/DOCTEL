# DocIntel MCP Server

Inbound MCP server per MTS §2.5 and Phase 7 §2.8. Exposes EKOS capabilities as MCP-compatible tools, resources, and prompts that external agents can call.

## Why this exists

External agents (Claude, Cursor, custom internal tools) discover and invoke EKOS via the Model Context Protocol. This app implements the MCP spec surface — `tools/list`, `tools/call`, `resources/list`, `resources/read`, `prompts/list`, `prompts/get`.

## Sprint 0 status

- FastAPI bootstrap with health endpoints.
- JWT verification (Bearer, audience `ekos-mcp`).
- Tool registry stub (advertises `ekos.search`, `ekos.ask`).
- Forwards `tools/call` requests to the API monolith over authenticated HTTP.
- Per-token rate limit (Sprint 0 stub).

## Sprint 1+

- Tool allowlist per tenant (`tenant_settings.mcp_tools_allowed`).
- Full `prompts/get` support (per Phase 7 §2.8).
- Audit every tool call (actor, tool, args, result snippet).

## Which MTS section this implements

- **MTS §2.5** — MCP summary.
- **MTS §3.11b** — MCP server module contract.
- **MTS §6** — engineering rules.
- **Phase 7 §2.8** — public MCP API.

## Running locally

```bash
cd apps/mcp_server
poetry install
poetry run uvicorn docintel_mcp.main:app --reload --port 8001
```

Then:

```bash
curl -X POST http://localhost:8001/mcp/tools/list \
  -H "Authorization: Bearer <jwt>"
```