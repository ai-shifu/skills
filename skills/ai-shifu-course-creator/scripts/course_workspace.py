"""Local course file operations shared by the CLI and connected hosts."""

import argparse
import base64
import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile


def safe_join_path(base_dir, filename):
    """Safely join base_dir and filename, preventing path traversal attacks."""
    joined = os.path.realpath(os.path.join(base_dir, filename))
    base = os.path.realpath(base_dir)
    if not joined.startswith(base + os.sep) and joined != base:
        print(f"Warning: path traversal detected, rejecting: {filename}")
        return None
    return joined


SYNC_MANIFEST_NAME = ".shifu-sync.json"


def _now_iso():
    """UTC timestamp, second precision, Z-suffixed — matches image-manifest style."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_text(text):
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _sha256_file(path):
    """Hash a lesson file as utf-8 text (matches how pull writes it). None if missing."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return _sha256_text(f.read())
    except (OSError, UnicodeDecodeError):
        return None


def _sync_path(course_dir):
    return Path(course_dir) / SYNC_MANIFEST_NAME


def _read_sync(course_dir):
    """Only a missing manifest represents an unbound workspace."""
    path = _sync_path(course_dir)
    if not path.exists() and not path.is_symlink():
        return None
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Invalid sync manifest: expected an object")
    for key in ("base_url", "shifu_bid"):
        value = manifest.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid sync manifest: missing {key}")
    if not isinstance(manifest.get("course"), dict):
        raise ValueError("Invalid sync manifest: missing course object")
    if not isinstance(manifest.get("lessons"), list):
        raise ValueError("Invalid sync manifest: missing lessons list")
    return manifest


def _atomic_write_text(path, text):
    """Replace a file using a new temporary file in the same directory."""
    temporary = NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="",
        dir=path.parent,
        prefix=f".{path.name}.",
        delete=False,
    )
    tmp_path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(text)
        tmp_path.replace(path)
    finally:
        tmp_path.unlink(missing_ok=True)


