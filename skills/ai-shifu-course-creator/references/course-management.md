# Course Management

Use [platform access](platform-access.md) for the intended authenticated context and [course lookup](course-lookup.md) to resolve the target. This reference covers non-authoring platform operations. Use [course sync](course-sync.md) for lesson content and [the language audit](language-policy.md#language-audit) before changing learner-facing metadata.

## Operations

| Intent | Required result check |
| --- | --- |
| List courses | Confirm the intended title and Shifu BID from current results. |
| Preview course or lesson | Reuse the resolved course BID and, for a lesson, its outline BID. Apply the [admin handoff](session-controls.md#course-admin-handoff). |
| Publish the selected draft | Follow [publication verification](#publication-verification). |
| Archive or restore | Refresh the course state after the write. |
| Reorder chapters or lessons | Inspect the complete sibling group, apply the intended order, and read it back. |
| Change title, description, or Course Prompt | Read the resulting details or export the draft. Confirm the supplied fields match the requested change. |
| Set lesson access or visibility | Inspect the updated outline or local structure. |
| Configure Listen Mode or set a teacher avatar | Confirm the reported setting or asset URL and refresh any local course configuration already in use. |

For version-aware metadata changes, reuse the [baseline](course-sync.md#pull-before-editing) and check [conflict recovery](course-sync.md#conflict-convergence) when another edit intervenes. Verify requested avatar and Listen Mode settings on a newly imported course before publication or draft-only handoff. Leave unselected fields at their platform values. For teacher avatars, use JPG or PNG and explain that the square display may crop non-square images; the selected tool reference describes preparation.

## Course Admin Handoff

Apply [the shared handoff](session-controls.md#course-admin-handoff) when the requested task and its verification are complete, or for a direct preview/debug request.

## Publication Verification

Publish the selected draft through the active interface. Require a successful publication result and verify that the public learner URL is reachable. A public-looking URL or an opened editor does not establish publication.

If the learner page cannot be checked, report publication and public access separately. Retain the Shifu BID and disclose the incomplete check.
