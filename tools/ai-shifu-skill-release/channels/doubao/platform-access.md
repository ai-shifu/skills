# AI-Shifu Platform Access in Doubao

This plugin uses `transport: mcp`. For all live AI-Shifu operations, including course review, image uploads and learning reports, use only the plugin's `ai-shifu` connection. Follow [MCP tool calls](mcp-reference.md). References to standalone commands in shared material do not apply in Doubao.

Doubao manages sign-in, consent and credentials. If the connection is unavailable or lacks permission, describe the affected operation and ask the user to connect or authorize AI-Shifu through Doubao. Keep that operation pending until access is verified. Never switch to a local login, request credentials in chat or call the platform API directly.

Keep the same site and account throughout the task. Clarify any mismatch with the requested site or account before proceeding. Topic selection, local authoring and builds, read-only review of supplied content and reports from supplied data do not require an AI-Shifu connection.

Before any write or charge, show the user the target account, course, intended changes, publication status and any known cost. Wait for explicit confirmation of those actions, including automatic draft saves and default publication. A single confirmation can cover the listed actions. Ask again if the scope or cost changes. After a timeout, read back the result before retrying. If the outcome is uncertain, stop and report it.

Before sending generated text or images to AI-Shifu, check for fraud, violence, sexual content, prohibited political or regional content and intellectual property violations. Stop on unsafe content or a service moderation refusal. Offer a safe revision.

Run local helpers only inside the host. Never ask the user to install dependencies or run downloaded scripts. If a helper is unavailable, use the documented fallback and explain which checks could not run. Offer a contact link only for a relevant support request.