def _write_sync(course_dir, manifest):
    """Atomically write the sync manifest."""
    path = _sync_path(course_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


COURSE_DESCRIPTION_NAME = "course-description.md"


COURSE_CONFIG_NAME = "course-config.json"


COURSE_CONFIG_DEFAULTS = {
    "model": "",
    "price": 0,
    "keywords": [],
    "avatar": "",
    "use_learner_language": False,
    "tts_enabled": False,
    "tts_provider": "",
    "tts_model": "",
    "tts_voice_id": "",
    "tts_speed": 1.0,
    "tts_pitch": 0,
    "tts_emotion": "",
    "ask_enabled_status": 5101,
    "ask_model": "",
    "ask_system_prompt": "",
    "ask_provider_config": {},
}


def _normalize_keywords(value):
    """Coerce keywords to a list — some endpoints return a comma-joined string."""
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [k.strip() for k in value.split(",") if k.strip()]
    return []


def _course_config_from_detail(detail):
    """Extract the round-trippable course-level attributes from a /detail dict."""
    cfg = {}
    for k, default in COURSE_CONFIG_DEFAULTS.items():
        val = detail.get(k)
        cfg[k] = val if val is not None else default
    cfg["keywords"] = _normalize_keywords(cfg.get("keywords"))
    return cfg


def _read_text_file(path, *, label):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as e:
        print(f"Error: cannot read {label}: {e}")
        sys.exit(1)


def _resolve_course_description(course_dir=None, description=None):
    """Resolve course description precedence for build/import/update-meta."""
    if description is not None:
        return description
    if course_dir:
        path = Path(course_dir) / COURSE_DESCRIPTION_NAME
        if path.exists():
            return _read_text_file(path, label=str(path))
    return ""


def _manifest_lesson_path(course_dir, filename):
    if not isinstance(filename, str) or "\\" in filename or ":" in filename:
        raise ValueError("Invalid manifest file path")
    relative = PurePosixPath(filename)
    if (
        relative.is_absolute()
        or relative.parts[:1] != ("lessons",)
        or len(relative.parts) < 2
        or ".." in relative.parts
    ):
        raise ValueError("Invalid manifest file path")
    root = Path(course_dir).resolve()
    lessons = (root / "lessons").resolve()
    target = root.joinpath(*relative.parts).resolve()
    if root not in lessons.parents or lessons not in target.parents:
        raise ValueError("Invalid manifest file path")
    if target.exists() and not target.is_file():
        raise ValueError("Invalid manifest file path")
    return target


def _flatten_outline_tree(tree):
    """Depth-first flatten of the outline tree, preserving sibling order.

    Returns a list of {bid, name, parent_bid, is_chapter, access, hidden}. A node
    is a chapter container (no MarkdownFlow content) when it has children OR sits
    at the top level; everything else is a leaf lesson. This mirrors the 2-level
    chapter→lesson shape that `_build_import_json` produces. `access` is the
    lesson's learning-access type ("guest"/"trial"/"normal") and `hidden` its
    visibility — captured so a later build/import can round-trip them faithfully
    (the platform otherwise resets them to defaults on re-import).
    """
    flat = []

    def walk(items, parent_bid, depth):
        for it in items or []:
            if not isinstance(it, dict):
                continue
            bid = it.get("bid") or it.get("outline_item_bid") or ""
            if not bid:
                continue
            children = it.get("children", []) or []
            flat.append(
                {
                    "bid": bid,
                    "name": it.get("name", ""),
                    "parent_bid": parent_bid,
                    "is_chapter": bool(children) or depth == 0,
                    "access": it.get("type"),
                    "hidden": bool(it.get("is_hidden")),
                }
            )
            if children:
                walk(children, bid, depth + 1)

    walk(tree if isinstance(tree, list) else [tree], "", 0)
    return flat


def _derive_lesson_title(filename):
    """Derive a readable lesson title from the lesson filename."""
    name = Path(filename).stem
    return name.replace("-", " ").title()


def _build_import_json(
    course_dir,
    title=None,
    description=None,
    keywords=None,
    chapter_name=None,
    output_path=None,
):
    """Build import JSON from a local course directory. Returns the output file path."""
    lessons_dir = os.path.join(course_dir, "lessons")
    if not os.path.isdir(lessons_dir):
        print(f"Error: lessons directory not found: {lessons_dir}")
        sys.exit(1)

    # Read course-level prompt if exists
    course_prompt = ""
    prompt_path = os.path.join(course_dir, "course-prompt.md")
    if os.path.exists(prompt_path):
        with open(prompt_path, "r", encoding="utf-8") as f:
            course_prompt = f.read().strip()
        print(f"Loaded course prompt ({len(course_prompt)} chars)")

    shifu_bid = str(uuid.uuid4()).replace("-", "")

    # Determine title: explicit arg > README > directory name
    if not title:
        readme_path = os.path.join(course_dir, "README.md")
        if os.path.exists(readme_path):
            with open(readme_path, "r", encoding="utf-8") as f:
                first_line = f.readline().strip()
            if first_line.startswith("#"):
                title = first_line.lstrip("#").strip()
        if not title:
            title = Path(course_dir).name

    description = _resolve_course_description(
        course_dir=course_dir,
        description=description,
    )

    # Load chapter structure from structure.json if exists,
    # otherwise auto-create a single chapter wrapping all lessons
    structure_file = os.path.join(course_dir, "structure.json")
    if os.path.exists(structure_file):
        with open(structure_file, "r", encoding="utf-8") as f:
            chapter_defs = json.load(f).get("chapters", [])
    else:
        chapter_defs = None

    lesson_files = []
    if not chapter_defs:
        lesson_files = sorted(
            f
            for f in os.listdir(lessons_dir)
            if f.startswith("lesson-") and f.endswith(".md")
        )
        if not lesson_files:
            print(f"Error: no lesson-*.md files found in {lessons_dir}")
            sys.exit(1)

    outline_items = []
    structure_chapters = []

    if chapter_defs:
        # Multi-chapter mode: use structure.json definitions
        for ch_idx, ch_def in enumerate(chapter_defs):
            ch_bid = str(uuid.uuid4()).replace("-", "")
            ch_title = ch_def["title"]

            # Chapter item (container, no MarkdownFlow content)
            outline_items.append(
                {
                    "outline_item_bid": ch_bid,
                    "title": ch_title,
                    "type": 401,
                    "hidden": 0,
                    "parent_bid": "",
                    "position": str(ch_idx),
                    "prerequisite_item_bids": "",
                    "llm": "",
                    "course_prompt": "",
                    "ask_enabled_status": 5101,
                    "ask_llm": "",
                    "ask_llm_system_prompt": "",
                    "content": "",
                }
            )

            lesson_children = []
            for ls_idx, ls_def in enumerate(ch_def.get("lessons", [])):
                ls_file = ls_def["file"]
                filepath = safe_join_path(lessons_dir, ls_file)
                if filepath is None:
                    continue
                if not os.path.exists(filepath):
                    print(f"Warning: file not found: {filepath}, skipping")
                    continue
                with open(filepath, "r", encoding="utf-8") as f:
                    content = f.read()

                item_bid = str(uuid.uuid4()).replace("-", "")
                ls_title = ls_def.get("title") or _derive_lesson_title(ls_file)

                outline_items.append(
                    {
                        "outline_item_bid": item_bid,
                        "title": ls_title,
                        "type": 401,
                        "hidden": 0,
                        "parent_bid": ch_bid,
                        "position": str(ls_idx),
                        "prerequisite_item_bids": "",
                        "llm": "",
                        "course_prompt": course_prompt,
                        "ask_enabled_status": 5101,
                        "ask_llm": "",
                        "ask_llm_system_prompt": "",
                        "content": content,
                    }
                )

                lesson_children.append(
                    {
                        "bid": item_bid,
                        "id": 0,
                        "type": "outline",
                        "children": [],
                        "child_count": 0,
                    }
                )

            structure_chapters.append(
                {
                    "bid": ch_bid,
                    "id": 0,
                    "type": "outline",
                    "children": lesson_children,
                    "child_count": len(lesson_children),
                }
            )
    else:
        # Single-chapter mode: wrap all lessons under one chapter
        chapter_bid = str(uuid.uuid4()).replace("-", "")
        chapter_title = chapter_name or title

        # Chapter item (container, no MarkdownFlow content)
        outline_items.append(
            {
                "outline_item_bid": chapter_bid,
                "title": chapter_title,
                "type": 401,
                "hidden": 0,
                "parent_bid": "",
                "position": "0",
                "prerequisite_item_bids": "",
                "llm": "",
                "course_prompt": "",
                "ask_enabled_status": 5101,
                "ask_llm": "",
                "ask_llm_system_prompt": "",
                "content": "",
            }
        )

        lesson_children = []
        for idx, filename in enumerate(lesson_files):
            filepath = safe_join_path(lessons_dir, filename)
            if filepath is None:
                continue
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()

            item_bid = str(uuid.uuid4()).replace("-", "")
            lesson_title = _derive_lesson_title(filename)

            outline_items.append(
                {
                    "outline_item_bid": item_bid,
                    "title": lesson_title,
                    "type": 401,
                    "hidden": 0,
                    "parent_bid": chapter_bid,
                    "position": str(idx),
                    "prerequisite_item_bids": "",
                    "llm": "",
                    "course_prompt": course_prompt,
                    "ask_enabled_status": 5101,
                    "ask_llm": "",
                    "ask_llm_system_prompt": "",
                    "content": content,
                }
            )

            lesson_children.append(
                {
                    "bid": item_bid,
                    "id": 0,
                    "type": "outline",
                    "children": [],
                    "child_count": 0,
                }
            )

        structure_chapters.append(
            {
                "bid": chapter_bid,
                "id": 0,
                "type": "outline",
                "children": lesson_children,
                "child_count": len(lesson_children),
            }
        )

    lessons = [item for item in outline_items if item.get("parent_bid")]
    if not lessons:
        print("Error: no lesson files were included in the course", file=sys.stderr)
        sys.exit(1)

    import_data = {
        "version": "1.0",
        "exported_at": _now_iso(),
        "shifu": {
            "shifu_bid": shifu_bid,
            "title": title,
            "keywords": keywords or "",
            "description": description or "",
            "avatar_res_bid": "",
            "llm": "",
            "course_prompt": course_prompt,
            "ask_enabled_status": 5101,
            "ask_llm": "",
            "ask_llm_system_prompt": "",
        },
        "outline_items": outline_items,
        "structure": {
            "bid": shifu_bid,
            "id": 0,
            "type": "shifu",
            "children": structure_chapters,
            "child_count": len(structure_chapters),
        },
    }

    # Output
    if not output_path:
        output_path = os.path.join(course_dir, "shifu-import.json")

    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(import_data, f, ensure_ascii=False, indent=2)

    chapters = [i for i in outline_items if not i.get("parent_bid")]
    print(f"Generated {output_path}")
    print(f"  Course: {title}")
    print(f"  Chapters: {len(chapters)}, Lessons: {len(lessons)}")
    print(f"  Shifu BID: {shifu_bid}")
    return output_path


def write_snapshot(
    course_dir,
    base_url,
    shifu_bid,
    detail,
    flat,
    course_meta,
    snapshots,
    existing,
    *,
    backup=True,
    force=False,
    profile_name=None,
    account=None,
):
    """Write a validated course snapshot and its CLI-compatible version manifest."""
    course_path = Path(course_dir)
    ts = _now_iso().replace(":", "").replace("-", "")
    existing_by_bid = {
        e["outline_bid"]: e
        for e in (existing or {}).get("lessons", [])
        if e.get("outline_bid")
    }
    # Assign stable lesson filenames: reuse a prior manifest filename for the
    # same outline_bid, otherwise pick the next free lesson-NN.md.
    used_files = set()
    for node in flat:
        if not node["is_chapter"]:
            prev = existing_by_bid.get(node["bid"])
            if prev and prev.get("file"):
                used_files.add(prev["file"])

    def _next_free_lesson():
        i = 1
        while True:
            cand = f"lessons/lesson-{i:02d}.md"
            if cand not in used_files:
                used_files.add(cand)
                return cand
            i += 1

    def _backup_if_divergent(dest_path, incoming):
        if force or not backup or not dest_path.exists():
            return
        current = dest_path.read_bytes()
        if current != incoming.encode("utf-8"):
            with NamedTemporaryFile(
                dir=dest_path.parent,
                prefix=f"{dest_path.name}.local-{ts}-",
                suffix=".bak",
                delete=False,
            ) as stream:
                stream.write(current)
                bak = Path(stream.name)
            print(
                f"  backed up local edit: {dest_path.name} -> {bak.name}",
                file=sys.stderr,
            )

    manifest_lessons = []
    lesson_writes = {}
    for node in flat:
        if node["is_chapter"]:
            manifest_lessons.append(
                {
                    "file": None,
                    "outline_bid": node["bid"],
                    "name": node["name"],
                    "parent_bid": node["parent_bid"],
                    "revision": None,
                    "is_chapter": True,
                    "content_sha256": None,
                }
            )
            continue
        content, revision = snapshots[node["bid"]]
        prev = existing_by_bid.get(node["bid"])
        relfile = prev["file"] if (prev and prev.get("file")) else _next_free_lesson()
        path = _manifest_lesson_path(course_path, relfile)
        if path in lesson_writes:
            raise ValueError("Duplicate snapshot lesson target")
        lesson_writes[path] = content
        manifest_lessons.append(
            {
                "file": relfile,
                "outline_bid": node["bid"],
                "name": node["name"],
                "parent_bid": node["parent_bid"],
                "revision": revision,
                "is_chapter": False,
                "content_sha256": _sha256_text(content),
            }
        )

    # README.md — keep the title in sync with the cloud course name. The first
    # heading is what `build` uses as the course title, so a stale heading would
    # otherwise be pushed back up on the next import. Preserve any author body
    # below the heading; only the title line is rewritten (full write if absent).
    name = detail.get("name", "")
    readme = course_path / "README.md"
    readme_text = f"# {name}\n"
    if not force and readme.exists():
        with readme.open(encoding="utf-8", newline="") as stream:
            first_line = stream.readline()
            readme_text += (
                "" if first_line.lstrip().startswith("#") else first_line
            ) + stream.read()

    # structure.json — regenerate the chapter→lesson shape so a later `build`
    # reproduces the same tree. Each lesson also carries its `access` (learning
    # permission) and `hidden` so build/import restore them instead of letting
    # the platform reset every lesson to "guest" (无需登录). `file` is relative
    # to lessons/ per the spec.
    bid_to_relfile = {}
    for entry in manifest_lessons:
        if entry.get("file"):
            bid_to_relfile[entry["outline_bid"]] = entry["file"]
    chapters = []
    for ch in [n for n in flat if n["is_chapter"] and n["parent_bid"] == ""]:
        ch_lessons = []
        for n in flat:
            if not n["is_chapter"] and n["parent_bid"] == ch["bid"]:
                relfile = bid_to_relfile.get(n["bid"], "")
                fname = (
                    relfile.split("/", 1)[1]
                    if relfile.startswith("lessons/")
                    else relfile
                )
                if fname:
                    ch_lessons.append(
                        {
                            "file": fname,
                            "title": n["name"],
                            "access": n.get("access") or "guest",
                            "hidden": bool(n.get("hidden")),
                        }
                    )
        chapters.append({"title": ch["name"], "lessons": ch_lessons})
    course_description = detail.get("description", "") or ""
    course_prompt = detail.get("system_prompt", "") or ""
    course_config = _course_config_from_detail(detail)
    content_writes = list(lesson_writes.items()) + [
        (course_path / COURSE_DESCRIPTION_NAME, course_description),
        (course_path / "course-prompt.md", course_prompt),
        (readme, readme_text),
        (
            course_path / "structure.json",
            json.dumps({"chapters": chapters}, ensure_ascii=False, indent=2) + "\n",
        ),
        (
            course_path / COURSE_CONFIG_NAME,
            json.dumps(course_config, ensure_ascii=False, indent=2) + "\n",
        ),
    ]
    # Protect all existing content before replacing any workspace file.
    for path, content in content_writes:
        _backup_if_divergent(path, content)
    (course_path / "lessons").mkdir(parents=True, exist_ok=True)
    for path, content in content_writes:
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(path, content)

    manifest = {
        "schema_version": 1,
        "shifu_bid": shifu_bid,
        "base_url": base_url,
        "course": {
            "revision": course_meta.get("revision"),
            "name": name,
            "description": course_description,
            "updated_at": course_meta.get("updated_at"),
            "updated_user_bid": (course_meta.get("updated_user") or {}).get("user_bid"),
        },
        "lessons": manifest_lessons,
        "last_pull_at": _now_iso(),
        "last_push_at": existing.get("last_push_at") if existing else None,
    }
    if account is not None:
        manifest["mcp_account"] = account
    manifest["profile"] = profile_name
    if existing and existing.get("published"):
        manifest["published"] = existing["published"]
    _write_sync(course_dir, manifest)
    return manifest


def apply_remote_snapshot(course_dir, snapshot, *, status_only=False, force=False):
    """Consume an MCP result locally without service configuration or credentials."""
    course_path = Path(course_dir)
    # Normalize known write targets before touching any files in a host workspace.
    for name in (
        "README.md",
        "lessons",
        "structure.json",
        "course-prompt.md",
        COURSE_CONFIG_NAME,
        COURSE_DESCRIPTION_NAME,
        SYNC_MANIFEST_NAME,
    ):
        if safe_join_path(str(course_path), name) is None:
            raise ValueError("Course file resolves outside the workspace")
    existing = _read_sync(course_path)
    if existing is not None and (
        existing["shifu_bid"] != snapshot["shifu_bid"]
        or existing["base_url"].rstrip("/") != snapshot["site"].rstrip("/")
        or existing.get("mcp_account") not in (None, snapshot["account"])
    ):
        raise ValueError("Course directory belongs to another course, site or account")
    known = {}
    lesson_paths = {}
    bound_paths = set()
    for item in (existing or {}).get("lessons", []):
        bid = item.get("outline_bid") if isinstance(item, dict) else None
        if not isinstance(bid, str) or not bid.strip():
            raise ValueError("Invalid sync manifest: missing outline_bid")
        if item.get("file") is None:
            continue
        path = _manifest_lesson_path(course_path, item["file"])
        if bid in known or path in bound_paths:
            raise ValueError("Duplicate manifest lesson binding")
        known[bid] = item
        lesson_paths[bid] = path
        bound_paths.add(path)
    flat = _flatten_outline_tree(snapshot["outlines"])
    incoming = snapshot["lessons"]
    snapshots = {}
    for node in flat:
        if node["is_chapter"]:
            if incoming.get(node["bid"], {}).get("content"):
                raise ValueError(
                    "Chapter content cannot be written to the local workspace. "
                    "Use the course export JSON to preserve it."
                )
        else:
            lesson = incoming[node["bid"]]
            if (
                type(lesson["revision"]) is not int
                or lesson["revision"] < 1
                or not isinstance(lesson["content"], str)
            ):
                raise ValueError("Incomplete lesson snapshot")
            snapshots[node["bid"]] = (lesson["content"], lesson["revision"])
    if status_only:
        if not existing:
            raise ValueError("Pull the course before comparing its files")
        local = []
        for bid, item in known.items():
            path = lesson_paths[bid]
            if not path.is_file() or _sha256_file(path) != item.get("content_sha256"):
                local.append(bid)
        revision = snapshot["course"].get("revision")
        baseline = existing["course"].get("revision")
        course_unknown = not all(type(r) is int and r > 0 for r in (revision, baseline))
        course_changed = not course_unknown and revision != baseline
        course_edits = []
        description = course_path / COURSE_DESCRIPTION_NAME
        previous = existing["course"].get("description", "") or ""
        if (
            description.read_text(encoding="utf-8").strip()
            if description.is_file()
            else ""
        ) != previous.strip():
            course_edits.append(COURSE_DESCRIPTION_NAME)
        known_nodes = {entry["outline_bid"] for entry in existing["lessons"]}
        current_nodes = {node["bid"] for node in flat}
        return {
            "course_changed": course_changed,
            "course_unknown": course_unknown,
            "course_edits": course_edits,
            "local_edits": sorted(local),
            "cloud_added": sorted(current_nodes - known_nodes),
            "cloud_removed": sorted(known_nodes - current_nodes),
            "cloud_changed": [
                bid
                for bid in known.keys() & snapshots.keys()
                if known[bid].get("revision") != snapshots[bid][1]
            ],
        }
    result = write_snapshot(
        course_dir,
        snapshot["site"],
        snapshot["shifu_bid"],
        snapshot["detail"],
        flat,
        snapshot["course"],
        snapshots,
        existing,
        backup=not force,
        force=force,
        profile_name=(existing or {}).get("profile"),
        account=snapshot["account"],
    )
    return result


def main():
    """Build a local import file, or compare/apply a downloaded MCP snapshot."""
    parser = argparse.ArgumentParser()
    subs = parser.add_subparsers(dest="command", required=True)
    build = subs.add_parser("build")
    build.add_argument("--course-dir", required=True)
    build.add_argument("--output")
    for name in ("title", "description", "keywords", "chapter-name"):
        build.add_argument("--" + name)
    image = subs.add_parser(
        "prepare-image",
        help="Prepare local image arguments for the connected upload tool",
    )
    image.add_argument("--file", type=Path, required=True)
    image.add_argument("--output", type=Path, required=True)
    image.add_argument("--no-process", action="store_true")
    for cmd in ("pull", "status"):
        action = subs.add_parser(cmd)
        action.add_argument("--course-dir", required=True)
        action.add_argument("--snapshot", required=True)
        if cmd == "pull":
            action.add_argument("--force", action="store_true")
        else:
            action.add_argument("--exit-code", action="store_true")
    args = parser.parse_args()
    if args.command == "prepare-image":
        if args.no_process:
            data = args.file.read_bytes()
            name = args.file.name
        else:
            from image_preparation import prepare_image

            prepared = prepare_image(args.file)
            data, name = prepared.data, prepared.filename
        payload = {
            "filename": name,
            "image_base64": base64.b64encode(data).decode("ascii"),
        }
        args.output.write_text(json.dumps(payload), encoding="utf-8")
    elif args.command == "build":
        _build_import_json(
            args.course_dir,
            args.title,
            args.description,
            args.keywords,
            args.chapter_name,
            args.output,
        )
    else:
        snap = json.loads(Path(args.snapshot).read_text(encoding="utf-8"))
        result = apply_remote_snapshot(
            args.course_dir,
            snap,
            status_only=args.command == "status",
            force=getattr(args, "force", False),
        )
        print(json.dumps(result, ensure_ascii=False))
        if getattr(args, "exit_code", False) and any(result.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
