## Purpose and Location

Build and publish the AI-Shifu Course Creator across four channels from one canonical source. This tool is maintained in `ai-shifu/skills`, under `tools/ai-shifu-skill-release/`. It was migrated from `ai-shifu/ai-shifu-skill-release`, also known locally as `ai-shifu-skill-build`. The old project is retained for historical reference.

Moving the implementation does not change the release source: GitHub `ai-shifu/skills` remote `main` remains authoritative. Build, verification, preflight, and publication are separate operations.

## Quick Start

Python 3.11+ and Git are required for building and testing. The implementation uses the Python standard library. Authoritative GitHub release-note collection also requires `gh` with read access to the source repository's contents, Releases, and pull requests. Publication has additional CLI and authentication requirements; see [Publishing Environment](references/publishing-environment.md).

`scripts/release.py` is the only command entrypoint. It delegates to the internal `scripts/ai_shifu_release/` package: `build` and `verify` own orchestration, `config` owns release configuration, while `source`, `skill_metadata`, and `artifacts` own shared operations, and the package's `channels/` owns each channel's package format through `clawhub_skillhub`, `workbuddy`, and `doubao`. Publication state, channel submission, GitHub Releases, and version changes have separate modules. Copy the complete `scripts/` directory with the tool.

The former standalone `github_release.py`, `platform_publish.py`, and `download_release.py` commands are removed. Use `github-release` and `submit-channel` below. Download and verification are internal steps of channel submission; there is no standalone `download` subcommand.

## GitHub Release Draft and Publication

The repository workflow `.github/workflows/release.yml` automatically publishes a formal `vX.Y.Z` Release when a version PR reaches `main`. On each push to `main`, it compares the primary skill's `metadata.version` in `skills/ai-shifu-course-creator/SKILL.md` before and after the push. A version increase starts publication; ordinary merges, including skill-body changes with no version increase, skip it. Human merge of the version PR is the publication gate. No second click on **Publish release**, manual Actions run, or manual tag creation is needed for a normal release.

The job builds the exact merged source commit, runs tests and package verification, and creates or checks the matching version tag without moving an existing tag. It first creates or resumes a draft, uploads four ZIPs plus `release.json` and `SHA256SUMS`, and downloads all six attachments to verify their hashes. Only then does it publish the same Release and read back its published state and URL. The initial automatic release run explicitly calls the independent ClawHub and SkillHub workflows after publication. Each verifies the published attachments before submission. WorkBuddy and Doubao remain manual uploads.

For a transient build, upload, or GitHub publication failure, rerun the original failed **Release Skills** run. Its source stays pinned to the original event commit even if `main` has advanced. Recovery fills missing draft assets and requires existing bytes and generated notes to match; an already-published matching Release is verified without rewriting it. A mismatch stops recovery. If source or package contents need changing, merge a fix and use a new version and tag.

For an explicit recovery run, use **Actions → Release Skills → Run workflow** on `main` with `preview_type=publish`, the original version in `expected_version`, and the original full merged commit SHA in `source_commit`. The selected source must already be part of remote `main`; version and tag checks reject drift. The job checks out that exact source, including the release tool, so package metadata and attachments retain the original build inputs. It does not repair an old release with a newer tool revision; a source or tool fix requires a fix PR and a new version and tag. GitHub Release recovery does not repeat channel submissions: after recovery, inspect both platform states and use **Publish Skill Channel** only for a missing or failed channel, following the checks below.

