"""Select the course creator files shared by native MCP hosts."""

ACCESS = "references/platform-access.md"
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


def selected_skill_contents(
    files: dict[str, bytes], *, access: bytes | None = None
) -> dict[str, bytes]:
    """Keep shared files verbatim. Older WorkBuddy packages used the source guide."""
    selected = {
        path: content
        for path, content in files.items()
        if path not in CLI_ONLY
        and not path.startswith(".env")
        and (not path.startswith("scripts/") or path in LOCAL_SCRIPTS)
    }
    if ACCESS not in selected:
        raise ValueError("Missing platform access reference in source skill")
    if access is not None:
        selected[ACCESS] = access
    return selected


def validate_access(guide: bytes, host: str) -> None:
    if (
        b"`transport: mcp`" not in guide
        or b"](mcp-reference.md)" not in guide
        or b"authentication.md" in guide
        or b"cli-reference.md" in guide
    ):
        raise ValueError(f"{host} platform access must select MCP")
