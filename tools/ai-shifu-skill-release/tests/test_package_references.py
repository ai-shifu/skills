"""Regression coverage for links that break only after selecting channel files."""

import unittest

from ai_shifu_release.references import validate_references
from support import ReleaseFixture

CREATOR = "skills/ai-shifu-course-creator/"
REPORT = "skills/ai-shifu-learning-report/"
ACCESS = CREATOR + "references/platform-access.md"


class ReferenceTests(unittest.TestCase):
    def test_rejected_guide_reports_both_missing_files(self):
        files = {
            ACCESS: b"Read `cli/cli-reference.md` and `authentication.md`.",
        }
        with self.assertRaises(ValueError) as caught:
            validate_references("workbuddy", files)
        message = str(caught.exception)
        for part in ("workbuddy", ACCESS, "cli/cli-reference.md", "authentication.md"):
            self.assertIn(part, message)
        validate_references("workbuddy", files, legacy_workbuddy=True)
        with self.assertRaisesRegex(ValueError, "authentication.md"):
            validate_references("doubao", files)
        files[CREATOR + "references/another.md"] = b"Use `authentication.md`."
        with self.assertRaisesRegex(ValueError, "another.md"):
            validate_references("workbuddy", files, legacy_workbuddy=True)

    def test_setext_headings_share_anchors_with_atx_headings(self):
        files = {
            "SKILL.md": b"""---
name: creator
---
[Section](#section) [Again](#section-1) [Next](#next-part)

Section
-------

# Section

Next
part
====
""",
        }
        validate_references("clawhub", files, standalone="creator")
        files["SKILL.md"] += b"\n[Not a heading](#name-creator)"
        with self.assertRaisesRegex(ValueError, "missing heading"):
            validate_references("clawhub", files, standalone="creator")

    def test_multiline_code_spans_hide_examples_but_not_following_links(self):
        files = {
            "SKILL.md": b"Example: `line\n[Old](missing.md)` and ``a ` span\n[Sample](sample.md)``",
        }
        validate_references("skillhub", files, standalone="creator")
        files["SKILL.md"] += b"\n[Real](gone.md)"
        with self.assertRaisesRegex(ValueError, "gone.md"):
            validate_references("skillhub", files, standalone="creator")
        files["SKILL.md"] = b"Unclosed `span\n\n[Real](gone.md)\n`"
        with self.assertRaisesRegex(ValueError, "gone.md"):
            validate_references("skillhub", files, standalone="creator")

    def test_reference_definition_accepts_a_following_destination_line(self):
        files = {"SKILL.md": b"[Guide][g]\n[g]:\n  references/guide.md"}
        with self.assertRaisesRegex(ValueError, "references/guide.md"):
            validate_references("clawhub", files, standalone="creator")
        files["references/guide.md"] = b"# Guide"
        validate_references("clawhub", files, standalone="creator")

    def test_balanced_and_escaped_parentheses_do_not_truncate_destinations(self):
        files = {
            "SKILL.md": (
                rb"[Guide](references/my(guide).md)[More](references/a(b(c)).md) "
                rb"[Other](references/my\(guide\).md#topic) [File](<my (file).md>)"
            ),
            "references/my(guide).md": b"# Topic",
            "references/a(b(c)).md": b"# More",
            "my (file).md": b"# File",
        }
        validate_references("skillhub", files, standalone="creator")
        del files["references/my(guide).md"]
        with self.assertRaisesRegex(ValueError, r"my\(guide\)\.md"):
            validate_references("skillhub", files, standalone="creator")

    def test_links_headings_and_examples(self):
        files = {
            "SKILL.md": b"""# Local
[Jump](#local) [`title.md`](references/guide.md#details-1)
[Site](https://example.org/docs) [Other][other]
[other]: references/guide.md#details
`[Inline](missing.md)` <!-- [Old](missing.md) -->
````markdown
[Sample](missing.md)
```
`missing.md`
````
~~~text
`references/old.md`
~~~
Write `course-prompt.md`, `course-description.md` and `assets/image-manifest.json`.
""",
            "references/guide.md": b"""## Details
## Details
See `../SKILL.md#local` and [local](../SKILL.md#local).
<!-- ## Hidden -->
```
## Example
```
""",
        }
        validate_references("skillhub", files, standalone="creator")
        for bad in (
            b"[Old](references/guide.md#hidden)",
            b"[Old](references/guide.md#example)",
            b"[Old](#unknown)",
            b"[Other](references/%2e%2e/../outside.md)",
            b"![Missing](assets/broken.png)",
            b"`references/guide.md#unknown`",
            b"`python3 scripts/shifu-cli.py list`",
            b"[Course](course-prompt.md)",
            b"[ref]: references/absent.md",
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "skillhub"):
                validate_references(
                    "skillhub", {**files, "SKILL.md": bad}, standalone="creator"
                )

    def test_report_uses_creator_references_not_its_own(self):
        files = {
            REPORT + "SKILL.md": b"Read `data-collection.md`.",
            REPORT
            + "references/data-collection.md": b"1. `SKILL.md`\n2. `references/platform-access.md`",
            REPORT + "references/platform-access.md": b"Unrelated guide.",
            CREATOR + "SKILL.md": b"# Creator",
            ACCESS: b"Use [tools](mcp-reference.md).",
            CREATOR + "references/mcp-reference.md": b"# Tools",
        }
        validate_references("workbuddy", files)
        del files[ACCESS]
        with self.assertRaisesRegex(ValueError, ACCESS):
            validate_references("workbuddy", files)
        files[ACCESS] = b"See [other](../../ai-shifu-learning-report/SKILL.md)"
        with self.assertRaisesRegex(ValueError, "outside skill"):
            validate_references("workbuddy", files)


