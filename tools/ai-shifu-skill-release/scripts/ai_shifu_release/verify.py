"""Verify the release manifest and every recorded channel artifact."""

from __future__ import annotations

import json
from pathlib import Path

from ai_shifu_release.artifacts import (
    CHANNEL_ORDER,
    RELEASE_SCHEMA_VERSION,
    artifact_path,
    assert_contents_equal,
    content_hash,
    directory_contents,
    expected_variant_contents,
    file_hash,
    release_hash,
    scan_tree,
    tree_hash,
    verify_zip,
    zip_subtree_contents,
)
from ai_shifu_release.channels.doubao import verify_doubao_artifact
from ai_shifu_release.channels.mcp_skill import (
    ACCESS,
    selected_skill_contents,
    validate_access,
)
from ai_shifu_release.channels.workbuddy import (
    skill_names,
    validate_workbuddy_package_contents,
)
from ai_shifu_release.channels.workbuddy_mcp import validate_connection
from ai_shifu_release.references import validate_references
from ai_shifu_release.skill_metadata import (
    channel_frontmatter_overrides,
    parse_frontmatter,
    split_skill_document,
)


def verify_canonical_skill(
    release_dir: Path, artifact: dict, skill: dict
) -> dict[str, bytes]:
    directory = artifact_path(release_dir, artifact["directory"])
    if tree_hash(directory) != artifact["tree_sha256"]:
        raise ValueError("clawhub directory hash mismatch")
    canonical = directory_contents(directory)
    canonical_skill = canonical["SKILL.md"]
    if content_hash(canonical_skill) != skill["source_skill_sha256"]:
        raise ValueError("clawhub SKILL.md differs from GitHub source")
    frontmatter, body = split_skill_document(
        canonical_skill.decode("utf-8"), "clawhub SKILL.md"
    )
    fields = parse_frontmatter(frontmatter)
    if (
        fields.get("version") != skill["version"]
        or fields.get("version_management") != "standalone"
    ):
        raise ValueError("clawhub metadata does not match release.json")
    if content_hash(body.encode("utf-8")) != skill["body_sha256"]:
        raise ValueError("clawhub SKILL.md body differs from GitHub source")
    return canonical


