"""Regression checks for the local MCP course workspace."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/ai-shifu-course-creator/scripts/course_workspace.py"
)
SPEC = importlib.util.spec_from_file_location("course_workspace", SCRIPT)
assert SPEC and SPEC.loader
WORKSPACE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WORKSPACE)


class CourseWorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.snapshot = {
            "site": "https://example.test",
            "account": "author",
            "shifu_bid": "course",
            "course": {"revision": 1},
            "detail": {"name": "Example", "description": "Draft"},
            "outlines": [
                {
                    "bid": "chapter",
                    "name": "Chapter",
                    "children": [
                        {"bid": "lesson", "name": "Lesson"},
                    ],
                },
            ],
            "lessons": {"lesson": {"revision": 1, "content": "First draft"}},
        }
        self.manifest_path = self.root / ".shifu-sync.json"
        self.lesson = self.root / "lessons/lesson-01.md"

    def test_build_uses_explicit_lesson_filename(self):
        self.lesson.parent.mkdir()
        (self.lesson.parent / "intro.md").write_text("Lesson body", encoding="utf-8")
        (self.root / "structure.json").write_text(
            json.dumps(
                {
                    "chapters": [
                        {
                            "title": "Chapter",
                            "lessons": [
                                {"file": "intro.md", "title": "Intro"},
                            ],
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        payload = self.root / "import.json"
        WORKSPACE._build_import_json(str(self.root), output_path=str(payload))
        self.assertEqual(
            json.loads(payload.read_text())["outline_items"][1]["content"],
            "Lesson body",
        )

    def test_build_without_any_resolved_lessons_preserves_previous_output(self):
        self.lesson.parent.mkdir()
        payload = self.root / "shifu-import.json"
        payload.write_bytes(b'{"previous": true}')
        for lessons in ([], [{"file": "missing.md"}]):
            with self.subTest(lessons=lessons):
                chapter = {"title": "Chapter", "lessons": lessons}
                (self.root / "structure.json").write_text(
                    json.dumps({"chapters": [chapter]}), encoding="utf-8"
                )
                with self.assertRaises(SystemExit) as error:
                    WORKSPACE._build_import_json(str(self.root))
                self.assertEqual(error.exception.code, 1)
                self.assertEqual(payload.read_bytes(), b'{"previous": true}')

    def test_pull_keeps_non_utf8_lesson_bytes_in_backup(self):
        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        local_bytes = b"local edit \xff"
        self.lesson.write_bytes(local_bytes)
        self.snapshot["lessons"]["lesson"] = {"revision": 2, "content": "Second draft"}
        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        (backup,) = self.lesson.parent.glob("lesson-01.md.local-*.bak")
        self.assertEqual(backup.read_bytes(), local_bytes)
        self.assertEqual(self.lesson.read_text(), "Second draft")
        status = WORKSPACE.apply_remote_snapshot(
            self.root, self.snapshot, status_only=True
        )
        self.assertFalse(any(status.values()))

    def test_backup_failure_preserves_lesson_and_manifest(self):
        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        self.lesson.write_text("Unpushed edit", encoding="utf-8")
        manifest = self.manifest_path.read_bytes()
        create_temporary = WORKSPACE.NamedTemporaryFile

        def create_file(*args, **kwargs):
            if kwargs.get("suffix") == ".bak":
                raise OSError("Backup unavailable")
            return create_temporary(*args, **kwargs)

        self.snapshot["lessons"]["lesson"] = {"revision": 2, "content": "Second draft"}
        with patch.object(WORKSPACE, "NamedTemporaryFile", side_effect=create_file):
            with self.assertRaisesRegex(OSError, "Backup unavailable"):
                WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        self.assertEqual(self.lesson.read_text(), "Unpushed edit")
        self.assertEqual(self.manifest_path.read_bytes(), manifest)

    def test_fixed_temporary_name_is_left_alone(self):
        unrelated = self.root / "course-description.md.tmp"
        unrelated.write_text("Other local data", encoding="utf-8")
        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        self.assertEqual(unrelated.read_text(), "Other local data")
        self.assertEqual((self.root / "course-description.md").read_text(), "Draft")

    def test_pull_backs_up_authored_structure_before_refresh(self):
        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        structure = self.root / "structure.json"
        authored = structure.read_bytes().replace(b'"Chapter"', b'"Local chapter"')
        structure.write_bytes(authored)
        self.snapshot["outlines"][0]["name"] = "Cloud chapter"

        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        (backup,) = self.root.glob("structure.json.local-*.bak")
        self.assertEqual(backup.read_bytes(), authored)
        self.assertEqual(
            json.loads(structure.read_bytes())["chapters"][0]["title"], "Cloud chapter"
        )

    def test_structure_backup_failure_preserves_active_workspace(self):
        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        structure = self.root / "structure.json"
        authored = structure.read_bytes().replace(b'"Chapter"', b'"Local chapter"')
        structure.write_bytes(authored)
        current = {
            file: file.read_bytes()
            for file in (self.lesson, self.manifest_path, structure)
        }
        create_temporary = WORKSPACE.NamedTemporaryFile

        def create_file(*args, **kwargs):
            if kwargs.get("prefix", "").startswith("structure.json.local-"):
                raise OSError("Structure backup unavailable")
            return create_temporary(*args, **kwargs)

        self.snapshot["lessons"]["lesson"] = {"revision": 2, "content": "Second draft"}
        with patch.object(WORKSPACE, "NamedTemporaryFile", side_effect=create_file):
            with self.assertRaisesRegex(OSError, "Structure backup unavailable"):
                WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        for file, content in current.items():
            self.assertEqual(file.read_bytes(), content)

    def test_pull_preserves_line_endings_and_readme_body(self):
        readme = self.root / "README.md"
        body = b"Local notes  \r\n\r\n"
        readme.write_bytes(b"# Previous title\r\n" + body)
        cloud_text = "First line  \r\nSecond line\r\n"
        self.snapshot["lessons"]["lesson"]["content"] = cloud_text

        WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        self.assertEqual(readme.read_bytes(), b"# Example\n" + body)
        (backup,) = self.root.glob("README.md.local-*.bak")
        self.assertEqual(backup.read_bytes(), b"# Previous title\r\n" + body)
        self.assertEqual(self.lesson.read_bytes(), cloud_text.encode())
        status = WORKSPACE.apply_remote_snapshot(
            self.root, self.snapshot, status_only=True
        )
        self.assertFalse(status["local_edits"])

    def test_malformed_manifest_stops_pull_force_and_status_before_writes(self):
        valid = WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        self.snapshot["lessons"]["lesson"] = {"revision": 2, "content": "Cloud edit"}
        for invalid in (
            None,
            [],
            {"base_url": valid["base_url"], "shifu_bid": valid["shifu_bid"]},
            {**valid, "base_url": None},
            {**valid, "course": []},
            {**valid, "lessons": {}},
            {**valid, "lessons": [None]},
            {**valid, "lessons": [{}]},
        ):
            original = json.dumps(invalid).encode()
            self.manifest_path.write_bytes(original)
            for options in ({}, {"force": True}, {"status_only": True}):
                with self.subTest(manifest=invalid, options=options):
                    with self.assertRaises(ValueError):
                        WORKSPACE.apply_remote_snapshot(
                            self.root, self.snapshot, **options
                        )
                    self.assertEqual(self.manifest_path.read_bytes(), original)
                    self.assertEqual(self.lesson.read_text(), "First draft")
                    self.assertFalse(list(self.root.rglob("*.bak")))

    def test_invalid_manifest_binding_stops_pull_and_status(self):
        manifest = WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        manifest["lessons"][1]["file"] = "README.md"
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        before = self.manifest_path.read_bytes()
        self.snapshot["detail"]["name"] = "Different title"
        for status_only in (False, True):
            with self.subTest(status_only=status_only):
                with self.assertRaisesRegex(ValueError, "Invalid manifest file path"):
                    WORKSPACE.apply_remote_snapshot(
                        self.root, self.snapshot, status_only=status_only
                    )
        self.assertEqual(self.manifest_path.read_bytes(), before)
        self.assertEqual((self.root / "README.md").read_text(), "# Example\n")

    def test_top_level_content_is_rejected_before_writing_workspace(self):
        self.snapshot["lessons"]["chapter"] = {"revision": 1, "content": "Chapter body"}
        with self.assertRaisesRegex(ValueError, "course export JSON"):
            WORKSPACE.apply_remote_snapshot(self.root, self.snapshot)
        self.assertEqual(list(self.root.iterdir()), [])