class ArchiveReferenceTests(ReleaseFixture, unittest.TestCase):
    def commit_reference(self, file, text):
        file.write_text(text)
        self.git("add", str(file.relative_to(self.source_repo)))
        self.git("commit", "-m", "add a reference")

    def test_workbuddy_rejects_reference_to_removed_file_outside_access_guide(self):
        # Both standalone archives have this file. The expert deliberately omits it.
        self.commit_reference(
            self.skill / "references/guide.md", "See `authentication.md`."
        )
        with self.assertRaisesRegex(
            ValueError, r"(?s)workbuddy.*guide\.md -> authentication\.md"
        ):
            self.build()

    def test_doubao_checks_nested_companion_guidance(self):
        self.commit_reference(
            self.advisor_skill / "references/guide.md", "[Details](missing.md)"
        )
        with self.assertRaisesRegex(
            ValueError, r"(?s)doubao.*course-direction-advisor.*missing\.md"
        ):
            self.build()

    def test_standalone_checks_links_after_export(self):
        self.commit_reference(
            self.skill / "references/guide.md", "[Internal](../design/internal.md)"
        )
        with self.assertRaisesRegex(ValueError, r"(?s)clawhub.*internal\.md"):
            self.build()

    def test_workbuddy_access_guide_checks_its_own_anchor(self):
        self.commit_reference(
            self.workbuddy_config.parents[1] / "platform-access.md",
            "Use `transport: mcp` and [tools](mcp-reference.md). [Other](mcp-reference.md#missing)",
        )
        with self.assertRaisesRegex(
            ValueError, r"(?s)workbuddy.*platform-access.md.*missing heading"
        ):
            self.build()

    def test_report_dependency_checked_after_package_selection(self):
        self.commit_reference(
            self.report_skill / "references/data-collection.md",
            "Read `references/cli/cli-reference.md` in the creator.",
        )
        with self.assertRaisesRegex(
            ValueError, r"(?s)workbuddy.*ai-shifu-learning-report.*cli-reference\.md"
        ):
            self.build()
