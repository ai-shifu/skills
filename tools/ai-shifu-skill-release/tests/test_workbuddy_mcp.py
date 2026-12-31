"""Check that the WorkBuddy expert selects the shared MCP guidance."""

import json
import unittest
from pathlib import Path

from ai_shifu_release.artifacts import directory_contents
from ai_shifu_release.channels.mcp_skill import (
    REQUIRED_MCP_FILES,
    selected_skill_contents,
)
from ai_shifu_release.channels.workbuddy_mcp import CREATOR, validate_connection
from ai_shifu_release.config import load

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "tools/ai-shifu-skill-release"
CHANNEL = TOOL / "channels/workbuddy"


class NativeConnectionTests(unittest.TestCase):
    def test_source_and_host_auth_guidance_are_independent(self):
        source = directory_contents(ROOT / "skills" / CREATOR)
        guide = (CHANNEL / "platform-access.md").read_bytes()
        output = selected_skill_contents(source, access=guide)
        self.assertEqual(guide, output["references/platform-access.md"])
        self.assertIn("scripts/shifu-cli.py", source)
        self.assertNotIn("scripts/shifu-cli.py", output)
        self.assertIn("references/authentication.md", source)
        self.assertNotIn("references/authentication.md", output)
        self.assertTrue(REQUIRED_MCP_FILES <= output.keys())
        for path in output.keys() - {"references/platform-access.md"}:
            self.assertEqual(output[path], source[path], path)
        access = output["references/platform-access.md"].decode()
        self.assertNotIn("defaults to CLI", access)
        for reference in ("authentication.md", "cli/cli-reference.md"):
            self.assertIn(reference, source["references/platform-access.md"].decode())
            self.assertNotIn(reference, access)
            self.assertNotIn("references/" + reference, output)
        self.assertIn("transport: mcp", access)
        for path, data in output.items():
            if path.endswith(".md"):
                self.assertNotIn(b"authentication.md", data, path)
                self.assertNotIn(b"cli-reference.md", data, path)
        self.assertIn(
            "](references/image-authoring.md#asset-intake)",
            output["SKILL.md"].decode(),
        )
        self.assertIn(
            "## Asset Intake", output["references/image-authoring.md"].decode()
        )
        requirements = "scripts/requirements.txt"
        self.assertEqual(output[requirements], source[requirements])

        config = load(TOOL / "release.toml").workbuddy
        mcp = json.loads((CHANNEL / ".mcp.json").read_text())
        mcp["mcpServers"]["ai-shifu"]["url"] = config.production_mcp_url
        manifest = json.loads((CHANNEL / ".codebuddy-plugin/plugin.json").read_text())
        payload = {
            ".mcp.json": json.dumps(mcp).encode(),
            "agents/ai-shifu.md": (CHANNEL / "agents/ai-shifu.md").read_bytes(),
            **{f"skills/{CREATOR}/{path}": data for path, data in output.items()},
            **{
                f"skills/ai-shifu-learning-report/{path}": data
                for path, data in directory_contents(
                    ROOT / "skills/ai-shifu-learning-report"
                ).items()
            },
        }
        validate_connection(payload, manifest, expected_url=config.production_mcp_url)
        with self.assertRaisesRegex(ValueError, "scripts/requirements.txt"):
            validate_connection(
                {
                    key: data
                    for key, data in payload.items()
                    if key != f"skills/{CREATOR}/{requirements}"
                },
                manifest,
            )
        with self.assertRaisesRegex(ValueError, "production configuration"):
            validate_connection(
                payload, manifest, expected_url="https://dev.example/api/mcp"
            )
        with self.assertRaisesRegex(ValueError, "explicitly select MCP"):
            validate_connection(
                {**payload, "agents/ai-shifu.md": b"Use the platform tools."}, manifest
            )

    def test_same_import_workflow_declares_both_calling_conventions(self):
        base = ROOT / "skills" / CREATOR / "references"
        workflow = (base / "build-and-import.md").read_text()
        cli = (base / "cli/cli-reference.md").read_text()
        mcp = (base / "mcp-reference.md").read_text()
        self.assertIn("same BID", workflow)
        self.assertIn("A requested draft stays unpublished.", workflow)
        self.assertIn("import --new --json-file", cli)
        for tool in (
            "create_empty_course",
            "update_course",
            "add_outline",
            "update_lesson",
            "get_lesson",
        ):
            with self.subTest(tool=tool):
                self.assertIn(tool, mcp)
        self.assertIn("base_revision", mcp)
        self.assertIn("build-and-import.md", mcp)
