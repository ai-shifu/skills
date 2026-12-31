from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from ai_shifu_release import TOOL_ROOT, cli
from support import ReleaseFixture

REPOSITORY_ROOT = TOOL_ROOT.parents[1]
COMMANDS = (
    "build",
    "build-workbuddy",
    "bump",
    "verify",
    "mcp-preview",
    "check",
    "publish",
    "manual-plan",
    "record-manual",
    "record-channel",
    "github-release",
    "notes",
    "submit-channel",
)


class ReleaseEntrypointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = ReleaseFixture()
        cls.fixture.setUp()
        cls.addClassCleanup(cls.fixture.tearDown)
        cls.commit = cls.fixture.git("rev-parse", "main")
        cls.release_dir = cls.fixture.build(source_ref=cls.commit)

    def invoke(
        self, cwd: Path, *arguments: str, tool_root: Path = TOOL_ROOT, **options
    ) -> subprocess.CompletedProcess[str]:
        cwd = cwd.resolve()
        entrypoint = os.path.relpath(tool_root / "scripts/release.py", cwd)
        return subprocess.run(
            [sys.executable, entrypoint, *arguments],
            cwd=cwd,
            capture_output=True,
            text=True,
            **options,
        )

    def test_workbuddy_only_release_preserves_skill_version_and_production_url(self):
        import zipfile

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = self.invoke(
                root,
                "build-workbuddy",
                "--source-repo-url",
                str(self.fixture.source_repo),
                "--source-ref",
                self.commit,
                "--expert-version",
                "3.2.1",
                "--output",
                str(root / "dist"),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            release = Path(result.stdout.strip())
            report = json.loads((release / "workbuddy-release.json").read_text())
            self.assertEqual(report["source"]["commit"], self.commit)
            self.assertEqual(report["skill"]["version"], "1.2.3")
            self.assertEqual(report["expert_version"], "3.2.1")
            self.assertEqual(
                sorted(p.name for p in (release / "artifacts").iterdir()), ["workbuddy"]
            )
            artifact = report["artifact"]
            with zipfile.ZipFile(release / artifact["archive"]) as zip_file:
                prefix = "workbuddy-ai-shifu-3.2.1/"
                manifest = json.loads(
                    zip_file.read(prefix + ".codebuddy-plugin/plugin.json")
                )
                self.assertEqual(manifest["name"], "ai-shifu")
                self.assertEqual(manifest["version"], "3.2.1")
                connections = json.loads(zip_file.read(prefix + ".mcp.json"))[
                    "mcpServers"
                ]
                self.assertEqual(
                    connections["ai-shifu"]["url"], "https://app.ai-shifu.cn/api/mcp"
                )
                self.assertIn(
                    prefix
                    + "skills/ai-shifu-course-creator/scripts/course_workspace.py",
                    zip_file.namelist(),
                )
                self.assertNotIn(
                    prefix + "overrides/course_workspace.py", zip_file.namelist()
                )
                skill_root = prefix + "skills/ai-shifu-course-creator/"
                self.assertNotIn(
                    skill_root + "scripts/shifu-cli.py", zip_file.namelist()
                )
                packaged = zip_file.read(skill_root + "SKILL.md").decode()
                self.assertEqual(
                    packaged.split("\n---\n", 1)[1],
                    self.fixture.source_skill_text.split("\n---\n", 1)[1],
                )
                guide = zip_file.read(skill_root + "references/platform-access.md")
                self.assertEqual(
                    guide,
                    (
                        self.fixture.workbuddy_config.parents[1] / "platform-access.md"
                    ).read_bytes(),
                )
                self.assertEqual(
                    hashlib.sha256(guide).hexdigest(),
                    artifact["platform_access_sha256"],
                )
                self.assertNotIn(prefix + "platform-access.md", zip_file.namelist())
                for file in (
                    "references/mcp-reference.md",
                    "scripts/requirements.txt",
                ):
                    self.assertEqual(
                        zip_file.read(skill_root + file),
                        (self.fixture.skill / file).read_bytes(),
                    )

            archive = root / "preview.zip"
            endpoint = "https://staging.example/api/mcp"
            result = self.invoke(
                root,
                "mcp-preview",
                str(release),
                "--endpoint",
                endpoint,
                "--output",
                str(archive),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            with zipfile.ZipFile(archive) as zip_file:
                config = json.loads(zip_file.read(prefix + ".mcp.json"))
                self.assertEqual(config["mcpServers"]["ai-shifu"]["url"], endpoint)
            self.assertEqual(
                hashlib.sha256(
                    (release / artifact["archive"]).read_bytes()
                ).hexdigest(),
                artifact["sha256"],
            )

    def test_workbuddy_only_release_rejects_an_unmerged_commit(self):
        unmerged = self.fixture.git("rev-parse", "feature/newer-version")
        with tempfile.TemporaryDirectory() as temp:
            result = self.invoke(
                Path(temp),
                "build-workbuddy",
                "--source-repo-url",
                str(self.fixture.source_repo),
                "--source-ref",
                unmerged,
                "--expert-version",
                "3.2.1",
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be merged into main", result.stderr)

    def test_all_commands_show_help_from_any_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            for cwd in (REPOSITORY_ROOT, TOOL_ROOT, Path(temporary).resolve()):
                with self.subTest(cwd=cwd, command="root"):
                    help_output = self.invoke(cwd, "--help", check=True)
                    for command in COMMANDS:
                        self.assertIn(command, help_output.stdout)
                for command in COMMANDS:
                    with self.subTest(cwd=cwd, command=command):
                        result = self.invoke(cwd, command, "--help", check=True)
                        self.assertIn(f"release.py {command}", result.stdout)

    def test_retired_commands_are_rejected(self) -> None:
        for command in ("download", "activate-manifest"):
            with self.subTest(command=command):
                result = self.invoke(TOOL_ROOT, command, "--help")
                self.assertEqual(result.returncode, 2)
                self.assertIn("invalid choice", result.stderr)

    def test_verify_and_manual_plan_work_from_any_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            for cwd in (REPOSITORY_ROOT, TOOL_ROOT, Path(temporary).resolve()):
                with self.subTest(cwd=cwd):
                    verified = self.invoke(
                        cwd, "verify", str(self.release_dir), check=True
                    )
                    self.assertEqual(verified.stdout.strip(), "release verified")
                    # The candidate points at a local fixture repository, never GitHub.
                    planned = self.invoke(
                        cwd,
                        "manual-plan",
                        str(self.release_dir),
                        "--target",
                        "all",
                        check=True,
                    )
                    plan = json.loads(planned.stdout)
                    self.assertEqual(set(plan), {"workbuddy", "doubao"})
                    self.assertEqual(plan["doubao"]["transport"], "mcp-oauth")
                    self.assertEqual(
                        plan["doubao"]["mcp_url"], "https://app.ai-shifu.cn/api/mcp"
                    )
                    self.assertIn(
                        "doubao_oauth_and_get_connection",
                        plan["doubao"]["runtime_tests"]["required_checks"],
                    )
                    for target in plan.values():
                        self.assertEqual(target["status"], "pending_manual")
                        self.assertTrue(Path(target["upload_path"]).is_file())
                    self.assertEqual(
                        len(
                            plan["doubao"]["runtime_tests"]["recommended_instructions"]
                        ),
                        3,
                    )

    def test_build_entrypoint_accepts_local_pr_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            for index, cwd in enumerate((REPOSITORY_ROOT, TOOL_ROOT, root)):
                with self.subTest(cwd=cwd):
                    output = root / f"output-{index}"
                    result = self.invoke(
                        cwd,
                        "build",
                        "--source-repo-url",
                        str(self.fixture.source_repo),
                        "--source-ref",
                        self.commit,
                        "--expected-version",
                        "1.2.3",
                        "--output",
                        str(output),
                        check=True,
                    )
                    release_dir = Path(result.stdout.strip())
                    self.assertEqual(release_dir.parent, output)
                    report = json.loads((release_dir / "release.json").read_text())
                    self.assertEqual(report["source"]["commit"], self.commit)
                    self.assertEqual(
                        set(report["artifacts"]),
                        {
                            "clawhub",
                            "skillhub",
                            "workbuddy",
                            "doubao",
                        },
                    )
                    self.invoke(cwd, "verify", str(release_dir), check=True)

    def test_standalone_copy_builds_without_git_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            standalone = root / "standalone-tool"
            shutil.copytree(
                TOOL_ROOT,
                standalone,
                symlinks=True,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "dist", "tests"),
            )
            # This runtime copy is not the source of the candidate's configuration.
            (standalone / "release.toml").write_text("malformed runtime config [")
            cwd = root / "caller"
            cwd.mkdir()
            result = self.invoke(
                cwd,
                "build",
                "--source-repo-url",
                str(self.fixture.source_repo),
                "--source-ref",
                self.commit,
                "--expected-version",
                "1.2.3",
                "--output",
                "candidate",
                tool_root=standalone,
                check=True,
            )
            release_dir = Path(result.stdout.strip())
            self.assertEqual(release_dir.parent, cwd / "candidate")
            report = json.loads((release_dir / "release.json").read_text())
            self.assertEqual(
                report["builder"], {"repository": None, "commit": None, "dirty": None}
            )
            original = json.loads((self.release_dir / "release.json").read_text())
            self.assertEqual(report["release_sha256"], original["release_sha256"])
            self.assertEqual(report["artifacts"], original["artifacts"])
            verified = self.invoke(
                cwd, "verify", str(release_dir), tool_root=standalone, check=True
            )
            self.assertEqual(verified.stdout.strip(), "release verified")

    def test_github_release_prepares_six_assets_without_publication(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            commands = root / "bin"
            commands.mkdir()
            marker = root / "unexpected-github-call"
            gh = commands / "gh"
            gh.write_text(
                f"#!{sys.executable}\n"
                "from pathlib import Path\n"
                f"Path({str(marker)!r}).write_text('called')\n"
                "raise SystemExit(1)\n",
                encoding="utf-8",
            )
            gh.chmod(0o755)
            env = dict(os.environ, PATH=f"{commands}{os.pathsep}{os.environ['PATH']}")
            result = self.invoke(
                root,
                "github-release",
                str(self.release_dir),
                "--tag",
                "v1.2.3",
                "--commit",
                self.commit,
                "--prepare-only",
                "--output",
                "attachments",
                env=env,
                check=True,
            )
            assets = [Path(line) for line in result.stdout.splitlines()]
            self.assertEqual(len(assets), 6)
            self.assertEqual(sum(path.suffix == ".zip" for path in assets), 4)
            self.assertTrue(all(path.parent == root / "attachments" for path in assets))
            self.assertEqual(
                (root / "attachments/release.json").read_bytes(),
                (self.release_dir / "release.json").read_bytes(),
            )
            checksums = (root / "attachments/SHA256SUMS").read_text().splitlines()
            self.assertEqual(len(checksums), 5)
            for path in assets:
                if path.name != "SHA256SUMS":
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    self.assertIn(f"{digest}  {path.name}", checksums)
            self.assertFalse(marker.exists())
            snapshot = json.loads(
                (root / "attachments/notes/release-notes.json").read_text()
            )
            self.assertEqual(snapshot["head_sha"], self.commit)
            self.assertTrue((root / "attachments/notes/release-notes.md").is_file())

    def test_notes_is_read_only_and_uses_candidate_source_from_another_directory(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            result = self.invoke(
                root, "notes", str(self.release_dir), "--output", "notes", check=True
            )
            snapshot = json.loads((root / "notes/release-notes.json").read_text())
            self.assertEqual(
                snapshot["source_repository"], str(self.fixture.source_repo)
            )
            self.assertEqual(snapshot["head_sha"], self.commit)
            self.assertEqual(
                (root / "notes/release-notes.md").read_text().strip(),
                result.stdout.strip(),
            )
            self.assertFalse((self.release_dir / "release-report.json").exists())

    def test_preview_cannot_enter_formal_publication(self) -> None:
        result = self.invoke(
            TOOL_ROOT,
            "github-release",
            str(self.release_dir),
            "--tag",
            "v1.2.3",
            "--commit",
            self.commit,
            "--preview",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--preview requires", result.stderr)

    def test_unmerged_preview_cannot_create_a_draft_release(self) -> None:
        result = self.invoke(
            TOOL_ROOT,
            "github-release",
            str(self.release_dir),
            "--tag",
            "v1.2.3",
            "--commit",
            self.commit,
            "--draft-preview-tag",
            f"preview-v1.2.3-{self.commit}-123-1",
            "--preview",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--preview requires --prepare-only", result.stderr)

    def test_formal_draft_mode_rejects_other_preparation_modes(self) -> None:
        for incompatible in (
            ["--prepare-only"],
            ["--draft-preview-tag", f"preview-v1.2.3-{self.commit}-123-1"],
        ):
            with self.subTest(incompatible=incompatible):
                result = self.invoke(
                    TOOL_ROOT,
                    "github-release",
                    str(self.release_dir),
                    "--tag",
                    "v1.2.3",
                    "--commit",
                    self.commit,
                    "--draft-only",
                    *incompatible,
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("--draft-only cannot be combined", result.stderr)

    def test_formal_draft_mode_uses_merged_notes_and_returns_actual_draft_url(
        self,
    ) -> None:
        assets = [self.release_dir / "release.json"]
        notes = "Formal release notes"
        draft_url = "https://github.com/example/skills/releases/untagged-fixture"
        output = io.StringIO()
        with (
            patch.dict(os.environ, {"GITHUB_REPOSITORY": "example/skills"}),
            patch.object(
                cli.github_releases, "prepare_assets", return_value=(assets, notes)
            ) as prepare,
            patch.object(
                cli.github_releases, "publish", return_value=draft_url
            ) as publish,
            redirect_stdout(output),
        ):
            cli.main(
                [
                    "github-release",
                    str(self.release_dir),
                    "--tag",
                    "v1.2.3",
                    "--commit",
                    self.commit,
                    "--github-repo",
                    "example/skills",
                    "--draft-only",
                ]
            )
        self.assertFalse(prepare.call_args.kwargs["preview"])
        self.assertFalse(prepare.call_args.kwargs["draft_preview"])
        publish.assert_called_once_with(
            "v1.2.3",
            self.commit,
            assets,
            notes,
            draft_only=True,
            draft_preview=False,
            version_tag="v1.2.3",
            refresh_notes=False,
        )
        self.assertEqual(output.getvalue().strip(), draft_url)

    def test_formal_publication_requires_verified_github_identity(self) -> None:
        result = self.invoke(
            TOOL_ROOT,
            "github-release",
            str(self.release_dir),
            "--tag",
            "v1.2.3",
            "--commit",
            self.commit,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("requires --github-repo", result.stderr)

    def test_prepare_only_supports_a_separate_notes_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            result = self.invoke(
                root,
                "github-release",
                str(self.release_dir),
                "--tag",
                "v1.2.3",
                "--commit",
                self.commit,
                "--prepare-only",
                "--output",
                "assets",
                "--notes-output",
                str(root / "notes"),
                check=True,
            )
            self.assertEqual(len(result.stdout.splitlines()), 6)
            self.assertTrue((root / "notes/release-notes.md").is_file())
            self.assertFalse((root / "assets/notes").exists())

    def test_submit_channel_preserves_result_file_and_exit_status(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for status in (
                "submitted",
                "pending_review",
                "already_verified",
                "failed",
                "needs_review",
            ):
                with self.subTest(status=status):
                    output = root / status
                    output.mkdir()
                    result = {
                        "target": "skillhub",
                        "tag": "v1.2.3",
                        "version": "1.2.3",
                        "source_commit": self.commit,
                        "status": status,
                        "archive_sha256": "fixture-hash",
                    }
                    stdout = io.StringIO()
                    with (
                        patch.dict(os.environ, {}, clear=True),
                        patch.object(
                            cli.channel_submission, "publish", return_value=result
                        ) as submit,
                        redirect_stdout(stdout),
                    ):
                        arguments = [
                            "submit-channel",
                            "--tag",
                            "v1.2.3",
                            "--repo",
                            "ai-shifu/skills",
                            "--target",
                            "skillhub",
                            "--output",
                            str(output),
                            "--execute",
                        ]
                        if status in {"failed", "needs_review"}:
                            with self.assertRaises(SystemExit) as stopped:
                                cli.main(arguments)
                            self.assertEqual(stopped.exception.code, 1)
                        else:
                            cli.main(arguments)
                    submit.assert_called_once_with(
                        "v1.2.3",
                        "ai-shifu/skills",
                        "skillhub",
                        output,
                        execute=True,
                    )
                    self.assertEqual(json.loads(stdout.getvalue()), result)
                    self.assertEqual(
                        json.loads((output / "platform-result.json").read_text()),
                        result,
                    )

    def test_channel_wrappers_resolve_entrypoint_and_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temporary_root = Path(temporary)
            interpreter = temporary_root / "python3"
            interpreter.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\n"
                "print(json.dumps(sys.argv[1:]))\n",
                encoding="utf-8",
            )
            interpreter.chmod(0o755)
            env = dict(os.environ, PATH=f"{temporary}{os.pathsep}{os.environ['PATH']}")
            env.pop("DIST_DIR", None)
            for cwd in (REPOSITORY_ROOT, TOOL_ROOT):
                for wrapper in ("workbuddy/build-zip.sh",):
                    for output in (None, str(temporary_root / "custom-output")):
                        with self.subTest(cwd=cwd, wrapper=wrapper, output=output):
                            invocation_env = dict(env)
                            if output is not None:
                                invocation_env["DIST_DIR"] = output
                            result = subprocess.run(
                                [str(TOOL_ROOT / "channels" / wrapper)],
                                cwd=cwd,
                                env=invocation_env,
                                check=True,
                                capture_output=True,
                                text=True,
                            )
                            self.assertEqual(
                                json.loads(result.stdout),
                                [
                                    str(TOOL_ROOT / "scripts/release.py"),
                                    "build",
                                    "--output",
                                    output or str(TOOL_ROOT / "dist"),
                                ],
                            )
