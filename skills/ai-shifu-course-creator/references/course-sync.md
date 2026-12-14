# Existing Course Sync

Use these capabilities for the uniquely identified existing course in the context established by [platform access](platform-access.md). The platform draft is the source of truth for synchronization. Use [course lookup](course-lookup.md) to resolve the course and [course management](course-management.md) for course-wide metadata or publication.

## Pull Before Editing

Read the current draft and obtain the course and lesson revisions before preparing a lesson, Course Prompt, or description edit. Where the host can work with files, keep that baseline in the same course directory and preserve unpushed work before a pull. The [directory specification](cli/course-directory-spec.md#shifu-syncjson) defines the manifest. Treat a site, account, or course mismatch as a configuration error. Inspection of a local artifact alone needs no pull.

Use the selected tool reference for pull and status calls. Keep the recorded baseline intact. Apply the [language audit](language-policy.md#language-audit) to changed artifacts before writing.

## Push Existing Course Content

Choose the narrowest write. An edit to one lesson preserves its BID. Apply structural edits to the selected outline items. After adding, renaming, removing, or reordering items, refresh the outline and revision baseline before another version-aware write. Apply course-wide artifact edits through [course management](course-management.md#operations).

Replacing the whole outline deletes and recreates its lessons and may change BIDs and access defaults. Use that operation only when explicitly requested and retain a recoverable export. Read back every change before reporting it complete.

## Conflict Convergence

Pass the observed baseline through the selected interface's version-aware calls. On conflict:

1. Preserve the intended local edit, refresh the latest draft, and inspect what changed.
2. Reapply the intended edit to the refreshed baseline. The agent reconciles the edits.
3. Retry with the freshly observed revision. After three consecutive conflicts on the same change, stop and show the conflict before another attempt.

A hard error stops the write. The CLI reference documents its exit codes, backed-up local files, and refreshed sync manifest. The MCP reference documents the revision fields and snapshot helper.