The optional `preview_type=draft` mode on `main` still prepares an unpublished draft for its matching expected version. Pushing a formal `vX.Y.Z` tag also prepares a draft without publishing or starting platform jobs. An administrator can publish such a draft manually; the retained `release.published` handler starts its channel jobs. Test preview tags and prereleases do not start them. Automatic publication uses explicit workflow dependencies because events caused by the built-in Actions token do not start another workflow; see [GitHub token documentation](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs) and [release event documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#release).

Every PR runs a trial build from its checked-out commit and saves six preview attachments for seven days. Creating a version PR does not include creating a Release draft. For additional previews before merge, select its branch and `preview_type=artifact`; this read-only mode creates no GitHub Release or tag. All modes run the tests, pinned build, and package verification. They save release-note JSON and Markdown in a separate Actions artifact and show the Markdown in the job summary; artifact previews explicitly identify unmerged branch changes. The WorkBuddy ZIP uses the author in the `release.toml` committed with the selected source revision.

The numbered steps below apply when a new skill version is ready for release. They are not required for an automation-only acceptance run.

1. Change `skills/ai-shifu-course-creator/SKILL.md` metadata version in a development branch and open a version PR. A version-bump PR can also be made with `python3 scripts/release.py bump --skill-version X.Y.Z`.
2. Check that `tools/ai-shifu-skill-release/release.toml` has the intended public author name, email, and channel settings. Update it in the version PR if needed. The build rejects missing or placeholder values. Configure the channel credentials before expecting automatic channel submission; no platform token is needed to publish the GitHub Release itself.
3. Before merge, inspect the PR's Actions trial artifacts, or run **Release Skills** on the development branch with `preview_type=artifact` and the intended version. Return the PR for administrator review. Human merge authorizes automatic GitHub publication and initial channel submission.
4. After merge, wait for the automatic **Release Skills** publication job. Inspect its published `vX.Y.Z` URL, source SHA, notes, four ZIPs, `release.json`, and `SHA256SUMS`.
5. Inspect each channel's result independently. Recover GitHub publication using the pinned retry options above. Start any required channel recovery through a fresh **Publish Skill Channel** manual run after checking the platform, following its independent retry safeguards.

For a local PR trial build, use a full commit SHA with `build --source-repo-url <checkout-path> --source-ref <SHA> --expected-version X.Y.Z`; it does not create a Release. Formal publication requires source already on remote `main`. Creating a PR or merging without a version increase does not publish a Release or submit a channel.

To accept the release automation without publishing a new skill version, leave the existing skill version unchanged and open a PR containing only the automation changes. The administrator reviews and merges it, including the committed publisher identity, then runs **Release Skills** on the merged `main` commit with the existing version and `preview_type=artifact`. Review the successful job and all six temporary attachments. Do not create a version tag or draft for this acceptance run. If the preview fails, fix the code in another PR and repeat it. Record the PR, merge commit, Actions run, and attachment checks as acceptance evidence; the formal draft and platform submission paths remain pending until a genuine skill release.

## Channel Submission from the Release

The two registry jobs use `.github/workflows/platform-publish.yml`. Each downloads the exact published Release attachments, checks `SHA256SUMS`, confirms that the tag, version, and source commit agree, reconstructs the release directory from the ZIP files, and runs the full package verifier. It then independently fetches the requested GitHub repository at the tag's full commit SHA and rebuilds all four packages in a temporary directory. All four ZIPs and the package metadata must match this trusted-source build before submission; builder provenance may differ. A source-fetch failure or mismatch aborts the job before any channel submission. One registry failure does not stop the other. The job summary and a `platform-result.json` Actions artifact distinguish `submitted`, `pending_review`, `already_verified`, `needs_review`, and `failed`; successful submission is not recorded as platform listing or installation verification.

The jobs use the same command entrypoint as local operations:

```bash
python3 scripts/release.py submit-channel \
  --tag vX.Y.Z --repo ai-shifu/skills --target clawhub \
  --output channel-work --execute
```

Use `--target skillhub` for SkillHub. `submit-channel` uses verified attachments from the existing Release and does not require its source commit to remain the current `main` tip. Channel jobs check out the tool from the workflow revision, so retrying an older Release uses the command interface expected by that workflow while the requested tag still pins the verified attachments. Local `publish <release-dir>` retains its current-`main` check. The existing `platform-result.json` filename is retained for artifact consumers.

For the first coordinated release, configure `CLAWHUB_TOKEN` and `SKILLHUB_TOKEN` as repository Secrets. Both are API tokens used to authenticate publishing. The ClawHub publisher handle comes from `[channels.clawhub].owner` in the source revision's `release.toml`; no `CLAWHUB_OWNER` repository Variable is needed. There are no separate platform approval Variables: publishing the formal GitHub Release starts both platform jobs, and configured publisher credentials allow each job to submit. A missing token or ClawHub owner fails that platform job; it does not silently disable publication. ClawHub follows the existing listing's MIT-0 publication method. The repository's `LICENSE` reserves distribution rights, so report this inherited platform publication method to the administrator as part of release review. Confirm SkillHub's publisher identity and publication terms before configuring its token. The workflow reads the official SkillHub CLI version, archive URL, and checksum from that same source configuration and verifies the archive before installation.

The official SkillHub CLI archive was checked on 2026-10-07: version `2026.8.5` includes `login`, `publish`, and `verify`, and `release.toml` pins its SHA-256 digest. The platform's publication guide says `slug`, top-level `version`, and `displayName` are required, while `license` is recommended rather than mandatory. The SkillHub ZIP contains the required top-level version. The workflow checks the three commands before trying to authenticate.

To retry one platform from an existing Release, open **Actions → Publish Skill Channel → Run workflow**, enter the existing `vX.Y.Z` tag and select only the failed platform. The selected job compares the Release's four ZIPs with a temporary trusted-source build and submits only the selected channel. If an exact ClawHub version already exists, the job stops for content review instead of overwriting it. SkillHub runs its documented exact-version ZIP verification first; a signed matching version is recorded as `already_verified`, and any uncertain result stops. Before a SkillHub retry, also check its dashboard for an existing or pending submission and select the confirmation checkbox only when none exists; the workflow refuses a SkillHub retry without it. Do not use **Re-run jobs** for SkillHub: a rerun is rejected because it reuses the old confirmation. Start a new manual run after checking the platform again. WorkBuddy and Doubao remain manual downloads from the Release. No documented official WorkBuddy expert-package submission API has been confirmed for this integration.

To record channel submission results, import each channel's Actions receipt into the matching verified local release directory. Download the result artifact from that channel's Actions run, keeping the two channels in separate directories:

```bash
gh run download <clawhub-run-id> --repo ai-shifu/skills \
  --name platform-result-<tag>-clawhub --dir "$RELEASE_DIR/receipts/clawhub"
python3 scripts/release.py record-channel "$RELEASE_DIR" \
  --result "$RELEASE_DIR/receipts/clawhub/platform-result.json"
gh run download <skillhub-run-id> --repo ai-shifu/skills \
  --name platform-result-<tag>-skillhub --dir "$RELEASE_DIR/receipts/skillhub"
python3 scripts/release.py record-channel "$RELEASE_DIR" \
  --result "$RELEASE_DIR/receipts/skillhub/platform-result.json"
```

Use the published `vX.Y.Z` tag for `<tag>`. `record-channel` checks the receipt's channel, source commit, version, tag, and archive hash against the candidate before updating `release-report.json`. It never submits again. `submitted` and `pending_review` become `published`, retaining `submission_status`; this records accepted upload rather than independent listing or fresh-install verification. `already_verified` becomes `verified` only for the remote exact version that matched the Release ZIP. `failed` and `needs_review` retain those states in the report. Read `release-report.json` and report each channel's actual state, alongside any recorded manual WorkBuddy and Doubao results.

From the repository root:

```bash
cd tools/ai-shifu-skill-release
python3 scripts/release.py --help
python3 scripts/release.py build --skill-name ai-shifu-course-creator
python3 scripts/release.py verify dist/<release-id>
```

Use the exact release directory printed by `build`, not a guessed latest directory. These commands do not upload packages. The standard working directory is the tool directory, so the default output is `tools/ai-shifu-skill-release/dist/` within the repository. `--output` remains relative to the caller's working directory; when invoking the script from the repository root, use `--output tools/ai-shifu-skill-release/dist` for the same location.

The WorkBuddy entrypoint, `channels/workbuddy/build-zip.sh`, invokes the same all-channel builder. Its default output is the tool's `dist/`; `DIST_DIR` overrides it. It does not implement separate packaging logic.

To prepare the six GitHub Release attachments from a candidate built with an exact source commit, without creating a Release:

```bash
python3 scripts/release.py github-release dist/<release-id> \
  --tag vX.Y.Z --commit <full-source-commit-sha> \
  --prepare-only --output preview-assets
```

To prepare an optional formal draft locally after creating its version tag, use the same mode as Actions' `preview_type=draft`:

```bash
python3 scripts/release.py github-release dist/<release-id> \
  --tag vX.Y.Z --commit <full-source-commit-sha> \
  --draft-only --notes-output release-notes
```

`--draft-only` verifies that the formal tag points to the package source commit, uploads and checks the six attachments, and leaves the Release unpublished for human review. It refuses an already-public Release. Normal automatic publication omits this flag, verifies the same tag and attachments, and publishes the Release. A retry of an already-public matching Release verifies it without modification. `--preview` is available only with `--prepare-only` for artifact previews of unmerged source. The legacy `--draft-preview-tag` option remains for test drafts, which must never be published or used for platform submission. Run `github-release --help` for the options.

## Release Notes and Changelog

Generate release notes for a verified, pinned release directory without creating a Release or opening a PR:

```bash
python3 scripts/release.py notes dist/<release-id> --output release-notes
```

Use `--preview` for an unmerged development commit, `--base-ref <tag-or-commit>` to select an explicit ancestor, and `--github-repo owner/name` when the source URL is a local checkout. Source history comes from the repository and full commit SHA recorded in `release.json`, independently of the caller's working directory. The default range starts after the previous published formal Release in that commit's history; the first release includes the initial history. Preview tags, drafts, prereleases, and unrelated branches do not become the default base. The command fetches complete history and follows GitHub API pagination. A missing history or API result fails collection rather than silently shortening the changelog.

A local Git source without `--github-repo` supports an offline preview using local version tags and commit subjects. Its snapshot records `metadata_source: git-subjects` and `pr_metadata_verified: false`, and the Markdown identifies the unverified metadata. Supply the actual GitHub repository to collect authoritative PR titles, authors, and merge times for publication.

The complete changelog includes every merged PR in the range once, grouped in this fixed order:

`feat → fix → perf → refactor → docs → test → build → ci → chore → revert → other`

Groups appear only when nonempty. Within a group, PRs appear by merge time descending, then PR number descending. Historical scope prefixes and breaking-change markers are supported, `feature` is treated as `feat`, and unknown or absent types appear in Other Changes. Direct commits and unmerged preview changes appear separately. PR trial builds and notes retain Actions' synthetic merge commit as their source pin; the preview also includes the unmerged branch commits reachable through that merge, so reviewers see the proposed changes. Formal release notes continue to follow first-parent integration history. Sorting does not call a model or remove maintenance PRs.

The output directory contains `release-notes.json`, with the pinned range, PR facts, collection status, and reproducibility fingerprint, and `release-notes.md`, with the rendered Release body. The reader-facing body starts with `AI-Shifu Skills Release vX.Y.Z`, then the complete typed changelog and, when a prior baseline exists, the Full comparison link. Source SHA, collection status and PR count, and base details remain in the JSON rather than becoming prose in the Release; generic channel-package descriptions are omitted. First releases retain the Initial release label, and preview, test-draft, and unverified-offline warnings remain visible where applicable. Inspect both files before publication. `github-release --prepare-only --output preview-assets` saves the same files under `preview-assets/notes/`; they are excluded from the six package attachments. To save the notes while creating a Draft or formal Release, pass `--notes-output release-notes`. The release workflows upload that directory as a separate Actions artifact and display the body in the job summary.

Draft reruns compare the expected generated body with the saved Draft. A mismatch requires `--refresh-notes`; refreshing replaces only the marked generated section and preserves text outside it. A legacy Draft without generated-section markers also requires an explicit refresh. Published Releases are checked without rewriting their body. Collection and body verification must pass before a formal Release can be published.

## Build and Verification Contract

The release trust chain is: a commit anchors the source, deterministic builds make package contents reproducible, a hash ledger detects changes, and publication preflight rejects stale candidates.

1. **Pin the source.** Shallow-fetch remote `main` or the explicitly requested full commit SHA into a temporary repository and export the skills, channel templates, and `release.toml` from that same commit. Local skill branches, uncommitted edits, runtime `.env` files, and update caches are not build inputs. Committed `.env.example` templates are retained in standalone packages.
2. **Render channel variants.** Generate the four packages from that export. Preserve Skill bodies, apply allowlisted frontmatter changes, and select the files for each host. WorkBuddy wraps the course creator and learning report declared in its plugin template. Doubao wraps the course creator, learning report, and course direction advisor. Each channel collects its declared skills from the same source commit.
3. **Write deterministic archives.** ZIP entries are sorted and use fixed timestamps. Identical inputs produce identical archive bytes.
4. **Record hashes.** Derive `release_sha256` from seven artifact digests in the fixed channel order: ClawHub directory and ZIP, SkillHub directory and ZIP, WorkBuddy ZIP, then Doubao directory and ZIP. The release directory is `dist/<skill>-<version>-<commit-prefix>-<artifact-prefix>/`.

`verify` independently recalculates directory and ZIP hashes, verifies the canonical ClawHub `SKILL.md` against its source hash, compares channel contents byte for byte against their permitted variants, and checks the combined release hash and directory name. Directory hashes include paths, modes, and contents. Secret-pattern scanning and ZIP path checks also apply.

For all four current channels, `verify` resolves local Markdown links, images, heading anchors, backticked reference paths and helper invocations against the final ZIP. It checks the learning report's live-data references in the packaged course creator. A broken reference reports its channel, document and destination. Fenced examples, HTML comments and generated course or report filenames are outside this check. Historical WorkBuddy packages without a channel guide retain the two original standalone references only in their byte-verified access guide. Both native guides are checked against the source commit before manual submission planning.

The Doubao ZIP contains one remote AI-Shifu MCP connection, three Skills, and a 512×512 plugin icon. The root `mcp.json` declares the production Streamable HTTP connection. The `com.doubao` extension in `plugin.json` supplies its matching display information. Doubao handles OAuth with dynamic client registration. The package contains no authentication headers, API keys, or local device-login client.

The creator Skill uses the same local workspace and image helpers as the native WorkBuddy package. The Doubao build uses the pinned channel guide for `references/platform-access.md` and selects the Doubao browser instructions. The learning-report Skill uses that connection for live data and retains its offline renderer. Local authoring, topic selection, and reports from supplied data work without an AI-Shifu account. Verification checks the connector, the original source manifests, the packaged subset and access guide, the Skill metadata, the icon, and the platform archive limits. Skill bodies are unchanged.

The package follows Doubao's [plugin overview](https://open.doubao.com/document/plugin-docs-center/getting-started/what-is-plugin), [manifest requirements](https://open.doubao.com/document/plugin-docs-center/reference/generic-plugin-protocol-fields), [Skill requirements](https://open.doubao.com/document/plugin-docs-center/build/mcp-server-development/plugin-development-spec/skill-development), and [MCP Server requirements](https://open.doubao.com/document/plugin-docs-center/02-mcp/01-mcp-server/integration-and-development-spec).

The current `release.json` contract is **schema 6**. Schema 5 and older candidates must be rebuilt for this automation workflow. Loading a release for publication always runs verification first.

`check` and `publish` use `git ls-remote` to compare the current remote `main` commit with the candidate's recorded source commit. If remote `main` has advanced, rebuild. This still applies when a commit only changes tools in the shared repository.

Builder provenance now records the enclosing `ai-shifu/skills` repository, commit, and worktree status. Those fields are informational and do not feed the artifact hash. The tool also works outside Git, with unavailable provenance recorded as null.

## Version Changes

The primary skill's `skills/ai-shifu-course-creator/SKILL.md` version is the only version source. All four channel versions derive from it. The tool has no independent release version. Companion skills without their own versions are traced by the source commit and content hashes.

```bash
python3 scripts/release.py bump --skill-name ai-shifu-course-creator \
  --skill-version <X.Y.Z>
```

`bump` creates a source-repository branch in a temporary clone, changes the frontmatter version without changing the skill body, pushes the branch, and opens a PR with `gh`. Release PRs follow the [version-bump title requirement](SKILL.md#upgrade-the-skill-version). It does not edit the current checkout or merge the PR. A human must merge before `build` can read the new version from remote `main`.

Options include `--level major|minor|patch`, `--draft`, and `--no-pr`. With `--no-pr`, or when `gh` is missing, the branch is still pushed but PR creation is left to the operator.

## WorkBuddy-only release

After the WorkBuddy packaging changes are merged into `main`, confirm the next expert version against the published and pending versions of the existing expert. From this tool directory, build the ZIP at the approved source commit:

```sh
python3 scripts/release.py build-workbuddy \
  --source-ref <merged-commit-sha> --expert-version <X.Y.Z>
```

The command verifies the ZIP and writes `workbuddy-release.json` with the source commit, embedded skill version, expert version, and archive SHA-256. Upload the ZIP from `artifacts/workbuddy/` through **Update version** on the existing AI-Shifu expert in the WorkBuddy Open Platform. The shared skill version comes from its source `SKILL.md`. This command builds the WorkBuddy archive using the production MCP endpoint in the committed `release.toml`.

## WorkBuddy connection previews

Use a verified B1 release as input. The preview command accepts an HTTPS endpoint and creates a new ZIP outside the release directory. It does not contact a marketplace. Run it from this tool directory:

```sh
python3 scripts/release.py mcp-preview /path/to/verified-release \
  --endpoint https://staging.example/api/mcp --output /tmp/workbuddy-preview.zip
```

Import the preview in a WorkBuddy configuration where `ai-shifu` is available for testing. The preview keeps that connector ID, and the test site must allow its desktop OAuth callback.

## Release Outputs

| Output | Purpose |
| --- | --- |
| `artifacts/clawhub/ai-shifu-course-creator/` | ClawHub upload input |
| `artifacts/clawhub/*.zip` | ClawHub archive for review and retention |
| `artifacts/skillhub/ai-shifu-course-creator/` | SkillHub upload input |
| `artifacts/skillhub/*.zip` | SkillHub archive for review and retention |
| `artifacts/workbuddy/workbuddy-ai-shifu-<version>/` | Expanded WorkBuddy package for review |
| `artifacts/workbuddy/*.zip` | WorkBuddy plugin upload |
| `artifacts/doubao/doubao-ai-shifu-<version>/` | Expanded Doubao plugin package |
| `artifacts/doubao/*.zip` | Doubao submission ZIP |
| `release.json` | Source commit, versions, builder provenance, and SHA-256 ledger |
| `release-report.json` | Channel preflight, publication, and failure status |

A change to a plugin shell changes the release hash even if the source commit stays the same, preventing accidental reuse of a different candidate's directory.

## Automated Publication

First verify and run preflight against the exact candidate:

```bash
python3 scripts/release.py verify dist/<release-id>
python3 scripts/release.py check dist/<release-id> --target all
```

`check` checks authentication, source freshness, and registry dry runs without uploading. It writes `release-report.json`. Automated targets are `clawhub`, `skillhub`, or `all`. GitHub Release delivery is separate from registry publication.

After reviewing the candidate and obtaining explicit publication authorization:

```bash
python3 scripts/release.py publish dist/<release-id> --target all --execute
```

Publication repeats authentication and dry runs. If any selected target fails preflight, no selected target is uploaded. Upload results are recorded independently. After a partial upload failure, use the same immutable release directory to retry failed targets; do not rebuild unless the source has advanced. `published` means the upload was accepted, not that platform review or a fresh installation was independently verified.

## Manual Channels

WorkBuddy and Doubao require manual uploads:

```bash
python3 scripts/release.py manual-plan dist/<release-id> --target all
python3 scripts/release.py record-manual dist/<release-id> \
  --target workbuddy --status submitted --url <platform-page-url>
```

Use `doubao` for the other manual targets. Valid states are `submitted`, `verified`, and `failed`. `submitted` and `verified` require a platform URL; only a failure without a platform page can omit it. Do not label a submission as independently verified without supporting evidence.

The Doubao plan lists the embedded Skills, three suggested tasks, and runtime checks. For a native MCP package, `manual-plan` fetches the recorded source commit after checking remote `main`. It checks the channel profile and platform access guide against that commit before writing a plan. Use candidates built from a trusted repository. Doubao submission plans require `plugin-v4`. Keep the original release files intact.

Confirm that the OAuth server allows Doubao's exact HTTPS callbacks and keeps its dynamic client IDs valid. In Doubao, test an offline sample lesson and the bundled synthetic report before authorizing. With an isolated creator account, check the connected account, list courses, read aggregate learning data, and save and read back a new unpublished draft. Check that denied access stops online work. Keep publication tests limited to a dedicated course with explicit permission.

For [store review](https://open.doubao.com/document/review-and-publish/store-listing/plugins/overview), provide an accessible Feishu evaluation report and 5–10 test prompts for each Skill. Supply a long-lived test account with course permissions, sample records and usable credits through the platform's designated private channel. Keep credentials out of the package, public reports and prompts. Record only observed results after client testing.

## Configuration and Channel Assets

`release.toml` owns publisher identity and non-secret channel settings. Builds and channel submissions read the configuration committed with the release source, including when an older release is retried with newer runtime code. Channel profiles and templates retain their native formats and are referenced by the configuration. See [Publishing Environment](references/publishing-environment.md) for fields, local overrides, and legacy-source compatibility.

- WorkBuddy reads `author.name` and `author.email` from the packaged `.codebuddy-plugin/plugin.json`. The build fills the source template's placeholders from the committed `release.toml` at the same source revision. GitHub Actions and local builds use that one file; no publisher repository variables are needed. The name and email are public in the package, so review changes to this file in a PR. The build fails if either value is missing or is a placeholder.
- ClawHub preserves the exported `SKILL.md` unchanged. Its slug and display name are CLI arguments. SkillHub only adds or replaces `slug` and `displayName` in frontmatter.
- The WorkBuddy expert selects `transport: mcp` and declares its provider in `.mcp.json`. Both native hosts select the same shared files and omit standalone CLI dependencies. Each supplies its complete `references/platform-access.md` from the pinned channel template. WorkBuddy records the SHA-256 of the guide configured by `channels.workbuddy.platform_access`. Historical revisions without this setting retain their original guide and manifest. The approved plugin version-management field is package metadata. The plugin template's `skills` list selects the companion skills and verification compares their contents with the source manifest.
- `channels/doubao/profile.json` owns the plugin identity, privacy policy URL, Skill display labels, and manual test instructions.
  - The source profile selects the format. `plugin-v4` requires Chinese and English display names and descriptions for the plugin and its MCP server. It checks display byte limits, name spacing, reserved terms, local Skill links and the 8 MiB expanded size limit against the [Doubao review guide](https://bytedance.larkoffice.com/docx/DkzedckApoWcIKxG6EFcJAMtnvb). Historical `plugin-v3` packages use Chinese MCP metadata. Historical `plugin-v1` and `plugin-v2` releases remain Skill-only. Profiles without a format use the historical partner workspace.
  - Skill names and descriptions come from source frontmatter. `channels/doubao/avatar.png` supplies the plugin icon, and Skills inherit it. The first two test instructions do not require uploaded material. The third uses supplied material. The learning-report Skill remains embedded and requires separate testing. The retained `workspace` template serves historical partner builds only. New plugins do not include it.
- `channels/avatars/expert.png` is the shared 512×512 avatar. WorkBuddy includes it through the build. Preserve the relative `channels/workbuddy/avatars` symlink.

Engineering prose is English. Chinese channel prompts, display copy, platform enums, matching rules, and their test fixtures are intentional and must retain their behavior.

## Tests and Maintenance

From this tool directory:

```bash
PYTHONPATH=scripts python3 -m unittest discover -s tests -p 'test_*.py'
```

The repository CI runs these tests separately from the business-skill tests. Release tests import the dedicated `ai_shifu_release` package. Tests use temporary Git repositories and mocked external publication commands, including offline GitHub fixtures for release-note collection. Do not run live `bump` or `publish` operations to validate a code migration.

Maintain the executable code, channel assets, and [release skill](SKILL.md) here. Root README files provide the repository-level entrypoint; this README owns the detailed tool guide. Existing release artifacts, credentials, local agent state, and the old project's Git history are not part of the migration.
