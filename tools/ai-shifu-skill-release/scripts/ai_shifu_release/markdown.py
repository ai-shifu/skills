"""Markdown parsing shared by source quality checks and offline release verification."""

import re

RE_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
# Backtick-fence info strings cannot contain backticks.
RE_COMMONMARK_FENCE = re.compile(r"^ {0,3}(`{3,}(?![^\r\n]*`)|~{3,})")
RE_SLUG_STRIP = re.compile(r"[^\w\- ]")


def markdown_without_fenced_code_or_html_comments(content: str) -> str:
    """Return Markdown prose outside fenced code and closed HTML comments."""
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    visible: list[str] = []
    in_fence = False
    fence_character = ""
    fence_length = 0
    cursor = 0

    while cursor < len(content):
        newline = content.find("\n", cursor)
        line_end = len(content) if newline == -1 else newline + 1
        line = content[cursor:line_end]
        at_line_start = cursor == 0 or content[cursor - 1] == "\n"
        fence = RE_COMMONMARK_FENCE.match(line) if at_line_start else None
        if in_fence:
            if fence:
                marker = fence.group(1)
                if (
                    marker[0] == fence_character
                    and len(marker) >= fence_length
                    and not line[fence.end() :].strip()
                ):
                    in_fence = False
            cursor = line_end
            continue
        if fence:
            marker = fence.group(1)
            in_fence = True
            fence_character = marker[0]
            fence_length = len(marker)
            cursor = line_end
            continue

        comment_start = line.find("<!--")
        if comment_start != -1:
            comment_end = content.find("-->", cursor + comment_start + 4)
            if comment_end != -1:
                visible.append(line[:comment_start])
                cursor = comment_end + 3
                continue
        # Keep unclosed comments visible so they cannot hide later validation.
        visible.append(line)
        cursor = line_end
    return "".join(visible)


def heading_slugs(prose: str) -> set[str]:
    """Collect GitHub heading anchors from prose with code fences already removed."""
    slug_counts: dict[str, int] = {}
    slugs: set[str] = set()
    for line in prose.splitlines():
        m = RE_HEADING.match(line)
        if not m:
            continue
        title = m.group(2).lower()
        base = RE_SLUG_STRIP.sub("", title).replace(" ", "-")
        n = slug_counts.get(base, 0)
        slug_counts[base] = n + 1
        slugs.add(base if n == 0 else f"{base}-{n}")
    return slugs
