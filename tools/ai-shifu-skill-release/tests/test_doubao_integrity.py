from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from ai_shifu_release.artifacts import content_hash, file_hash
from ai_shifu_release.channels import doubao
from ai_shifu_release.publishing import ManualPublisher
from ai_shifu_release.release_state import ReleaseContext
from ai_shifu_release.verify import verify
from support import ReleaseFixture


class DoubaoIntegrityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = ReleaseFixture()
        cls.fixture.setUp()
        cls.addClassCleanup(cls.fixture.tearDown)
        cls.original = cls.fixture.build(source_ref="main")

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.release_dir = self.root / "release"
        shutil.copytree(self.original, self.release_dir)
        self.report = json.loads((self.release_dir / "release.json").read_text())
        self.record = self.report["artifacts"]["doubao"]
        self.package = self.release_dir / self.record["directory"]
        self.profile = json.loads(self.record["source_profile_json"])
        self.source_frontmatter = ReleaseFixture.source_frontmatter(self.report)

    def test_valid_release_and_copied_release_verify(self) -> None:
        verify(self.release_dir)
        copied = self.root / "copied"
        shutil.copytree(self.release_dir, copied)
        verify(copied)

    def test_native_connection_and_local_tools(self) -> None:
        self.assertEqual(self.record["transport"], "mcp-oauth")
        with zipfile.ZipFile(self.release_dir / self.record["archive"]) as archive:
            extension = json.loads(archive.read("plugin.json"))["extensions"][
                "com.doubao"
            ]
            for display in (extension, extension["mcpServers"]["ai-shifu"]):
                for key in ("displayName", "displayDescription"):
                    for language in ("zh", "en"):
                        self.assertTrue(display[key][language].strip())
            self.assertEqual(
                json.loads(archive.read("mcp.json")),
                {
                    "mcpServers": {
                        "ai-shifu": {
                            "type": "streamable-http",
                            "url": "https://app.ai-shifu.cn/api/mcp",
                        }
                    }
                },
            )
            creator = "skills/ai-shifu-course-creator/"
            access = archive.read(creator + "references/platform-access.md").decode()
            self.assertIn("`transport: mcp`", access)
            self.assertNotIn("defaults to CLI", access)
            self.assertNotIn(creator + ".env.example", archive.namelist())
            self.assertIn(creator + "scripts/course_workspace.py", archive.namelist())
            self.assertIn(creator + "scripts/image_preparation.py", archive.namelist())
        self.assertIn(
            ".env.example",
            self.record["embedded_skills"][self.profile["primary_skill"]][
                "source_files"
            ],
        )

    def test_rejects_static_credentials_even_after_rehashing(self) -> None:
        path = self.package / "mcp.json"
        config = json.loads(path.read_bytes())
        config["mcpServers"]["ai-shifu"]["headers"] = {
            "Authorization": "Bearer example"
        }
        path.write_text(json.dumps(config, indent=2) + "\n")
        ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)
        with self.assertRaisesRegex(ValueError, "mcp.json"):
            verify(self.release_dir)

    def test_manual_plan_checks_guide_against_commit(self) -> None:
        creator = self.record["embedded_skills"][self.profile["primary_skill"]]
        guide = self.package / creator["root"] / "references/platform-access.md"
        guide.write_text(guide.read_text() + "\nAsk for a password.\n")
        creator["platform_access_sha256"] = file_hash(guide)
        ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)

        publisher = ManualPublisher(ReleaseContext.load(self.release_dir))
        with self.assertRaisesRegex(ValueError, "guide differs from the source commit"):
            publisher.plan(("doubao",))
        self.assertFalse((self.release_dir / "release-report.json").exists())
        self.assertIn("workbuddy", publisher.plan(("workbuddy",)))

    def test_manual_plan_checks_test_prompts_against_commit(self) -> None:
        self.profile["recommended_instructions"][0] = (
            "仅在本地准备一节面向教师的演示课，不要登录和发布"
        )
        candidate = json.dumps(self.profile)
        self.record["source_profile_json"] = candidate
        self.record["source_profile_sha256"] = content_hash(candidate.encode())
        (self.release_dir / "release.json").write_text(json.dumps(self.report))
        publisher = ManualPublisher(ReleaseContext.load(self.release_dir))
        with self.assertRaisesRegex(
            ValueError, "profile differs from the source commit"
        ):
            publisher.plan(("workbuddy", "doubao"))
        self.assertFalse((self.release_dir / "release-report.json").exists())

    def test_rejects_mcp_file_drift_even_after_rehashing(self) -> None:
        for path, replacement, reason in (
            ("mcp.json", None, "mcp.json"),
            ("skills/.mcp.json", "{}", "Unexpected Doubao plugin file"),
            ("com.doubao/auth/ai-shifu.json", "{}", "Unexpected Doubao plugin file"),
            ("skills/ai-shifu-course-creator/scripts/shifu-cli.py", "", "standalone"),
            (
                "skills/ai-shifu-course-creator/references/mcp-reference.md",
                None,
                "Missing Doubao MCP",
            ),
            (
                "skills/ai-shifu-course-creator/references/platform-access.md",
                (self.fixture.skill / "references/platform-access.md").read_text(),
                "must select MCP",
            ),
            (
                "skills/ai-shifu-course-creator/references/platform-access.md",
                "Use `transport: mcp` [tools](mcp-reference.md) or ask for a password.",
                "guide differs",
            ),
        ):
            with self.subTest(path=path):
                target = self.package / path
                original = target.read_bytes() if target.exists() else None
                if replacement is None:
                    target.unlink()
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(replacement)
                ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)
                with self.assertRaisesRegex(ValueError, reason):
                    verify(self.release_dir)
                if original is None:
                    target.unlink()
                else:
                    target.write_bytes(original)

    def test_privacy_policy_is_required_in_the_packaged_manifest(self) -> None:
        with zipfile.ZipFile(self.release_dir / self.record["archive"]) as archive:
            plugin = json.loads(archive.read("plugin.json"))
        extension = plugin["extensions"]["com.doubao"]
        self.assertEqual(
            extension.pop("privacyPolicyUrl"), self.profile["privacy_policy_url"]
        )
        (self.package / "plugin.json").write_text(json.dumps(plugin))
        ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)
        with self.assertRaisesRegex(ValueError, "plugin.json differs"):
            verify(self.release_dir)

    def test_rejects_missing_english_display_after_rehashing(self) -> None:
        path = self.package / "plugin.json"
        manifest = json.loads(path.read_text())
        del manifest["extensions"]["com.doubao"]["displayName"]["en"]
        path.write_text(json.dumps(manifest, ensure_ascii=False))
        ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)
        with self.assertRaisesRegex(ValueError, "plugin.json differs"):
            verify(self.release_dir)

    def test_rejects_icon_symlink_outside_package(self) -> None:
        icon = self.package / doubao.ICON_PATH
        external = self.root / "external.png"
        shutil.copy2(icon, external)
        icon.unlink()
        icon.symlink_to(external)
        with self.assertRaisesRegex(ValueError, "escapes release directory"):
            doubao.validate_package(self.package, self.profile, self.source_frontmatter)

    def test_rejects_invalid_icon_dimensions_and_size(self) -> None:
        icon = self.package / doubao.ICON_PATH
        data = bytearray(icon.read_bytes())
        data[16:20] = (256).to_bytes(4, "big")
        data[20:24] = (256).to_bytes(4, "big")
        icon.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "512x512"):
            doubao.validate_package(self.package, self.profile, self.source_frontmatter)

    def test_rejects_manifest_version_after_rehashing(self) -> None:
        path = self.package / "plugin.json"
        manifest = json.loads(path.read_text())
        manifest["version"] = "9.9.9"
        path.write_text(json.dumps(manifest, ensure_ascii=False))
        ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)
        with self.assertRaisesRegex(ValueError, "plugin.json differs"):
            verify(self.release_dir)

    def test_rejects_missing_skill_and_legacy_workspace(self) -> None:
        (self.package / "skills/course-direction-advisor/SKILL.md").unlink()
        with self.assertRaisesRegex(ValueError, "missing SKILL.md"):
            doubao.validate_package(self.package, self.profile, self.source_frontmatter)
        (self.package / "workspace").mkdir()
        with self.assertRaisesRegex(ValueError, "legacy partner"):
            doubao.validate_package(self.package, self.profile, self.source_frontmatter)

    def test_rejects_placeholder_and_cross_skill_links(self) -> None:
        skill = self.package / "skills/ai-shifu-course-creator/SKILL.md"
        original = skill.read_text()
        for target in ("url", "../course-direction-advisor/SKILL.md"):
            with self.subTest(target=target):
                skill.write_text(original + f"\n![example]({target})\n")
                with self.assertRaisesRegex(ValueError, "skill reference"):
                    doubao.validate_package(
                        self.package, self.profile, self.source_frontmatter
                    )

    def test_rejects_oversized_file_and_too_many_entries(self) -> None:
        extra = self.package / "large.bin"
        extra.write_bytes(b"x" * (doubao.MAX_FILE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "exceeds 2 MiB"):
            doubao.validate_package(self.package, self.profile, self.source_frontmatter)
        extra.unlink()
        many = self.package / "extra"
        many.mkdir()
        for number in range(doubao.MAX_ENTRIES):
            (many / str(number)).write_text("x")
        with self.assertRaisesRegex(ValueError, "1024 ZIP entries"):
            doubao.validate_package(self.package, self.profile, self.source_frontmatter)

    def test_rejects_non_whitelisted_skill_change_after_rehashing(self) -> None:
        skill = self.package / "skills/ai-shifu-learning-report/SKILL.md"
        skill.write_text(
            skill.read_text().replace("# Learning Report", "# Changed Report")
        )
        ReleaseFixture.refresh_doubao_hashes(self.release_dir, self.report)
        with self.assertRaisesRegex(ValueError, "body differs"):
            verify(self.release_dir)

    def test_zip_limits_include_directory_entries_and_expanded_sizes(self) -> None:
        archive = self.root / "limits.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("folder/", "")
            bundle.writestr("folder/large.txt", "a" * 2000)
        with patch.object(doubao, "MAX_ENTRIES", 1):
            with self.assertRaisesRegex(ValueError, "1024 ZIP entries"):
                doubao.validate_archive_limits(archive)
        with patch.object(doubao, "MAX_FILE_BYTES", 1000):
            with self.assertRaisesRegex(ValueError, "exceeding 2 MiB"):
                doubao.validate_archive_limits(archive)
        with self.assertRaisesRegex(ValueError, "1000 bytes uncompressed"):
            doubao.validate_archive_limits(archive, limit=1000)


class DoubaoLegacyCompatibilityTest(ReleaseFixture, unittest.TestCase):
    def test_v3_remains_verifiable_but_cannot_be_planned_for_submission(self) -> None:
        path = (
            self.source_repo
            / "tools/ai-shifu-skill-release/channels/doubao/profile.json"
        )
        profile = json.loads(path.read_text())
        profile["package_format"] = "plugin-v3"
        del profile["name_en"], profile["description_en"]
        del (
            profile["mcp_server"]["display_name_en"],
            profile["mcp_server"]["display_description_en"],
        )
        path.write_text(json.dumps(profile, ensure_ascii=False))
        self.git("add", str(path.relative_to(self.source_repo)))
        self.git("commit", "-m", "historical Chinese-only MCP fixture")
        old = self.build()
        verify(old)
        publisher = ManualPublisher(ReleaseContext.load(old))
        with self.assertRaisesRegex(ValueError, "bilingual"):
            publisher.plan(("doubao",))
        self.assertIn("workbuddy", publisher.plan(("workbuddy",)))

    def test_mcp_only_changes_doubao_and_v2_still_verifies(self) -> None:
        current = self.build()
        path = (
            self.source_repo
            / "tools/ai-shifu-skill-release/channels/doubao/profile.json"
        )
        profile = json.loads(path.read_text())
        profile["package_format"] = "plugin-v2"
        del profile["mcp_server"]
        path.write_text(json.dumps(profile, ensure_ascii=False))
        self.git("add", str(path.relative_to(self.source_repo)))
        self.git("commit", "-m", "historical skill-only plugin fixture")
        old = self.build()
        verify(old)
        verify(current)
        old_artifacts = json.loads((old / "release.json").read_text())["artifacts"]
        new_artifacts = json.loads((current / "release.json").read_text())["artifacts"]
        for name in ("clawhub", "skillhub", "workbuddy"):
            self.assertEqual(
                (old / old_artifacts[name]["archive"]).read_bytes(),
                (current / new_artifacts[name]["archive"]).read_bytes(),
                name,
            )
        legacy = old_artifacts["doubao"]
        self.assertNotIn("transport", legacy)
        with zipfile.ZipFile(old / legacy["archive"]) as archive:
            self.assertNotIn("mcp.json", archive.namelist())
            self.assertIn(
                "skills/ai-shifu-course-creator/.env.example", archive.namelist()
            )
            ext = json.loads(archive.read("plugin.json"))["extensions"]["com.doubao"]
            self.assertIn("privacyPolicyUrl", ext)
            self.assertNotIn("mcpServers", ext)

    def test_rebuild_plugin_before_the_privacy_policy_requirement(self) -> None:
        path = (
            self.source_repo
            / "tools/ai-shifu-skill-release/channels/doubao/profile.json"
        )
        profile = json.loads(path.read_text())
        profile["package_format"] = "plugin-v1"
        del profile["mcp_server"]
        del profile["privacy_policy_url"]
        path.write_text(json.dumps(profile, ensure_ascii=False))
        self.git("add", str(path.relative_to(self.source_repo)))
        self.git("commit", "-m", "historical plugin fixture")
        release = self.build()
        report = json.loads((release / "release.json").read_text())
        record = report["artifacts"]["doubao"]
        with zipfile.ZipFile(release / record["archive"]) as archive:
            plugin = json.loads(archive.read("plugin.json"))
        self.assertNotIn("privacyPolicyUrl", plugin["extensions"]["com.doubao"])
        verify(release)

    def test_build_and_verify_historical_profile(self) -> None:
        profile = (
            self.source_repo
            / "tools/ai-shifu-skill-release/channels/doubao/profile.json"
        )
        legacy = Path(__file__).parent / "fixtures/doubao-legacy-profile.json"
        shutil.copy2(legacy, profile)
        self.git("add", str(profile.relative_to(self.source_repo)))
        self.git("commit", "-m", "historical partner fixture")
        release = self.build()
        report = json.loads((release / "release.json").read_text())
        record = report["artifacts"]["doubao"]
        root = release / record["directory"]
        self.assertTrue((root / "agent.yml").is_file())
        self.assertTrue(
            (root / "workspace/skills/ai-shifu-course-creator/SKILL.md").is_file()
        )
        self.assertEqual(record["archive_root"], "doubao-ai-shifu-1.2.3")
        verify(release)
        self.assertEqual(self.build(), release)


if __name__ == "__main__":
    unittest.main()
