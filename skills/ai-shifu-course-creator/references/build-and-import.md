# Course Build and Import

Use [platform access](platform-access.md) to select the online interface. Build and inspect the same import payload before choosing the interface's write calls. The entry Skill owns the requested completion outcome and course management owns publication verification.

## Build Import Payload

Use a supplied import JSON payload directly after inspection. When building from files, use a [course directory](cli/course-directory-spec.md) with the lesson files and course artifacts needed for the requested result. A complete authored course includes a Course Prompt and learner-facing description under [artifact invariants](authoring-contracts.md#artifact-invariants). A narrower import can use an empty description when the author has supplied none.

For a course directory, compile the JSON with the selected interface's local build command. In either case, check the effective title, description, Course Prompt, ordered outline, and every supplied outline body against the available source. Titles must be nonblank, bodies and any supplied Course Prompt must be text, outline IDs must be unique when present, and each parent ID must identify a top-level item in the payload. Apply the [language audit](language-policy.md#language-audit). Inspect the payload again if it changes before import.

## Import a New Course

Use a validated payload and explicit new-course intent. A similar title does not invalidate that intent. If an earlier create returned no definitive result, resolve whether the intended draft already exists before retrying.

1. Create a draft and retain its exact Shifu BID.
2. Apply the title, description, and any supplied Course Prompt. Preserve omitted settings.
3. Apply the source outline in order, chapters before their lessons. When the interface creates a default outline, replace only the new draft's default items, children before parents. Replacing an existing draft's outline requires an explicit replacement request and a recoverable export.
4. Save every supplied outline body, including content on top-level items, without changing its authored MarkdownFlow. Use the observed revision for calls that update an existing lesson. If a step fails, read the current draft, keep the same BID, and resume from the last verified state.
5. Read back the draft and establish its [editing baseline](course-sync.md#pull-before-editing) before a later content edit. A requested draft stays unpublished.

The CLI's bulk-import command applies these stages as one draft import. Its reference explains why an inspected JSON file should be passed to the command. The MCP reference maps the stages to individual tools.

## Verify Imported Draft

Use the resulting Shifu BID to read the title, description, outline, lesson count and titles. Compare the saved Course Prompt with the source. Read back every imported body by its returned outline BID, including supplied top-level content, and compare it with the inspected payload.

Report the local artifact, course BID, lesson count and checks actually completed. Provide the preview and editor links from the selected site. Use [course management](course-management.md#publication-verification) for a requested publication and apply the [handoff](session-controls.md#course-admin-handoff) when the requested work is complete.
