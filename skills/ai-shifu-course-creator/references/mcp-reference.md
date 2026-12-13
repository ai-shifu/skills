# AI-Shifu MCP Tool Calls

Use this reference after [platform access](platform-access.md) selects MCP. Use tools exposed by the host's AI-Shifu connection and inspect their live schemas. Login, consent, and token storage are handled by the host. Use `get_connection` to verify the site and account before a live operation. If the host has not connected, return the connection status to the user.

| Operation | Calls and inputs |
| --- | --- |
| List courses or resolve a title | `list_courses` for a list or `find_courses` with the target keyword. Verify a selected ID with `get_course(shifu_bid)`. |
| Read a course or lesson | `get_course`, `get_lesson(shifu_bid, outline_bid)`, or `get_lesson_history`. Use `export_course` for the full import-format JSON and `get_course_snapshot` for local course files and their editing baseline. |
| Create a draft | `create_empty_course(name, description)`. Keep its BID and follow [build and import](build-and-import.md) to populate and verify the draft. |
| Save course metadata or Course Prompt | `update_course` with the supplied fields. Use `system_prompt` for the Course Prompt. Pass the observed course revision as `base_revision`. |
| Change course structure | `add_outline(shifu_bid, name, parent_bid, content)` creates a chapter or lesson. Pass its supplied MarkdownFlow body as `content`, including at the top level, and verify it with `get_lesson` using the returned BID. Use `edit_outline` or `delete_outline` with the selected outline BID. For reordering, pass the complete sibling order to `reorder_outlines`. Read the outline after changes. |
| Save lesson content | Before preparing the edit, take the revision paired with the original body from the local sync manifest or a fresh `get_course_snapshot`. Pass that same revision as `base_revision` to `update_lesson` with the full MarkdownFlow body. Verify the body and resulting revision with `get_lesson`. |
| Access or visibility | Use `edit_outline` with the selected access or visibility fields and read the resulting outline. |
| Set avatar or Listen Mode | Use `set_course_avatar` with the prepared image fields or `set_listen_mode` with `enabled` and any supported speed. Pass the observed course revision as `base_revision`. |
| Publish, archive, or restore | Use `publish_course` or `set_course_archive(shifu_bid, archived)`. Apply the shared [verification rules](course-management.md). |
| Query learning data | Call `query_learning_data` with `shifu_bid` and the JSON DSL as `query`. Call `get_credit_detail` with `shifu_bid` and filters such as `start_date`, `end_date`, `usage_scene`, `usage_type`, `limit`, and `offset`. Scene and usage-type filters are lists of integers. Use the [analytics guide](analytics/guide.md) for scope and interpretation. |

For local work, run `python3 scripts/course_workspace.py build --course-dir DIR --output course.json` from the creator Skill directory. Save a `get_course_snapshot` result as JSON, then use the same helper's `pull --snapshot SNAPSHOT --course-dir DIR` or `status --snapshot SNAPSHOT --course-dir DIR`. A pull backs up divergent course files, including lessons and `structure.json`, before replacing them. Local paths stay in the host; send content or asset data to MCP tools. When local script execution is unavailable, deliver the export JSON and report which local checks could not run.

After a verified write from a local workspace, fetch a fresh snapshot and pull it to refresh the files, revisions, and hashes together. If the snapshot has a different revision for the saved lesson, or other files have unpushed edits, reconcile them against their recorded baseline before pulling. For top-level content that the local directory cannot represent, retain the course export JSON.

For a local image, run `python3 scripts/course_workspace.py prepare-image --file IMAGE --output image.json` and pass the generated `filename` and `image_base64` to `upload_image`. Use `--no-process` for an already supported image that must retain its encoded bytes. For a remote image, use `upload_image_url`. Follow [image authoring](image-authoring.md#asset-intake) for alt text and provenance.

For import JSON, use `course_prompt` before `llm_system_prompt` when both fields are present. Omit `system_prompt` when neither is supplied. Send an empty string only to clear an explicitly supplied prompt. New outlines receive platform defaults. Unauthorized or unsupported operations remain unresolved on this connection. Handle revision conflicts under [course sync](course-sync.md#conflict-convergence).
