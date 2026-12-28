# AI-Shifu Platform Access in Doubao

This plugin uses `transport: mcp`. For all live AI-Shifu operations, including course review, image uploads and learning reports, use only the plugin's `ai-shifu` connection. Follow [MCP tool calls](mcp-reference.md). References to standalone commands in shared material do not apply in Doubao.

Doubao manages sign-in, consent and credentials. If the connection is unavailable or lacks permission, describe the affected operation and ask the user to connect or authorize AI-Shifu through Doubao. Keep that operation pending until access is verified. Never switch to a local login, request credentials in chat or call the platform API directly.

Keep the same site and account throughout the task. Clarify any mismatch with the requested site or account before proceeding. Topic selection, local authoring and builds, read-only review of supplied content and reports from supplied data do not require an AI-Shifu connection.
