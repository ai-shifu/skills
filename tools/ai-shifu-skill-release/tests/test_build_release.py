from __future__ import annotations

import hashlib
import json
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ai_shifu_release import artifacts, build, skill_metadata
from ai_shifu_release import verify as verification
from ai_shifu_release.channels import doubao as doubao_channel
from ai_shifu_release.channels import workbuddy
from ai_shifu_release.publishing import ManualPublisher
from ai_shifu_release.release_state import ReleaseContext
from support import ReleaseFixture

TOOL_ROOT = Path(__file__).resolve().parents[1]


class BuildReleaseTest(ReleaseFixture, unittest.TestCase):
    def test_workbuddy_includes_complete_learning_report_from_pinned_source(
        self,
    ) -> None:
        for relative, content in {
            "scripts/render_report.py": "print('report renderer')\n",
            "assets/report-template.html": "<html>report template</html>\n",
        }.items():
            target = self.report_skill / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.git(
            "add",
            "skills/ai-shifu-learning-report/scripts",
            "skills/ai-shifu-learning-report/assets",
        )
        self.git("commit", "-m", "fixture report resources")

        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        artifact = report["artifacts"]["workbuddy"]
        root = self.extract_workbuddy(release_dir, "learning-report")
        plugin = json.loads((root / ".codebuddy-plugin/plugin.json").read_text())
        self.assertEqual(
            plugin["skills"],
            ["./skills/ai-shifu-course-creator", "./skills/ai-shifu-learning-report"],
        )
        packaged = root / "skills/ai-shifu-learning-report"
        self.assertEqual((packaged / "SKILL.md").read_text(), self.report_skill_text)
        for relative in (
            "references/guide.md",
            "scripts/render_report.py",
            "assets/report-template.html",
        ):
            self.assertEqual(
                (packaged / relative).read_bytes(),
                (self.report_skill / relative).read_bytes(),
            )
        self.assertEqual(
            artifact["companion_skills"]["ai-shifu-learning-report"]["source_commit"],
            report["source"]["commit"],
        )
        agent = (root / "agents/ai-shifu.md").read_text()
        self.assertIn(
            "skills: [ai-shifu-course-creator, ai-shifu-learning-report]", agent
        )
        self.assertNotIn("课程数据分析、用户运营等扩展能力尚在开发中", agent)
        self.assertIn("学习报告", plugin["quickPrompts"][2]["zh"])
        verification.verify(release_dir)

    def test_workbuddy_collects_report_independently_of_doubao_profile(self) -> None:
        profile_path = (
            self.source_repo
            / "tools/ai-shifu-skill-release/channels/doubao/profile.json"
        )
        profile = json.loads(profile_path.read_text())
        profile["skills"] = [
            item
            for item in profile["skills"]
            if item["name"] != "ai-shifu-learning-report"
        ]
        profile_path.write_text(json.dumps(profile, ensure_ascii=False))
        self.git("add", str(profile_path.relative_to(self.source_repo)))
        self.git("commit", "-m", "fixture separate channel skills")
        root = self.extract_workbuddy(self.build(), "independent-report")
        self.assertEqual(
            (root / "skills/ai-shifu-learning-report/SKILL.md").read_text(),
            self.report_skill_text,
        )

    def test_workbuddy_verification_rejects_report_drift_with_refreshed_archive_hash(
        self,
    ) -> None:
        release_dir = self.build()
        report_path = release_dir / "release.json"
        report = json.loads(report_path.read_text())
        root = self.extract_workbuddy(release_dir, "tampered-report")
        target = root / "skills/ai-shifu-learning-report/references/guide.md"
        target.write_text("changed report guidance\n")
        self.refresh_expert(release_dir, report, root)
        with self.assertRaisesRegex(
            ValueError, "workbuddy ai-shifu-learning-report source file differs"
        ):
            verification.verify(release_dir)

    @staticmethod
    def refresh_expert(release: Path, report: dict, root: Path) -> None:
        artifact = report["artifacts"]["workbuddy"]
        report_path = release / "release.json"
        archive = release / artifact["archive"]
        artifacts.write_zip(root, archive, root.name)
        artifact["sha256"] = artifacts.file_hash(archive)
        report["release_sha256"] = artifacts.release_hash(
            [
                digest
                for channel in artifacts.CHANNEL_ORDER
                for digest in artifacts.artifact_hashes(report["artifacts"][channel])
            ]
        )
        report_path.write_text(json.dumps(report))

    def test_workbuddy_manual_plan_checks_rehashed_guide_against_commit(self) -> None:
        release = self.build()
        report_path = release / "release.json"
        report = json.loads(report_path.read_text())
        artifact = report["artifacts"]["workbuddy"]
        root = self.extract_workbuddy(release, "changed-guide")
        guide = root / "skills/ai-shifu-course-creator/references/platform-access.md"
        guide.write_text(guide.read_text() + "Changed instructions.\n")
        self.refresh_expert(release, report, root)
        with self.assertRaisesRegex(
            ValueError, "WorkBuddy MCP platform access guide differs"
        ):
            verification.verify(release)
        artifact["platform_access_sha256"] = artifacts.file_hash(guide)
        report_path.write_text(json.dumps(report))
        publisher = ManualPublisher(ReleaseContext.load(release))
        with self.assertRaisesRegex(
            ValueError, "WorkBuddy MCP guide differs from the source commit"
        ):
            publisher.plan(("workbuddy",))

    def test_workbuddy_manual_plan_rejects_disguised_legacy_guide(self) -> None:
        release = self.build()
        report_path = release / "release.json"
        report = json.loads(report_path.read_text())
        artifact = report["artifacts"]["workbuddy"]
        root = self.extract_workbuddy(release, "standalone-in-expert")
        guide = "references/platform-access.md"
        (root / "skills/ai-shifu-course-creator" / guide).write_bytes(
            (self.skill / guide).read_bytes()
        )
        del artifact["transport"]
        del artifact["platform_access_sha256"]
        self.refresh_expert(release, report, root)
        publisher = ManualPublisher(ReleaseContext.load(release))
        with self.assertRaisesRegex(ValueError, "WorkBuddy MCP guide differs"):
            publisher.plan(("workbuddy",))
        self.assertFalse((release / "release-report.json").exists())

    def test_workbuddy_guide_is_pinned_and_required(self) -> None:
        guide = self.workbuddy_config.parents[1] / "platform-access.md"
        original = guide.read_bytes()
        guide.unlink()
        root = self.extract_workbuddy(self.build(), "committed-guide")
        access = "skills/ai-shifu-course-creator/references/platform-access.md"
        self.assertEqual((root / access).read_bytes(), original)
        self.git("add", str(guide.relative_to(self.source_repo)))
        self.git("commit", "-m", "missing guide")
        with self.assertRaisesRegex(
            ValueError, "WorkBuddy MCP platform access guide is missing"
        ):
            self.build()

    def test_historical_workbuddy_keeps_original_access_guide(self) -> None:
        guide = self.workbuddy_config.parents[1] / "platform-access.md"
        guide.unlink()
        self.release_config.write_text(
            "".join(
                line
                for line in self.release_config.read_text().splitlines(keepends=True)
                if not line.startswith("platform_access =")
            )
        )
        self.git("add", "tools")
        self.git("commit", "-m", "historical native expert")
        release = self.build()
        artifact = json.loads((release / "release.json").read_text())["artifacts"][
            "workbuddy"
        ]
        self.assertNotIn("platform_access_sha256", artifact)
        root = self.extract_workbuddy(release, "historical")
        access = "references/platform-access.md"
        self.assertEqual(
            (root / "skills/ai-shifu-course-creator" / access).read_bytes(),
            (self.skill / access).read_bytes(),
        )
        publisher = ManualPublisher(ReleaseContext.load(release))
        self.assertIn("workbuddy", publisher.plan(("workbuddy",)))

    def test_workbuddy_rejects_invalid_or_duplicate_skill_references(self) -> None:
        for references in (
            ["./skills/../outside"],
            ["/skills/ai-shifu-learning-report"],
            ["./skills/ai-shifu-learning-report"] * 2,
        ):
            with self.subTest(references=references), self.assertRaises(ValueError):
                workbuddy.skill_names({"skills": references})

    def test_workbuddy_rejects_skill_directory_without_skill_document(self) -> None:
        root = self.extract_workbuddy(self.build(), "missing-report-skill")
        (root / "skills/ai-shifu-learning-report/SKILL.md").unlink()
        with self.assertRaisesRegex(ValueError, "SKILL.md"):
            workbuddy.validate_workbuddy_package(root, "1.2.3")

    def test_existing_output_cannot_hide_a_different_source_ref(self) -> None:
        release_dir = self.build(source_ref="main")
        commit = self.git("rev-parse", "main")
        with self.assertRaisesRegex(ValueError, "different source metadata"):
            self.build(source_ref=commit)
        report = json.loads((release_dir / "release.json").read_text())
        self.assertEqual(report["source"]["ref"], "main")

    def test_builds_all_artifacts_from_committed_source(self) -> None:
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        clawhub = release_dir / report["artifacts"]["clawhub"]["directory"]
        skillhub = release_dir / report["artifacts"]["skillhub"]["directory"]

        self.assertEqual(report["schema_version"], 6)
        self.assertEqual(set(report["artifacts"]), set(artifacts.CHANNEL_ORDER))
        self.assertEqual(report["skill"]["version"], "1.2.3")

        self.assertFalse((clawhub / ".env").exists())
        self.assertEqual(
            (clawhub / ".env.example").read_text(encoding="utf-8"),
            self.env_example,
        )
        self.assertFalse((clawhub / ".update-check.json").exists())
        self.assertFalse((clawhub / "design").exists())
        self.assertFalse((clawhub / "evals").exists())
        self.assertEqual((clawhub / "SKILL.md").read_text(), self.source_skill_text)

        expected_skillhub = skill_metadata.render_skill_variant(
            self.source_skill_text,
            {
                "slug": "ai-shifu-course-creator",
                "displayName": "ai-shifu-course-creator",
            },
            "fixture",
            top_level_version="1.2.3",
        )
        self.assertEqual((skillhub / "SKILL.md").read_text(), expected_skillhub)
        skillhub_frontmatter, _ = skill_metadata.read_skill_document(
            skillhub / "SKILL.md"
        )
        self.assertIn("\nversion: 1.2.3", skillhub_frontmatter)
        self.assertEqual((skillhub / "references/guide.md").read_text(), "guide\n")

        expected_plugin = skill_metadata.update_skill_frontmatter(
            self.source_skill_text,
            {"version_management": "plugin"},
            "fixture",
        )
        for channel, expected_root in (("workbuddy", "workbuddy-ai-shifu-1.2.3"),):
            archive_path = release_dir / report["artifacts"][channel]["archive"]
            with zipfile.ZipFile(archive_path) as archive:
                skill_file = archive.read(
                    f"{expected_root}/skills/ai-shifu-course-creator/SKILL.md"
                ).decode()
                guide = archive.read(
                    f"{expected_root}/skills/ai-shifu-course-creator/references/platform-access.md"
                )
                self.assertIn(b"mcp-reference.md", guide)
                self.assertNotIn(b"authentication.md", guide)
                self.assertNotIn(b"cli-reference.md", guide)
                self.assertNotIn(
                    f"{expected_root}/skills/ai-shifu-course-creator/.env.example",
                    archive.namelist(),
                )
                config = json.loads(archive.read(f"{expected_root}/.mcp.json"))
                self.assertEqual(
                    config["mcpServers"]["ai-shifu"]["x-workbuddy"]["auth"],
                    {"type": "oauth"},
                )
            self.assertEqual(skill_file, expected_plugin)
            # Plugin versions follow SKILL.md; the repository stores no version of its own.
            self.assertEqual(report["artifacts"][channel]["version"], "1.2.3")

        with zipfile.ZipFile(
            release_dir / report["artifacts"]["workbuddy"]["archive"]
        ) as archive:
            names = set(archive.namelist())
            config_path = "workbuddy-ai-shifu-1.2.3/.codebuddy-plugin/plugin.json"
            self.assertIn(config_path, names)
            self.assertNotIn(
                "workbuddy-ai-shifu-1.2.3/.workbuddy-plugin/plugin.json", names
            )
            plugin = json.loads(archive.read(config_path))
            agent = archive.read("workbuddy-ai-shifu-1.2.3/agents/ai-shifu.md").decode(
                "utf-8"
            )
            avatar = archive.read("workbuddy-ai-shifu-1.2.3/avatars/expert.png")
        self.assertEqual(plugin["version"], "1.2.3")
        self.assertGreaterEqual(len(plugin["displayDescription"]["zh"]), 40)
        self.assertLessEqual(len(plugin["displayDescription"]["zh"]), 50)
        self.assertEqual(len(plugin["tags"]), 3)
        self.assertEqual(len(plugin["quickPrompts"]), 3)
        self.assertEqual(plugin["defaultInitPrompt"], plugin["quickPrompts"][0])
        self.assertIn("displayName:\n  en: AI-Shifu\n  zh: AI师傅\n", agent)
        self.assertIn(
            "profession:\n  en: AI-Shifu Course Production Expert\n"
            "  zh: AI师傅课程制作专家\n",
            agent,
        )
        self.assertNotIn("\ntools:", agent)
        self.assertLessEqual(len(avatar), 500 * 1024)
        self.assertEqual(avatar[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(
            (
                int.from_bytes(avatar[16:20], "big"),
                int.from_bytes(avatar[20:24], "big"),
            ),
            (512, 512),
        )

        doubao = report["artifacts"]["doubao"]
        doubao_root = release_dir / doubao["directory"]
        profile = doubao_channel.load_profile(
            TOOL_ROOT / "channels/doubao/profile.json"
        )
        self.assertEqual(doubao_root.name, "doubao-ai-shifu-1.2.3")
        self.assertEqual(doubao["archive_root"], "")
        self.assertEqual(
            json.loads((doubao_root / "plugin.json").read_text()),
            doubao_channel.render_plugin(profile, "1.2.3"),
        )
        self.assertFalse((doubao_root / "agent.yml").exists())
        self.assertFalse((doubao_root / "workspace").exists())
        self.assertEqual(
            sorted(path.name for path in (doubao_root / "skills").iterdir()),
            [
                "ai-shifu-course-creator",
                "ai-shifu-learning-report",
                "course-direction-advisor",
            ],
        )
        self.assertFalse((doubao_root / "skills/ai-shifu-course-creator/.env").exists())
        embedded = doubao["embedded_skills"]
        self.assertEqual(set(embedded), {item["name"] for item in profile["skills"]})
        for item in profile["skills"]:
            name = item["name"]
            text = (doubao_root / "skills" / name / "SKILL.md").read_text()
            fields = doubao_channel.parse_frontmatter(text)
            self.assertEqual(fields["name"], name)
            self.assertEqual(fields["metadata.display_name"], item["display_name"])
            self.assertEqual(
                fields["metadata.display_description"], fields["description"]
            )
            self.assertEqual(embedded[name]["root"], f"skills/{name}")
            self.assertEqual(
                embedded[name]["source_commit"], report["source"]["commit"]
            )
        creator = doubao_channel.parse_frontmatter(
            (doubao_root / "skills/ai-shifu-course-creator/SKILL.md").read_text()
        )
        self.assertEqual(creator["version_management"], "plugin")
        advisor_root = doubao_root / "skills/course-direction-advisor"
        self.assertEqual(
            (advisor_root / "references/guide.md").read_text(), "advisor guide\n"
        )
        self.assertEqual(
            set(embedded["course-direction-advisor"]["source_files"]),
            {"SKILL.md", "references/guide.md"},
        )
        with zipfile.ZipFile(release_dir / doubao["archive"]) as archive:
            names = set(archive.namelist())
            self.assertIn("plugin.json", names)
            self.assertIn("com.doubao/assets/plugin-icon.png", names)
            self.assertIn("skills/course-direction-advisor/references/guide.md", names)
            self.assertFalse(
                any(name.startswith("doubao-ai-shifu-1.2.3/") for name in names)
            )
            self.assertFalse(any("__MACOSX" in name for name in names))
        for channel in ("clawhub", "skillhub", "workbuddy"):
            with zipfile.ZipFile(
                release_dir / report["artifacts"][channel]["archive"]
            ) as archive:
                self.assertFalse(
                    any(
                        "course-direction-advisor" in name
                        for name in archive.namelist()
                    )
                )

        verification.verify(release_dir)

    def test_doubao_display_description_omits_source_search_abbreviation(self) -> None:
        source = self.source_skill_text.replace(
            "description: Test fixture.",
            "description: Create with MarkdownFlow (MDF).",
        )
        (self.skill / "SKILL.md").write_text(source, encoding="utf-8")
        self.git("add", "skills/ai-shifu-course-creator/SKILL.md")
        self.git("commit", "-m", "fixture search abbreviation")
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        root = release_dir / report["artifacts"]["doubao"]["directory"]
        packaged = (root / "skills/ai-shifu-course-creator/SKILL.md").read_text()
        fields = doubao_channel.parse_frontmatter(packaged)
        self.assertEqual(fields["description"], "Create with MarkdownFlow (MDF).")
        self.assertEqual(
            fields["metadata.display_description"], "Create with MarkdownFlow."
        )
        self.assertEqual(packaged.count("MDF"), 1)
        verification.verify(release_dir)

    def test_doubao_preserves_quoted_source_and_updates_metadata_after_comment(
        self,
    ) -> None:
        source = self.source_skill_text.replace(
            "description: Test fixture.", r'description: "Create a \"course\"."'
        ).replace(
            "  version_management: standalone\n",
            "  version_management: standalone\n# Display fields\n  display_name: Old\n",
        )
        (self.skill / "SKILL.md").write_text(source, encoding="utf-8")
        self.git("add", "skills/ai-shifu-course-creator/SKILL.md")
        self.git("commit", "-m", "fixture quoted description and metadata comment")
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        root = release_dir / report["artifacts"]["doubao"]["directory"]
        packaged = (root / "skills/ai-shifu-course-creator/SKILL.md").read_text()
        fields = doubao_channel.parse_frontmatter(packaged)
        self.assertIn(r'description: "Create a \"course\"."', packaged)
        self.assertEqual(fields["metadata.display_description"], 'Create a "course".')
        self.assertEqual(fields["metadata.display_name"], "课程制作管理")
        self.assertEqual(packaged.count("  display_name:"), 1)
        verification.verify(release_dir)

    def test_channel_templates_keep_git_file_modes(self) -> None:
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        entries = {
            "workbuddy": "workbuddy-ai-shifu-1.2.3/agents/ai-shifu.md",
            "doubao": "plugin.json",
        }
        for channel, entry in entries.items():
            with self.subTest(channel=channel):
                archive = release_dir / report["artifacts"][channel]["archive"]
                with zipfile.ZipFile(archive) as package:
                    self.assertEqual(
                        (package.getinfo(entry).external_attr >> 16) & 0o777, 0o644
                    )

    def test_builds_exact_commit_and_rejects_version_mismatch(self) -> None:
        commit = self.git("rev-parse", "feature/newer-version")
        release_dir = self.build(source_ref=commit, expected_version="8.8.8")
        report = json.loads((release_dir / "release.json").read_text())
        self.assertEqual(report["source"]["commit"], commit)
        self.assertEqual(report["source"]["ref"], commit)
        self.assertEqual(report["skill"]["version"], "8.8.8")
        with self.assertRaisesRegex(ValueError, "does not match expected"):
            self.build(source_ref=commit, expected_version="1.2.3")

    def test_build_uses_committed_channel_templates(self) -> None:
        commit = self.git("rev-parse", "main")
        template = (
            self.source_repo
            / "tools/ai-shifu-skill-release/channels/workbuddy/.codebuddy-plugin/plugin.json"
        )
        template.write_text("tampered working tree", encoding="utf-8")
        self.write_publisher("Wrong Author", "wrong@example.com")
        release_dir = self.build(source_ref=commit)
        report = json.loads((release_dir / "release.json").read_text())
        archive = release_dir / report["artifacts"]["workbuddy"]["archive"]
        with zipfile.ZipFile(archive) as package:
            plugin = json.loads(
                package.read("workbuddy-ai-shifu-1.2.3/.codebuddy-plugin/plugin.json")
            )
        self.assertEqual(plugin["version"], "1.2.3")
        self.assertEqual(
            plugin["author"], {"name": "AI-Shifu", "email": "release@ai-shifu.cn"}
        )

    def test_build_requires_publisher_identity(self) -> None:
        self.write_publisher("__PUBLISHER_NAME__", "__PUBLISHER_EMAIL__")
        self.git("add", "tools/ai-shifu-skill-release/release.toml")
        self.git("commit", "-m", "invalid author fixture")
        with self.assertRaisesRegex(ValueError, "publisher.name.*placeholder"):
            self.build()

    def test_build_uses_configured_author_even_with_environment_values(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "AISHIFU_PUBLISHER_NAME": "Wrong Author",
                "AISHIFU_PUBLISHER_EMAIL": "wrong@example.com",
            },
        ):
            root = self.extract_workbuddy(self.build(), "configured-author")
        plugin = json.loads((root / ".codebuddy-plugin/plugin.json").read_text())
        self.assertEqual(
            plugin["author"], {"name": "AI-Shifu", "email": "release@ai-shifu.cn"}
        )

    def test_release_manifest_is_reproducible_for_same_commit(self) -> None:
        commit = self.git("rev-parse", "main")
        first = self.build(source_ref=commit)
        second_output = self.root / "second-dist"
        args = SimpleNamespace(
            source_repo_url=str(self.source_repo),
            source_ref=commit,
            expected_version="1.2.3",
            skill_name="ai-shifu-course-creator",
            output=str(second_output),
        )
        second = build.build(args)
        self.assertEqual(
            (first / "release.json").read_bytes(),
            (second / "release.json").read_bytes(),
        )

    def test_pinned_build_ignores_later_main_changes(self) -> None:
        pinned = self.git("rev-parse", "main")
        self.git("add", "skills/ai-shifu-course-creator/SKILL.md")
        self.git("commit", "-m", "later main version")
        self.assertNotEqual(self.git("rev-parse", "main"), pinned)
        release_dir = self.build(source_ref=pinned, expected_version="1.2.3")
        report = json.loads((release_dir / "release.json").read_text())
        self.assertEqual(report["source"]["commit"], pinned)
        self.assertEqual(report["skill"]["version"], "1.2.3")

    def test_doubao_verification_uses_profile_from_release_source(self) -> None:
        release_dir = self.build()
        report_path = release_dir / "release.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        record = report["artifacts"]["doubao"]
        self.assertEqual(
            hashlib.sha256(record["source_profile_json"].encode("utf-8")).hexdigest(),
            record["source_profile_sha256"],
        )
        with patch.object(
            doubao_channel,
            "load_profile",
            side_effect=AssertionError("local profile used"),
        ):
            verification.verify(release_dir)
        record["source_profile_json"] = record["source_profile_json"].replace(
            "AI 师傅教学专家", "Changed profile", 1
        )
        report_path.write_text(json.dumps(report), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "source profile is missing or differs"):
            verification.verify(release_dir)

    def test_workbuddy_rejects_legacy_config_directory(self) -> None:
        root = self.extract_workbuddy(self.build(), "legacy-workbuddy")
        legacy = root / ".workbuddy-plugin"
        (root / ".codebuddy-plugin").rename(legacy)

        with self.assertRaisesRegex(ValueError, "legacy .workbuddy-plugin"):
            workbuddy.validate_workbuddy_package(root, "1.2.3")

    def test_workbuddy_requires_bilingual_agent_metadata(self) -> None:
        root = self.extract_workbuddy(self.build(), "missing-agent-metadata")
        agent = root / "agents/ai-shifu.md"
        agent.write_text(
            agent.read_text(encoding="utf-8").replace(
                "displayName:\n  en: AI-Shifu\n  zh: AI师傅\n",
                "displayName:\n  en: AI-Shifu\n",
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "agent displayName.zh"):
            workbuddy.validate_workbuddy_package(root, "1.2.3")

    def test_workbuddy_requires_matching_initial_prompt(self) -> None:
        root = self.extract_workbuddy(self.build(), "mismatched-prompt")
        config = root / ".codebuddy-plugin/plugin.json"
        plugin = json.loads(config.read_text(encoding="utf-8"))
        plugin["defaultInitPrompt"]["zh"] = "不一致的提示语"
        config.write_text(json.dumps(plugin, ensure_ascii=False), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "must match quickPrompts"):
            workbuddy.validate_workbuddy_package(root, "1.2.3")

    def test_workbuddy_rejects_invalid_avatar(self) -> None:
        root = self.extract_workbuddy(self.build(), "invalid-avatar")
        (root / "avatars/expert.png").write_bytes(b"not a png")

        with self.assertRaisesRegex(ValueError, "avatar must be a PNG"):
            workbuddy.validate_workbuddy_package(root, "1.2.3")

    def test_workbuddy_rejects_agent_tools(self) -> None:
        root = self.extract_workbuddy(self.build(), "agent-tools")
        agent = root / "agents/ai-shifu.md"
        agent.write_text(
            agent.read_text(encoding="utf-8").replace(
                "maxTurns: 80\n", "tools: [Read, Write]\nmaxTurns: 80\n"
            ),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(ValueError, "must not declare tools"):
            workbuddy.validate_workbuddy_package(root, "1.2.3")

    def test_artifacts_are_deterministic_and_tampering_is_detected(self) -> None:
        first = self.build()
        first_report = json.loads((first / "release.json").read_text())
        (first / "release-report.json").write_text('{"status": "ready"}\n')
        hashes = {
            "clawhub": first_report["artifacts"]["clawhub"]["archive_sha256"],
            "skillhub": first_report["artifacts"]["skillhub"]["archive_sha256"],
            "workbuddy": first_report["artifacts"]["workbuddy"]["sha256"],
            "doubao": first_report["artifacts"]["doubao"]["archive_sha256"],
        }
        second = self.build()
        self.assertTrue((second / "release-report.json").exists())
        second_report = json.loads((second / "release.json").read_text())
        self.assertEqual(
            hashes["clawhub"], second_report["artifacts"]["clawhub"]["archive_sha256"]
        )
        self.assertEqual(
            hashes["skillhub"], second_report["artifacts"]["skillhub"]["archive_sha256"]
        )
        self.assertEqual(
            hashes["workbuddy"], second_report["artifacts"]["workbuddy"]["sha256"]
        )
        self.assertEqual(
            hashes["doubao"], second_report["artifacts"]["doubao"]["archive_sha256"]
        )

        clawhub = second / second_report["artifacts"]["clawhub"]["directory"]
        (clawhub / "SKILL.md").write_text("tampered\n")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            verification.verify(second)

    def test_frontmatter_updates_are_scoped_to_yaml(self) -> None:
        updated = skill_metadata.update_skill_frontmatter(
            self.source_skill_text,
            {
                "slug": "ai-shifu-course-creator",
                "displayName": "ai-shifu-course-creator",
            },
            "fixture",
        )

        _, source_body = skill_metadata.split_skill_document(
            self.source_skill_text, "source"
        )
        frontmatter, updated_body = skill_metadata.split_skill_document(
            updated, "updated"
        )
        self.assertEqual(updated_body, source_body)
        self.assertEqual(frontmatter.count("slug: ai-shifu-course-creator"), 1)
        self.assertIn("slug: body-example", updated_body)

    def test_nested_version_updates_preserve_metadata_location(self) -> None:
        updated = skill_metadata.update_skill_frontmatter(
            self.source_skill_text,
            {"version": "1.2.4", "version_management": "plugin"},
            "fixture",
        )
        frontmatter, body = skill_metadata.split_skill_document(updated, "fixture")
        self.assertIn(
            "metadata:\n  version: 1.2.4\n  version_management: plugin", frontmatter
        )
        self.assertNotIn("\nversion: 1.2.4", frontmatter)
        self.assertEqual(
            body,
            skill_metadata.split_skill_document(self.source_skill_text, "source")[1],
        )

    def test_verify_rejects_channel_body_drift_even_with_updated_hashes(self) -> None:
        release_dir = self.build()
        report_path = release_dir / "release.json"
        report = json.loads(report_path.read_text())
        skillhub = report["artifacts"]["skillhub"]
        skillhub_dir = release_dir / skillhub["directory"]
        skill_file = skillhub_dir / "SKILL.md"
        skill_file.write_text(
            skill_file.read_text().replace("# Fixture Skill", "# Changed Body")
        )
        skillhub_zip = release_dir / skillhub["archive"]
        artifacts.write_zip(skillhub_dir, skillhub_zip, skillhub["archive_root"])
        skillhub["tree_sha256"] = artifacts.tree_hash(skillhub_dir)
        skillhub["archive_sha256"] = artifacts.file_hash(skillhub_zip)
        hashes = [
            digest
            for channel in artifacts.CHANNEL_ORDER
            for digest in artifacts.artifact_hashes(report["artifacts"][channel])
        ]
        report["release_sha256"] = artifacts.release_hash(hashes)
        report_path.write_text(json.dumps(report))

        with self.assertRaisesRegex(ValueError, "skillhub directory content mismatch"):
            verification.verify(release_dir)

    def test_verify_requires_channel_specific_schema(self) -> None:
        release_dir = self.build()
        report_path = release_dir / "release.json"
        report = json.loads(report_path.read_text())
        report["schema_version"] = 5
        report_path.write_text(json.dumps(report))

        with self.assertRaisesRegex(ValueError, "rebuild with schema 6"):
            verification.verify(release_dir)

    def test_doubao_profile_tampering_is_rejected(self) -> None:
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        root = release_dir / report["artifacts"]["doubao"]["directory"]
        profile = doubao_channel.load_profile(
            Path(__file__).resolve().parents[1] / "channels/doubao/profile.json"
        )
        source_frontmatter = self.source_frontmatter(report)
        (root / "plugin.json").write_text("{}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "plugin version|plugin.json differs"):
            doubao_channel.validate_package(root, profile, source_frontmatter)

    def test_doubao_rejects_local_paths(self) -> None:
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        root = release_dir / report["artifacts"]["doubao"]["directory"]
        profile = doubao_channel.load_profile(
            Path(__file__).resolve().parents[1] / "channels/doubao/profile.json"
        )
        source_frontmatter = self.source_frontmatter(report)
        identity = root / "skills/ai-shifu-course-creator/references/guide.md"
        identity.write_text(
            identity.read_text(encoding="utf-8")
            + "\n读取 /Users/example/private/file.md\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "local path or private address"):
            doubao_channel.validate_package(root, profile, source_frontmatter)

    def test_verify_rejects_doubao_description_drift_with_updated_hashes(self) -> None:
        release_dir = self.build()
        report = json.loads((release_dir / "release.json").read_text())
        root = release_dir / report["artifacts"]["doubao"]["directory"]
        skill_file = root / "skills/ai-shifu-course-creator/SKILL.md"
        skill_file.write_text(
            skill_file.read_text().replace(
                "description: Test fixture.", "description: Channel rewrite."
            )
        )
        self.refresh_doubao_hashes(release_dir, report)

        with self.assertRaisesRegex(ValueError, "frontmatter mismatch.*description"):
            verification.verify(release_dir)

    def test_verify_rejects_doubao_source_file_drift_with_updated_hashes(self) -> None:
        for mutation in ("change", "extra"):
            with self.subTest(mutation=mutation):
                self.output = self.root / f"dist-{mutation}"
                release_dir = self.build()
                report = json.loads((release_dir / "release.json").read_text())
                root = release_dir / report["artifacts"]["doubao"]["directory"]
                report_root = root / "skills/ai-shifu-learning-report"
                if mutation == "change":
                    (report_root / "references/guide.md").write_text("changed\n")
                else:
                    (report_root / "references/extra.md").write_text("extra\n")
                self.refresh_doubao_hashes(release_dir, report)

                with self.assertRaisesRegex(
                    ValueError, "source file (set )?mismatch|source file differs"
                ):
                    verification.verify(release_dir)


if __name__ == "__main__":
    unittest.main()
