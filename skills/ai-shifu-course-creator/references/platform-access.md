# AI-Shifu Platform Access

Read this reference when an operation needs live AI-Shifu access. Design, local builds, and work from supplied data use local files.

Choose the interface once per task:

- When the host or user explicitly declares `transport: mcp`, use the connected AI-Shifu MCP tools. Follow [MCP tool calls](mcp-reference.md). If the connection is unavailable, report its state and ask the user to connect through the host before proceeding.
- A standalone installation defaults to CLI. Use the CLI command reference at `cli/cli-reference.md` and the device-login reference at `authentication.md`. Resolve the intended named profile and verify its authorization before the first live call.

Keep the same interface, site, and account for the task. Ask for clarification if a requested site or account differs from the active connection. An authorization failure leaves the operation waiting on its selected connection. Local files and offline preparation stay in the host.
