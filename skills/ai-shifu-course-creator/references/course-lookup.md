# Course Target Resolution

## Related Guidance

- [Platform access](platform-access.md)
- `language-policy.md`

## Preconditions

The agent needs to identify an existing platform course and has access to the intended context under [Platform access](platform-access.md). This capability identifies the course; it does not classify the overall task, pull content, author, or mutate a course.

## Resolve Existing Course

1. For an explicit Shifu BID, read that BID with the selected course tools to verify access and read the current title. If it succeeds, resolve that **existing course** and skip title matching. If it fails, keep the target unresolved and report the returned error; do not substitute another course or create one.
2. Otherwise, obtain a targeted title keyword from the request, or ask for a course name or link if absent. Use the selected interface's title search and keep it scoped to that keyword.
3. One match resolves the existing course. Several plausible matches require the user to select one. With no matches, return the no-match result and leave the target unresolved.
4. For a uniquely resolved course, record kind `existing`, its exact platform title, and its Shifu BID.

Write match summaries, choice questions, and no-match explanations according to `language-policy.md`. Preserve titles, Shifu BIDs, paths, and tool identifiers verbatim.

## Output

Return kind `existing`, the exact title, and the Shifu BID for a uniquely resolved course; otherwise return the unresolved lookup result or error. The caller owns any subsequent choice to create a new course.
