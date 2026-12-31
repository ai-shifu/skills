"""Check local navigation against the files that actually ship in each archive."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from urllib.parse import unquote, urlsplit

from .markdown import heading_slugs, markdown_without_fenced_code_or_html_comments

# Match equal-length backtick runs within one paragraph, including soft line breaks.
INLINE = re.compile(r"(?<!`)(`+)(?!`)((?:[^\n]|\n(?![ \t]*\n))+?)(?<!`)\1(?!`)")
LINK_START = re.compile(
    r"(?:\]\(\s*|^ {0,3}\[[^\]\n]+\]:[ \t]*(?:\n[ \t]*)?)(?:<([^>\n]+)>)?",
    re.MULTILINE,
)
CODE_PATH = re.compile(
    r"[\w./-]+\.(?:md|py|json|html|txt|png|svg|ya?ml)"
    r"(?:#[\w-]+)?"
)
HELPER = re.compile(r"python3? (?:\{skillDir\}/)?(scripts/[\w./-]+\.py)(?:\s|$)")

# These are authored outputs in the course and topic-selection contracts.
# An explicit Markdown link or a qualified reference still has to resolve.
OUTPUT_NAMES = {
    "README.md",
    "course-description.md",
    "course-prompt.md",
    "assets/image-manifest.json",
    "topic-selection-report.md",
    "selection_report.md",
    "market_scan.md",
    "decision_brief.md",
}
REPORT_DATA = "skills/ai-shifu-learning-report/references/data-collection.md"
CREATOR_ROOT = "skills/ai-shifu-course-creator/"


def _destinations(prose: str) -> Iterator[str]:
    """Read angle-delimited paths or bare Markdown destinations with balanced parentheses."""
    for match in LINK_START.finditer(prose):
        if match[1]:
            yield re.sub(r"\\([()])", r"\1", match[1])
            continue
        depth = 0
        pos = match.end()
        value = []
        while pos < len(prose) and not prose[pos].isspace():
            char = prose[pos]
            if char == "\\" and pos + 1 < len(prose) and prose[pos + 1] in "()\\":
                pos += 1
                char = prose[pos]
            elif char == "(":
                depth += 1
            elif char == ")":
                if not depth:
                    break
                depth -= 1
            value.append(char)
            pos += 1
        if value and not depth:
            yield "".join(value)


def _targets(prose: str) -> Iterator[tuple[str, bool]]:
    """Yield explicit Markdown destinations and backticked navigation separately."""
    for target in _destinations(INLINE.sub("", prose)):
        yield target, False
    for match in INLINE.finditer(prose):
        # A link label can quote a filename that is only descriptive.
        if (
            prose.startswith("](", match.end())
            and match.start()
            and prose[match.start() - 1] == "["
        ):
            continue
        path = match[2].replace("\n", " ").strip()
        if command := HELPER.match(path):
            yield command[1], True
        elif (
            CODE_PATH.fullmatch(path)
            and path not in OUTPUT_NAMES
            and (
                "/" in path
                or path.partition("#")[0].endswith((".md", ".py", ".schema.json"))
            )
        ):
            yield path, True


def _resolve(path: str, root: str, target: str, code: bool) -> tuple[str, str]:
    """Return the owning Skill boundary and the path inside the archive."""
    if not target:
        return root, path
    if code:
        # The report explicitly delegates its live-data prerequisites to the creator.
        if path == REPORT_DATA and (
            target == "SKILL.md" or target.startswith("references/")
        ):
            return CREATOR_ROOT, CREATOR_ROOT + target
        if target == "SKILL.md" or target.startswith(
            ("references/", "scripts/", "assets/")
        ):
            return root, root + target
        if (
            path == "skills/ai-shifu-learning-report/SKILL.md"
            and "/" not in target
            and target.endswith(".md")
        ):
            return root, root + "references/" + target
    return root, posixpath.join(posixpath.dirname(path), target)


def validate_references(
    channel: str,
    files: dict[str, bytes],
    *,
    standalone: str = "",
    legacy_workbuddy: bool = False,
) -> None:
    """Resolve local links, anchors and file instructions without reading the checkout."""
    if standalone:
        files = {f"skills/{standalone}/{name}": data for name, data in files.items()}
    docs = {
        path: markdown_without_fenced_code_or_html_comments(data.decode("utf-8"))
        for path, data in files.items()
        if path.endswith(".md")
    }
    anchors = {path: heading_slugs(text) for path, text in docs.items()}
    issues = set()
    for path, prose in docs.items():
        root = ""
        if path.startswith("skills/"):
            root = "/".join(path.split("/")[:2]) + "/"
        for raw, code in _targets(prose):
            if code and path == root + "AGENTS.md":
                # Maintenance inventories also name excluded evals and source trees.
                continue
            if (
                legacy_workbuddy
                and channel == "workbuddy"
                and path == CREATOR_ROOT + "references/platform-access.md"
                and code
                and raw in {"authentication.md", "cli/cli-reference.md"}
            ):
                continue
            url = urlsplit(raw)
            if url.scheme or url.netloc:
                continue
            boundary, resolved = _resolve(path, root, unquote(url.path), code)
            resolved = posixpath.normpath(resolved)
            if not resolved.startswith(boundary) or resolved not in files:
                issues.add(f"{path} -> {raw} (missing or outside skill: {resolved})")
            elif (
                url.fragment
                and resolved in anchors
                and unquote(url.fragment) not in anchors[resolved]
            ):
                issues.add(f"{path} -> {raw} (missing heading in {resolved})")
    if issues:
        raise ValueError(
            f"{channel} broken package references:\n" + "\n".join(sorted(issues))
        )
