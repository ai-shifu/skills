"""Build a local WorkBuddy test ZIP from an existing release."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from ai_shifu_release.artifacts import (
    artifact_path,
    file_hash,
    scan_tree,
    verify_zip,
    write_zip,
    zip_subtree_contents,
)
from ai_shifu_release.channels.workbuddy import validate_workbuddy_package
from ai_shifu_release.verify import verify


def build_preview(release: Path, endpoint: str, output: Path) -> None:
    uri = urlsplit(endpoint)
    if (
        uri.scheme != "https"
        or not uri.hostname
        or uri.username is not None
        or uri.password is not None
        or uri.query
        or uri.fragment
    ):
        raise ValueError("A public HTTPS MCP endpoint is required")
    if release.resolve() in output.resolve().parents or output.exists():
        raise ValueError("Choose a new output ZIP outside the verified release")

    standalone = release / "workbuddy-release.json"
    if standalone.is_file():
        report = json.loads(standalone.read_text(encoding="utf-8"))
        artifact = report["artifact"]
    else:
        verify(release)
        report = json.loads((release / "release.json").read_text(encoding="utf-8"))
        artifact = report["artifacts"]["workbuddy"]
    if artifact.get("transport") != "mcp-oauth":
        raise ValueError("This release predates the remote course service")
    original = artifact_path(release, artifact["archive"])
    if file_hash(original) != artifact["sha256"]:
        raise ValueError("WorkBuddy archive hash mismatch")
    verify_zip(original)
    root = artifact["embedded_skill_root"].split("/skills/")[0]
    expert = zip_subtree_contents(original, root)

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as workspace:
        stage = (Path(workspace) / "plugin").resolve()
        stage.mkdir()
        for name, data in expert.items():
            destination = (stage / name).resolve()
            if stage not in destination.parents:
                raise ValueError("WorkBuddy preview file escapes the staging directory")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
        config = json.loads(expert[".mcp.json"])
        config["mcpServers"]["ai-shifu"]["url"] = endpoint
        (stage / ".mcp.json").write_text(
            json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        validate_workbuddy_package(stage, artifact["version"])
        scan_tree(stage)
        archive = Path(workspace) / "preview.zip"
        write_zip(stage, archive, root)
        verify_zip(archive)
        os.link(archive, output)
