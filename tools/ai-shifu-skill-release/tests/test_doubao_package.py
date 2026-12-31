from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from ai_shifu_release import TOOL_ROOT
from ai_shifu_release.artifacts import directory_contents
from ai_shifu_release.channels import doubao, doubao_mcp
from ai_shifu_release.skill_metadata import update_skill_frontmatter


class DoubaoPackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = doubao.load_profile(
            Path(__file__).resolve().parents[1] / "channels/doubao/profile.json"
        )
        self.source = {
            "name": "ai-shifu-course-creator",
            "description": "Create and manage AI-Shifu courses.",
            "version_management": "standalone",
        }

    def test_manifest_uses_official_plugin_fields(self) -> None:
        manifest = doubao.render_plugin(self.profile, "1.2.3")
        self.assertEqual(manifest["name"], "ai-shifu")
        self.assertEqual(manifest["version"], "1.2.3")
        self.assertEqual(
            manifest["extensions"]["com.doubao"]["displayName"],
            {"zh": "AI 师傅教学专家", "en": "AI-Shifu Teaching Expert"},
        )
        self.assertEqual(
            manifest["extensions"]["com.doubao"]["icon"],
            "./com.doubao/assets/plugin-icon.png",
        )
        self.assertEqual(
            manifest["extensions"]["com.doubao"]["privacyPolicyUrl"],
            "https://app.ai-shifu.cn/privacy",
        )
        self.assertEqual(
            set(manifest), {"name", "version", "description", "extensions"}
        )
        services = manifest["extensions"]["com.doubao"]["mcpServers"]
        self.assertEqual(set(services), {"ai-shifu"})
        self.assertEqual(
            services["ai-shifu"]["displayName"],
            {"zh": "AI 师傅课程服务", "en": "AI-Shifu Course Service"},
        )
        self.assertIn("授权", services["ai-shifu"]["displayDescription"]["zh"])

    def test_rejects_invalid_bilingual_display_fields(self) -> None:
        for key in (
            "name_en",
            "description_en",
            "display_name_en",
            "display_description_en",
        ):
            for value in (None, " \t", 1, "界" * 342):
                with self.subTest(key=key, value_type=type(value)):
                    profile = copy.deepcopy(self.profile)
                    target = (
                        profile["mcp_server"] if key.startswith("display_") else profile
                    )
                    if value is None:
                        del target[key]
                    else:
                        target[key] = value
                    with self.assertRaisesRegex(ValueError, "Doubao"):
                        doubao.validate_profile(profile)
        for name in (
            "AI师傅",
            "师傅2",
            "AI  师傅",
            "AI　师傅",
            "Agentic",
            "MCP",
            "CLI",
            "连接器",
            "智能体",
            "界" * 22,
        ):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Doubao"):
                doubao.validate_profile({**self.profile, "name_en": name})

    def test_mcp_requires_a_valid_server_without_credentials(self) -> None:
        with self.assertRaisesRegex(ValueError, "native MCP profile"):
            doubao.validate_profile({**self.profile, "package_format": "plugin-v2"})
        server = self.profile["mcp_server"]
        for bad in (
            None,
            {**server, "headers": {"Authorization": "Bearer example"}},
            {**server, "url": "https://other.example/api/mcp"},
            {**server, "url": server["url"] + "?token=example"},
            {**server, "display_name": "  "},
            {**server, "display_description": "x" * 1025},
        ):
            with self.subTest(server=bad), self.assertRaisesRegex(ValueError, "Doubao"):
                doubao.validate_profile({**self.profile, "mcp_server": bad})

    def test_doubao_preserves_the_shared_course_workflows(self) -> None:
        source = directory_contents(
            TOOL_ROOT.parents[1] / "skills" / self.source["name"]
        )
        access = (TOOL_ROOT / "channels/doubao/platform-access.md").read_bytes()
        files = doubao_mcp.creator_files(
            source, access, package_format=self.profile["package_format"]
        )
        self.assertIn(b"Doubao Work", files[doubao_mcp.BROWSER])
        for host in (b"Codex", b"WorkBuddy", b"Claude Code"):
            self.assertNotIn(host, files[doubao_mcp.BROWSER])
        old = doubao_mcp.creator_files(source, access, package_format="plugin-v3")
        self.assertEqual(old[doubao_mcp.BROWSER], source[doubao_mcp.BROWSER])
        for path in (
            "SKILL.md",
            "references/cli/course-directory-spec.md",
            "references/analytics/guide.md",
            "references/mcp-reference.md",
            "references/course-sync.md",
            "references/course-management.md",
            "references/build-and-import.md",
            "scripts/course_workspace.py",
            "scripts/image_preparation.py",
            "scripts/requirements.txt",
        ):
            self.assertEqual(files[path], source[path], path)
        for path in (
            ".env.example",
            "scripts/shifu-cli.py",
            "scripts/profile_store.py",
            "references/authentication.md",
            "references/cli/cli-reference.md",
        ):
            self.assertNotIn(path, files)
        self.assertEqual(files["references/platform-access.md"], access)
        self.assertIn(b"](../SKILL.md#automatic-platform-updates)", access)
        updates = files["SKILL.md"].split(b"## Automatic Platform Updates", 1)[1]
        updates = updates.split(b"## Full-Course Creation Outcome", 1)[0]
        self.assertIn(b"**Doubao only.**", updates)
        self.assertIn(b"automatic draft saves and default publication", updates)
        self.assertIn(b"Wait for explicit confirmation", updates)

    def test_current_profile_requires_an_https_privacy_policy(self) -> None:
        profile = self.profile.copy()
        del profile["privacy_policy_url"]
        with self.assertRaisesRegex(ValueError, "privacy_policy_url"):
            doubao.validate_profile(profile)
        for url in (
            None,
            1,
            "",
            "/privacy",
            "http://example.org/privacy",
            "https:///privacy",
            "https://user:pass@example.org/privacy",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(
                ValueError, "privacy_policy_url"
            ):
                doubao.validate_profile(dict(profile, privacy_policy_url=url))

    def test_source_description_and_metadata_are_preserved(self) -> None:
        updates = doubao.skill_overrides(self.profile["skills"][0], self.source)
        self.assertEqual(
            updates,
            {
                "metadata.display_name": "课程制作管理",
                "metadata.display_description": self.source["description"],
                "version_management": "plugin",
            },
        )
        source = (
            "---\nname: ai-shifu-course-creator\n"
            "description: Create and manage AI-Shifu courses.\n"
            "metadata:\n  version: 1.2.3\n  version_management: standalone\n"
            "  short-description: Example\n---\n# Body\n"
        )
        result = update_skill_frontmatter(source, updates, "test")
        self.assertIn("  version_management: plugin\n", result)
        self.assertIn("  short-description: Example\n", result)
        self.assertIn('  display_name: "课程制作管理"\n', result)
        self.assertIn(
            '  display_description: "Create and manage AI-Shifu courses."\n', result
        )
        self.assertTrue(result.endswith("---\n# Body\n"))
        self.assertNotIn("\nlabel:", result)
        self.assertNotIn("\nicon:", result)

    def test_display_description_omits_search_only_abbreviation(self) -> None:
        source = dict(self.source, description="Create with MarkdownFlow (MDF).")
        overrides = doubao.skill_overrides(self.profile["skills"][0], source)
        self.assertEqual(
            overrides["metadata.display_description"], "Create with MarkdownFlow."
        )
        self.assertNotIn("description", overrides)
        self.assertEqual(source["description"], "Create with MarkdownFlow (MDF).")

    def test_quoted_source_descriptions_are_decoded_for_display(self) -> None:
        for raw, expected in (
            (
                r'"Create a \"course\" and use \u4e2d\u6587."',
                'Create a "course" and use 中文.',
            ),
            ("'Create the author''s course.'", "Create the author's course."),
        ):
            with self.subTest(raw=raw):
                frontmatter = "name: ai-shifu-course-creator\ndescription: " + raw
                source = doubao.parse_plugin_source_frontmatter(frontmatter)
                overrides = doubao.skill_overrides(self.profile["skills"][0], source)
                self.assertEqual(overrides["metadata.display_description"], expected)
                document = f"---\n{frontmatter}\n---\n# Body\n"
                result = update_skill_frontmatter(document, overrides, "test")
                self.assertIn("description: " + raw, result)
                self.assertEqual(
                    doubao.parse_frontmatter(result)["description"], expected
                )

    def test_unindented_comments_do_not_split_metadata(self) -> None:
        text = (
            "---\nname: x\ndescription: Example\nmetadata:\n"
            "  version: 1.2.3\n# Display fields: retained comment\n"
            "  display_name: Old\n  version_management: standalone\n---\nBody\n"
        )
        result = update_skill_frontmatter(
            text,
            {"metadata.display_name": "New", "version_management": "plugin"},
            "test",
        )
        self.assertEqual(result.count("  display_name:"), 1)
        self.assertEqual(result.count("  version_management:"), 1)
        self.assertIn("# Display fields: retained comment", result)
        self.assertIn("  version_management: plugin", result)
        self.assertEqual(
            doubao.parse_frontmatter(result)["metadata.display_name"], "New"
        )

    def test_metadata_hex_integers_must_be_quoted(self) -> None:
        for value in ("0x10", "-0XFF", "0x1_FF", "0x10 # hex integer"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "strings"),
            ):
                update_skill_frontmatter(
                    f"---\nname: x\nmetadata:\n  retry_count: {value}\n---\nBody\n",
                    {"metadata.display_name": "New"},
                    "test",
                )
        for value in ('"0x10"', "'0x10'"):
            with self.subTest(value=value):
                result = update_skill_frontmatter(
                    f"---\nname: x\nmetadata:\n  retry_count: {value}\n---\nBody\n",
                    {"metadata.display_name": "New"},
                    "test",
                )
                self.assertIn(f"  retry_count: {value}", result)

    def test_adds_metadata_when_missing(self) -> None:
        text = "---\nname: report\ndescription: Report\n---\nBody\n"
        result = update_skill_frontmatter(
            text,
            {"metadata.display_name": "报告", "metadata.display_description": "Report"},
            "test",
        )
        self.assertIn(
            'metadata:\n  display_name: "报告"\n  display_description: "Report"', result
        )

    def test_rejects_invalid_or_duplicate_metadata(self) -> None:
        for metadata in (
            "metadata: {version: 1}\n",
            "metadata:\n  version: 1\n",
            "metadata:\n  one: a\n  one: b\n",
            "metadata:\n  nested:\n    item: value\n",
            "metadata:\n  a: x\nmetadata:\n  b: y\n",
        ):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                update_skill_frontmatter(
                    "---\nname: x\n" + metadata + "---\nbody\n",
                    {"metadata.display_name": "x"},
                    "test",
                )

    def test_rejects_bad_source_and_profile(self) -> None:
        for description in ("", " ", "x" * 1025):
            source = dict(self.source, description=description)
            with (
                self.subTest(description=description[:8]),
                self.assertRaisesRegex(ValueError, "description"),
            ):
                doubao.skill_overrides(self.profile["skills"][0], source)
        profile = copy.deepcopy(self.profile)
        profile["package_format"] = "unknown"
        with self.assertRaisesRegex(ValueError, "Unsupported Doubao package format"):
            doubao.validate_profile(profile)
        profile = copy.deepcopy(self.profile)
        profile["skills"][0]["name"] = "x" * 65
        with self.assertRaises(ValueError):
            doubao.validate_profile(profile)

    def test_legacy_profile_is_still_recognized(self) -> None:
        path = Path(__file__).parent / "fixtures/doubao-legacy-profile.json"
        legacy = json.loads(path.read_text())
        doubao.validate_profile(legacy)
        self.assertNotIn("package_format", legacy)


if __name__ == "__main__":
    unittest.main()
