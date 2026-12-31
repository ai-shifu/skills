"""The Doubao connector and its host-managed course creator variant."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from ai_shifu_release import config, source
from ai_shifu_release.artifacts import (
    content_hash,
    directory_contents,
    manifest_tree_hash,
)
from ai_shifu_release.channels.workbuddy_mcp import (
    REQUIRED_MCP_FILES,
    selected_skill_contents,
)

FORMAT = "plugin-v4"
FORMATS = ("plugin-v3", FORMAT)
SERVER = "ai-shifu"
ACCESS = "references/platform-access.md"
BROWSER = "references/open-in-app-browser.md"


def validate_server(server: object, *, bilingual: bool) -> None:
    fields = {"url", "display_name", "display_description"}
    if bilingual:
        fields.update({"display_name_en", "display_description_en"})
    if not isinstance(server, dict) or set(server) != fields:
        raise ValueError("Doubao mcp_server requires only the URL and display fields")
    if server["url"] != "https://app.ai-shifu.cn/api/mcp":
        raise ValueError("Doubao MCP must use the production AI-Shifu endpoint")
    if not bilingual:
        for field, limit in (("display_name", 128), ("display_description", 1024)):
            value = server[field]
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"Invalid Doubao MCP {field}")


def connection(server: dict) -> bytes:
    config = {"mcpServers": {SERVER: {"type": "streamable-http", "url": server["url"]}}}
    return (json.dumps(config, indent=2) + "\n").encode()


def validate_connection(root: Path, profile: dict) -> None:
    path = root / "mcp.json"
    if not path.is_file() or path.read_bytes() != connection(profile["mcp_server"]):
        raise ValueError("Doubao mcp.json must declare only the native MCP connection")
    allowed = {"plugin.json", "mcp.json", "com.doubao/assets/plugin-icon.png"}
    skills = {item["name"] for item in profile["skills"]}
    for file in root.rglob("*"):
        relative = file.relative_to(root)
        if not file.is_file() or relative.as_posix() in allowed:
            continue
        parts = relative.parts
        if len(parts) < 3 or parts[0] != "skills" or parts[1] not in skills:
            raise ValueError(f"Unexpected Doubao plugin file: {relative}")
    creator = root / "skills" / profile["primary_skill"]
    files = directory_contents(creator)
    if missing := REQUIRED_MCP_FILES - files.keys():
        raise ValueError(f"Missing Doubao MCP skill files: {sorted(missing)}")
    if extra := files.keys() - selected_skill_contents(files).keys():
        raise ValueError(f"Unexpected standalone files in Doubao: {sorted(extra)}")
    if (
        b"`transport: mcp`" not in files[ACCESS]
        or b"](mcp-reference.md)" not in files[ACCESS]
        or b"authentication.md" in files[ACCESS]
        or b"cli-reference.md" in files[ACCESS]
    ):
        raise ValueError("Doubao platform access must select MCP")


def creator_files(
    files: dict[str, bytes], access: bytes, *, package_format: str
) -> dict[str, bytes]:
    """Share the native hosts' local helpers, with a Doubao-specific access guide."""
    selected = selected_skill_contents(files)
    if ACCESS not in selected:
        raise ValueError("Missing platform access reference in source skill")
    selected[ACCESS] = access
    if package_format == FORMAT and BROWSER in selected:
        # Keep the shared browser workflow and only the applicable host row.
        before, heading, rest = selected[BROWSER].partition(
            b"## Host Browser Guidance\n"
        )
        table, separator, after = rest.partition(b"## Opening Result\n")
        if not heading or not separator or b"Doubao Work" not in table:
            raise ValueError("Missing Doubao browser guidance in the source skill")
        rows = table.splitlines(keepends=True)
        table = b"".join(
            row
            for row in rows
            if not row.startswith(b"| ")
            or row.startswith((b"| Host |", b"| ---", b"| Other hosts |"))
            or b"Doubao Work" in row
        )
        selected[BROWSER] = before + heading + table + separator + after
    return selected


def verify_manual_source(artifact: dict, repository: str, commit: str) -> None:
    """Check the channel-specific instructions independently of the local manifest."""
    with tempfile.TemporaryDirectory(prefix="doubao-source-") as temporary:
        repo = Path(temporary) / "repo"
        channels = Path(temporary) / "channels"
        source.fetch_source(repository, repo, commit)
        settings = config.load_from_source(repo, commit)
        source.export_tree(
            repo, commit, f"{config.SOURCE_TOOL_PATH}/channels", channels
        )
        profile = config.channel_path(channels, settings.doubao.profile)
        if profile.read_bytes() != artifact["source_profile_json"].encode("utf-8"):
            raise ValueError("Doubao MCP profile differs from the source commit")
        creator = json.loads(artifact["source_profile_json"])["primary_skill"]
        record = artifact["embedded_skills"][creator]
        guide = profile.with_name("platform-access.md")
        if (
            not guide.is_file()
            or content_hash(guide.read_bytes()) != record["platform_access_sha256"]
        ):
            raise ValueError("Doubao MCP guide differs from the source commit")


def verified_creator_variant(
    record: dict, canonical: dict[str, bytes], access: bytes, *, package_format: str
) -> tuple[dict, dict[str, bytes]]:
    """Keep the original source proof intact and derive the expected packaged modes and hashes."""
    source = record.get("source_files")
    if (
        not isinstance(source, dict)
        or manifest_tree_hash(source) != record.get("source_tree_sha256")
        or source.keys() != canonical.keys()
        or any(
            source[p]["sha256"] != content_hash(data) for p, data in canonical.items()
        )
    ):
        raise ValueError("Doubao MCP creator source manifest mismatch")
    if content_hash(access) != record.get("platform_access_sha256"):
        raise ValueError("Doubao MCP platform access guide differs from source")
    selected = creator_files(canonical, access, package_format=package_format)
    files = {
        path: {**source[path], "sha256": content_hash(data)}
        for path, data in selected.items()
    }
    return {
        **record,
        "source_files": files,
        "source_tree_sha256": manifest_tree_hash(files),
    }, selected
