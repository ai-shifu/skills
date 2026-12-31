"""Select and validate the files for WorkBuddy's native MCP package."""

import json
from urllib.parse import urlsplit

CREATOR = "ai-shifu-course-creator"
ACCESS = "references/platform-access.md"
CLI_SECTION = b"\n## Standalone CLI\n"
CLI_ONLY = {
    "AGENTS.md",
    "references/authentication.md",
    "references/cli/cli-reference.md",
}
LOCAL_SCRIPTS = {
    "scripts/course_workspace.py",
    "scripts/image_preparation.py",
    "scripts/requirements.txt",
}
REQUIRED_MCP_FILES = {
    ACCESS,
    "references/mcp-reference.md",
    *LOCAL_SCRIPTS,
}
REJECTED = (
    "must press the approve button there themselves",
    "ask the user to finish approving",
    "terminal users open the printed link manually",
    "shifu-cli.py login",
    "shifu-cli login",
    "paste your access token",
    "手动打开授权链接",
    "请复制令牌",
)


def selected_skill_contents(files: dict[str, bytes]) -> dict[str, bytes]:
    """Select the MCP guide and its dependencies from the pinned source."""
    selected = {
        path: content
        for path, content in files.items()
        if path not in CLI_ONLY
        and not path.startswith(".env")
        and (not path.startswith("scripts/") or path in LOCAL_SCRIPTS)
    }
    # Older releases predate the standalone section and retain their original bytes.
    if ACCESS in selected and CLI_SECTION in selected[ACCESS]:
        selected[ACCESS] = selected[ACCESS].split(CLI_SECTION, 1)[0]
        for path in CLI_ONLY:
            if path.removeprefix("references/").encode() in selected[ACCESS]:
                raise ValueError(
                    f"WorkBuddy access guide references excluded file: {path}"
                )
    return selected


def validate_connection(
    contents: dict[str, bytes], plugin: dict, *, expected_url: str = ""
) -> None:
    """Reject disconnected or credential-bearing WorkBuddy MCP packages."""
    if (
        plugin.get("dependencies", {}).get("mcpServers") != "./.mcp.json"
        or ".mcp.json" not in contents
    ):
        raise ValueError("WorkBuddy MCP dependency must point to ./.mcp.json")
    servers = json.loads(contents[".mcp.json"])["mcpServers"]
    if set(servers) != {"ai-shifu"}:
        raise ValueError("WorkBuddy package must declare exactly the ai-shifu MCP")
    server = servers["ai-shifu"]
    if expected_url and server["url"] != expected_url:
        raise ValueError("WorkBuddy MCP URL differs from the production configuration")
    url = urlsplit(server["url"])
    if (
        server.get("type") != "http"
        or server.get("headers")
        or url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or server.get("x-workbuddy", {}).get("auth") != {"type": "oauth"}
    ):
        raise ValueError("WorkBuddy MCP must use HTTPS and native OAuth")
    agent_path = f"agents/{plugin['agentName']}.md"
    if b"`transport: mcp`" not in contents.get(agent_path, b""):
        raise ValueError("WorkBuddy expert must explicitly select MCP")
    for path in REQUIRED_MCP_FILES:
        if f"skills/{CREATOR}/{path}" not in contents:
            raise ValueError(f"WorkBuddy MCP skill file is missing: {path}")
    banned = (
        "scripts/shifu-cli.py",
        "scripts/profile_store.py",
        "/.env",
        "/.env.example",
    )
    for path, data in contents.items():
        if path.endswith(banned) or (
            path.endswith(".md")
            and any(hint in data.decode().lower() for hint in REJECTED)
        ):
            raise ValueError(
                f"WorkBuddy package contains standalone authentication guidance: {path}"
            )