def verify_channel_artifact(
    channel: str,
    artifact: dict,
    release_dir: Path,
    skill: dict,
    canonical: dict[str, bytes],
    source_commit: str,
    *,
    expert_version: str | None = None,
) -> list[str]:
    expected_overrides = channel_frontmatter_overrides(
        channel, skill["name"], skill["display_name"]
    )
    if (artifact.get("frontmatter_overrides") or {}) != expected_overrides:
        raise ValueError(f"{channel} frontmatter override policy mismatch")
    expected = expected_variant_contents(
        canonical,
        expected_overrides,
        f"{channel} SKILL.md",
        top_level_version=skill["version"] if channel == "skillhub" else "",
    )
    hashes: list[str] = []
    if "directory" in artifact:
        directory = artifact_path(release_dir, artifact["directory"])
        if tree_hash(directory) != artifact["tree_sha256"]:
            raise ValueError(f"{channel} directory hash mismatch")
        scan_tree(directory)
        assert_contents_equal(
            directory_contents(directory), expected, f"{channel} directory"
        )
        hashes.append(artifact["tree_sha256"])
        archive_sha = artifact["archive_sha256"]
        archive_root = artifact["archive_root"]
    else:
        archive_sha = artifact["sha256"]
        archive_root = artifact["embedded_skill_root"]
    archive = artifact_path(release_dir, artifact["archive"])
    if file_hash(archive) != archive_sha:
        raise ValueError(f"{channel} archive hash mismatch")
    verify_zip(archive)
    if channel == "workbuddy":
        marker = "/skills/"
        embedded_root = artifact["embedded_skill_root"]
        if marker not in embedded_root:
            raise ValueError("workbuddy embedded skill root is invalid")
        package_root = embedded_root.split(marker, 1)[0]
        version = expert_version or skill["version"]
        expected_root = f"workbuddy-ai-shifu-{version}"
        if package_root != expected_root:
            raise ValueError("workbuddy archive root mismatch")
        package_contents = zip_subtree_contents(archive, package_root)
        validate_workbuddy_package_contents(package_contents, version)
        plugin = json.loads(package_contents[".codebuddy-plugin/plugin.json"])
        uses_mcp = (
            artifact.get("transport") == "mcp-oauth"
            or "mcpServers" in plugin.get("dependencies", {})
            or ".mcp.json" in package_contents
        )
        if uses_mcp:
            validate_connection(
                package_contents, plugin, expected_url=artifact.get("mcp_url", "")
            )
            access = None
            if "platform_access_sha256" in artifact:
                if artifact.get("transport") != "mcp-oauth":
                    raise ValueError(
                        "WorkBuddy MCP connection differs from the release record"
                    )
                access = package_contents[f"skills/{skill['name']}/{ACCESS}"]
                if content_hash(access) != artifact["platform_access_sha256"]:
                    raise ValueError(
                        "WorkBuddy MCP platform access guide differs from source"
                    )
                validate_access(access, "WorkBuddy")
            expected = selected_skill_contents(expected, access=access)
        names = skill_names(plugin)
        companions = artifact.get("companion_skills", {})
        if skill["name"] not in names or set(companions) != set(names) - {
            skill["name"]
        }:
            raise ValueError("workbuddy companion skill records mismatch")
        for name, record in companions.items():
            root = f"{package_root}/skills/{name}"
            if record.get("root") != root:
                raise ValueError(f"workbuddy {name} root mismatch")
            if record.get("source_commit") != source_commit:
                raise ValueError(f"workbuddy {name} source commit mismatch")
            prefix = f"skills/{name}/"
            actual_files = {
                path[len(prefix) :]: content_hash(content)
                for path, content in package_contents.items()
                if path.startswith(prefix)
            }
            source_files = record.get("source_files")
            if not isinstance(source_files, dict) or "SKILL.md" not in source_files:
                raise ValueError(f"workbuddy {name} source file manifest is missing")
            if actual_files != source_files:
                raise ValueError(
                    f"workbuddy {name} source file differs from GitHub source"
                )
        skill_prefix = embedded_root[len(package_root) + 1 :] + "/"
        archive_contents = {
            name[len(skill_prefix) :]: content
            for name, content in package_contents.items()
            if name.startswith(skill_prefix)
        }
    else:
        if archive_root != skill["name"]:
            raise ValueError(f"{channel} archive root mismatch")
        archive_contents = zip_subtree_contents(archive, archive_root)
    assert_contents_equal(archive_contents, expected, f"{channel} archive")
    if channel == "workbuddy":
        # Earlier native releases shipped the full, byte-verified standalone guide.
        # Only those two historical missing links are exempt from offline replay.
        legacy = uses_mcp and "platform_access_sha256" not in artifact
        validate_references(channel, package_contents, legacy_workbuddy=legacy)
    else:
        validate_references(channel, archive_contents, standalone=skill["name"])
    hashes.append(archive_sha)
    return hashes


def verify(release_dir: Path) -> None:
    report = json.loads((release_dir / "release.json").read_text())
    schema_version = report.get("schema_version")
    if schema_version != RELEASE_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported release schema {schema_version!r}; rebuild with schema {RELEASE_SCHEMA_VERSION}"
        )

    skill = report["skill"]
    artifacts = report["artifacts"]
    canonical = verify_canonical_skill(release_dir, artifacts["clawhub"], skill)
    hashes: list[str] = []
    for channel in CHANNEL_ORDER:
        if channel == "doubao":
            hashes.extend(
                verify_doubao_artifact(
                    artifacts[channel],
                    release_dir,
                    skill,
                    report["source"]["commit"],
                    canonical,
                )
            )
        else:
            hashes.extend(
                verify_channel_artifact(
                    channel,
                    artifacts[channel],
                    release_dir,
                    skill,
                    canonical,
                    report["source"]["commit"],
                )
            )
    expected_release_sha = release_hash(hashes)
    if report.get("release_sha256") != expected_release_sha:
        raise ValueError("Release hash mismatch")
