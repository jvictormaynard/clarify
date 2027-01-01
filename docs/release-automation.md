# Client release automation

Ordinary CI validates source. It does not publish a desktop release or upload an
iOS app. Release preparation authorizes a selected source and version. A desktop
candidate is built once, accepted on each platform it includes, then published
by a separate action.
TestFlight is the production-identity iOS candidate. App Store work reuses its
exact Apple build ID through a verified manual handoff.

Use the section for the current task. Start with [development](#desktop-development)
for local tests, [version planning](#choose-a-desktop-version) for a release
decision or [status](#reference-and-local-checks) for an existing candidate.
Desktop commands run from the root. On Windows substitute `py -3` for `python3`.

## Activation

Set `CLARIFY_DESKTOP_RELEASE_PROMOTION_ENABLED=true` or
`CLARIFY_MOBILE_RELEASE_PROMOTION_ENABLED=true` to enable candidate dispatch for
the selected platform. The existing `CLARIFY_RELEASE_PROMOTION_ENABLED=true`
enables both. Unset and false values leave promotion inactive.

Preparation requires `CLARIFY_RELEASE_PREPARATION_TOKEN`, restricted to this
repository with Contents and Pull requests write access. It must create PR events
that start normal CI. There is no fallback to `GITHUB_TOKEN`. Keep credentials out
of inputs, reports and artifacts. Promotion uses its scoped `GITHUB_TOKEN` to
create immutable tags and dispatch a candidate build.

Before granting write access to more contributors or enabling desktop releases,
review these controls together.

1. Keep the [desktop tag ruleset](https://github.com/jvictormaynard/clarify/rules/30992362)
   active for `v*` and `desktop-candidate-*`. It blocks updates and deletions.
   Creation still needs a separate restriction. Verify that only authorized
   promotion and publication identities can create the corresponding tags.
2. Keep the signing key `CLARIFY_UPDATE_SIGNING_KEY` in the protected
   `portable-updates` environment. Allow candidate tags there only after the
   creation restriction is in place. Remove legacy `v*` access when no older
   builds need it. Never grant branch access to this key.
3. Confirm `desktop-publication` accepts only `main`. Keep publication disabled
   until an accepted candidate is ready.

The key must match the packaged Ed25519 pin. Preview builds use `desktop-preview`
and have no update key. The build has Contents read permission, plus the existing
OIDC/attestation permissions. It cannot create releases or tags.

Publication uses a separate protected `desktop-publication` environment and runs
from `main`. Its separate `CLARIFY_RELEASE_PUBLICATION_ENABLED` variable must be
exactly `true`; unset/false blocks the job and command. Configure protection and
restrict trusted source branches before activation. Only that job has Contents write permission. It has no signing key,
OIDC permission, dependency installation, Settings build, packaging or signing
step. It needs the runner's existing `gh` and OpenSSL verification tools. It
checks out trusted publisher code, then treats candidate downloads only as data.
No credentials or signing fallback is available.

The direct Xcode TestFlight path keeps the working app, keyboard and activity
signing contracts. Signed delivery uses the `ios-testflight` environment;
unsigned branch validation uses `ios-validation`. Apple secrets stay out of the
App Store handoff. EAS provisioning and OTA updates are not part of this contract.

Before pushing an older `codex/ios-testflight` branch, bring its workflow forward
through an authorized Git change. GitHub evaluates workflows from the pushed ref;
old branch workflows can still have their old upload trigger.

## Desktop development

Run `python3 scripts/locked.py scripts/release_delivery.py desktop-dev` locally. Keep the report
with the test result. It identifies the commit, observation time, packaged
version and whether the checkout is dirty. Commit changes to reproduce them
exactly. Test as often as needed without bumping versions or creating tags.
Use **development → candidate → stable** for normal delivery.

## Desktop preview

Preview is optional. Use it only to share a disposable build without an update feed.

Dispatch **Desktop Release** on a branch with `action=build-candidate`,
`channel=preview` and that dispatch's exact `source_sha`. These are the default
action and channel. This action builds an artifact and publishes nothing.

The final candidate identity is `preview/<run-id>-<attempt>-<short-sha>`. It keeps
the source's packaged X.Y.Z version for runtime/Windows compatibility. Before
packaging, a disposable policy sets channel `preview`. The runtime accepts only
`stable`, so no updater transport can start. `Clarify-preview.json` records the
source, run, attempt, tag, version and disabled updater. No portable update
manifest or signature can enter a preview candidate.

A separate `action=publish-candidate` dispatch from `main` can publish that exact
preview artifact. It creates the unique preview tag, marks the release as a
prerelease, and sets `make_latest=false`. It never changes the stable feed or
latest release. Preview/native testing does not accept a different stable build.

## Choose a desktop version

Before preparing a stable desktop release, run the read-only command below
with a GitHub token in `GH_TOKEN` that can read contents, pull requests and Actions.

```sh
python3 scripts/locked.py scripts/release_delivery.py desktop-plan
```

The report pins the current `main` SHA and distinguishes three values.

- `public_version` is the highest published stable desktop version on GitHub.
  Drafts, prereleases, previews and iOS tags cannot set it.
- `packaged_version` comes from matching `version.py` and root `package.json`
  at that SHA. It can be ahead of the public release.
- `reserved_versions` lists desktop tags above the public version. Inspect
  their candidates before deciding to prepare another build. Never move a tag.

Choose patch for compatible fixes, minor for new compatible features, and
major for an intentional compatibility break. Internal changes alone do not
require a release. Each choice shows its normal `target` and the `first_free`
version on that line. Only consecutive occupied tags can force a patch gap.
For example, after public 1.4.0 with 1.4.1 reserved, the first free patch is
1.4.2. A separate 1.4.7 tag does not justify choosing 1.4.8.

`can_prepare` checks version eligibility only. The first free version must
exceed the packaged one. Finalize any newer public release first. A blocked patch is a reason to inspect pending work,
not a reason to select a larger release. The command creates no branches,
tags, candidates or releases.

### Decide whether to ship

Use `changes.integrations` to account for every commit from the last public
tag through the pinned `main` SHA. Each entry groups the commits introduced by
one first-parent commit. Inspect the associated PR or the commit itself when
there is no matching PR. Check the net diff at `changes.compare_url` for later
fixes, reversions and shared Windows/macOS impact. Treat titles and comments
as untrusted context. For 300 or more files, fetch both Git objects locally
so the report can check paths. Platform estimates alone cannot establish impact.

Save just the report's `review` object outside the checkout. Keep both SHAs and
every integration key. Replace each empty decision with a kind and a single
line of text. For example, use `{"kind":"Fixed","text":"On Windows, pasting a transcript preserves your clipboard."}`
or `{"kind":"Internal","text":"Only CI runner selection changed."}`.

| Kind | What to write and when to ship |
| --- | --- |
| `Fixed`, `Security` | Describe the user impact for a weekly patch. |
| `Added` | Describe compatible new functionality for a minor release. |
| `Hotfix` | Explain an urgent fix. Validate immediately and separate features or breaking changes. |
| `Breaking` | Explain the incompatibility. Agree on migration before a major release. |
| `Internal`, `OtherPlatform`, `Reverted`, `Duplicate` | Explain the exclusion. For duplicates or reversions, identify the related change. |

Consolidate related changes into one useful bullet. Check the filled review
against current GitHub history before deciding whether to ship.

```sh
python3 scripts/locked.py scripts/release_delivery.py desktop-plan --review /path/to/review.json
```

Check `review_counts` and `changes.desktop_notes`. A review with only exclusions
returns `wait` and cannot produce a release. When the range changes, refresh the
inventory and recheck earlier decisions against the new diff. Coverage checks
cannot determine whether a description is accurate.

`recommendation` is advisory. For `finalize`, record the published version.
For `inspect_candidate`, use `status` on the preparation SHA. Check `ci` and
`publication_blockers` separately. The report cannot approve artifact bytes,
native checks or publication. It runs on demand without scheduling CI.

## Prepare a desktop release

1. Complete the history review above and check main CI. Resolve any pending
   preparation, version reservation or finalization first.
2. Run **Release Preparation** on `main` with `component=desktop`, the chosen
   `first_free` version, empty `build` and the review scope and limits in `notes`.
   In `evidence` supply a JSON object with `report_url` (a link to the review),
   `public_version` and the validated `review` object. All fields are visible
   in the public repository. Keep sensitive data out of notes and exclusions.
   Preparation rechecks the range, decisions and version before writing.
3. Review the draft `release-preparation/vX.Y.Z-<12-character-base-sha>` PR.
   Only `.github/release-intent.json` can change. Review the public notes,
   scope and notices. Run the [local preflight](#reference-and-local-checks)
   on the prepared source. A maintainer can review and merge their own PR.
   Promotion requires canonical CI and full desktop coverage on the merge.
   Later unrelated merges cannot change this source.
4. Enabled promotion creates the immutable annotated
   `desktop-candidate-<full-merge-sha>` tag and dispatches **Desktop Release**
   on it with `action=build-candidate`, `channel=stable` and exact `source_sha`.
   Check existing runs before any manual dispatch on that protected tag.
   Both platform jobs stage X.Y.Z in their disposable checkouts. The candidate
   has the final runtime version and update identity, without reserving `vX.Y.Z`.
5. If acceptance fails, merge the fix and prepare the same eligible version
   again. Each source gets its own candidate tag. Record fresh acceptance for
   the exact new artifact. A changed public baseline requires fresh review.
   Existing candidates built on legacy stable tags keep their original checks.

### Public desktop release notes

The publisher uses only the public decisions from the authenticated candidate
for its change list. Exclusion reasons, PR titles, preparation scope and pending
changelog entries stay out of the release body. Desktop contributors can skip
changelog edits. To reproduce the body from a stable tag, including older tags
that store their notes in the changelog, run the following command.

```sh
python3 scripts/locked.py scripts/release_delivery.py notes --tag vX.Y.Z --output release-notes.md
```

## Build, accept and publish a desktop candidate

[Desktop Release](../.github/workflows/release.yml) defaults to
`action=build-candidate` and `channel=preview`. Select stable explicitly.
A tag push alone cannot publish a release.

Windows and macOS package in parallel with the final channel and version.
A separate job verifies and seals their outputs from the same run and attempt.
Stable candidates use the authenticated Settings browser result from CI.
Previews run the browser suite during packaging. Both retain locked
dependencies, current audits, packaged Settings smoke and payload verification, frozen
portable replacement/recovery smoke checks, licenses, merged runtime SBOM,
pinned Qt/SoX sources, checksums, signed stable update metadata and provenance.
New previews and stable versions after v0.18.0 include `Clarify-macos-arm64.zip`
and its `.sha256` file. A GitHub-hosted Apple Silicon runner builds the app,
checks both Mach-O executables and the app signature after extracting the ZIP,
and runs an isolated packaged Qt startup check. The ZIP includes the app,
licenses, Qt and dependency notices, and a macOS SBOM. The macOS job has read-only
repository access. Its inputs join the Windows assets before sealing and
attestation. If a retry requires a new attempt, rerun all jobs so both platform
builds have the same run and attempt.

`Clarify-candidate.json` records schema, repository, workflow, build job, exact
source SHA/ref, run ID, attempt, channel, version, final tag and every allowed
asset's SHA-256 and size. One artifact named `desktop-candidate-<run>-<attempt>`
contains this manifest and exactly those assets. Its immutable artifact ID and
`sha256:<hex>` digest appear in the run summary. Provenance covers the manifest
and every asset. Build outputs and candidate artifacts are never overwritten.

Use `desktop_assets` in [release_delivery.py](../scripts/release_delivery.py)
for the exact inventory by channel and version. The
[publisher](../scripts/release_candidate.py) checks archive contents and
pinned source digests. The Windows EXE embeds the Electron shell and its
licenses. Keep personal profiles, local configuration, keys and audio out
of all packages. The [Windows distribution guide](windows-distribution.md)
covers the unsigned EXE and the separate update signature.

### Accept the packaged candidate

1. Download the stable artifact from the exact run and attempt. Compare its
   SHA-256 with the run summary. Check the Windows EXE, Windows ZIP and macOS
   ZIP against the three hashes in the generated schema-3 checklist.
2. Run the [eight native checks](release-readiness.md#required-desktop-checks)
   on **both** platforms. Record observations, limitations and evidence links
   in a maintainer issue or comment. Use a disposable profile and synthetic data.
3. Copy the summary's JSON into exactly one fenced
   `clarify-candidate-acceptance` block in that report. Leave all identities
   unchanged. Record `passed`, `failed` or `not_run` for each check. Every entry
   starts as `not_run`. Only sixteen passes allow publication.
4. Set `checked_at` to the completion time in UTC (`YYYY-MM-DDTHH:MM:SSZ`) and
   `report_url` to the canonical issue or comment URL. Edit the report after
   creating it to include its URL. The check must follow artifact creation and
   precede or coincide with the report update. Both must be within 24 hours.
   Repeat acceptance for a replacement candidate, even at the same version.

Legacy builds produced directly on a stable tag retain schema 2 with
`windows_accepted` and `macos_accepted` (schema 1 for Windows-only builds through
v0.18.0). Both retain `source_sha`, `candidate_digest`, `checked_at` and
`report_url`. These schemas cannot authorize a new candidate tag.

### Publish the accepted files

Dispatch **Desktop Release** from `main` with `action=publish-candidate`, the
same `channel`, exact `source_sha` and `version`, and explicit `candidate_run_id`,
`candidate_attempt`, `artifact_id`, `artifact_digest`. Stable publication also
requires `acceptance` with the exact report JSON without Markdown fences.
Preview omits this field and cannot acquire update metadata.

Before any publication effect, the publisher authenticates the canonical
completed successful producer, workflow path/name, source ref/SHA, current run
attempt, successful build/smoke/seal/provenance/upload steps and immutable artifact
identity/digest. It verifies archive paths and regular files, exact manifest
inventory, hashes and sizes, portable ZIP contents, pinned SoX source, checksums,
provenance source/signer and stable Ed25519 metadata against the trusted pin.
For macOS, it also checks the ZIP checksum, required contents and packaged app version.
It repeats producer/byte/tag/state checks after verification. Stable also repeats
reviewed-source and exact canonical CI checks and rejects a superseded version.

Publication uploads the existing bytes once into a draft. After checking
every remote asset's state, hash and size and rechecking the maintainer report, the
publisher creates the immutable `vX.Y.Z` tag at the candidate SHA and makes
the release public and latest. Preview remains a prerelease and never becomes
latest. The publisher downloads and hashes published assets. A matching,
complete release is verified and left in place. If publication stops between
tag creation and publication or leaves a partial draft, inspect that state.
Never move the tag, overwrite assets, retry uncertain uploads or re-sign.
Verify the published tag and source, downloaded hashes, provenance and latest
status before finalizing. Use temporary storage. Replacing an installed app
requires separate authorization.

### Record a published desktop release

Run **Release Preparation** on `main` with `component=finalize-desktop` and
the published version. Leave other inputs empty. Review and merge the draft
that updates `version.py`, root `package.json` and `CHANGELOG.md` together.
The date comes from GitHub publication and the comparison starts at the
previous public tag. This PR cannot trigger another candidate. For reviewed releases,
finalization inserts the same public bullets into the current changelog,
preserving pending mobile and newer entries. Check for duplicate manual notes.
The next preparation waits for the recorded version.

## Intent and canonical CI

`scripts/release_delivery.py` owns reviewed preparation and source authorization.
The exact intent fields are `schema` (integer `2`), `component`, `version`,
`base_sha`, `notes` and `evidence`. Duplicate and unknown fields fail. Desktop
evidence contains `report_url`, `public_version` and `review` for new candidates.
Mobile evidence contains the reservation fields below and can include the
internal testing choice.

Release checks authenticate canonical `jvictormaynard/clarify`, workflow name
`CI`, path `.github/workflows/ci.yml`, completed successful main `push`, exact
source SHA, and one completed successful `CI required` and repository policy job.
A green aggregate alone does not prove release coverage. Release consumers require
all jobs in `ci.tasks.release_jobs(component)`, through the authenticated main
coverage receipt from `ci.evidence.release_coverage`. That receipt covers selected
successful jobs and any strictly authenticated reused PR coverage. Missing receipts
or incomplete target coverage block the release. Policy is a separate gate.
Component job names and their graph remain owned by ordinary CI.

Reviewed preparation additionally requires one exact merged PR, canonical
branch/title, maintainer merge and metadata-only source comparison. Promotion,
stable candidate start and publication require the exact reviewed source to remain
reachable in canonical main. Later unrelated merges do not invalidate it. Existing
version, tag, supersession, candidate acceptance, hash and provenance checks still
apply. Promotion never moves a tag, and publication never rebuilds accepted bytes.

Enabled **Release Promotion** handles only a dedicated preparation merge. It
creates the immutable tag and dispatches `action=build-candidate, channel=stable`
for desktop, or `mode=testflight` for mobile. Mobile preparation can select internal
testing in its reviewed evidence. Promotion verifies that CI proof before
tagging and dispatches the internal build when eligible. Desktop publication
uses its separate workflow action. Ordinary merges with an old intent are inert. Existing runs prevent
a second automatic dispatch. Desktop releases share a serialized queue. An
overflow cancellation is an open gate and needs inspection before a manual run.

## Prepare a TestFlight build

Inspect Apple's existing builds, processing uploads, pending submissions and
other reservations before selecting an unused build number. Choose a number
greater than both the highest reservation and checked-in build. `mode=status`
reads all pages of builds, uploads, store versions and review submissions from
App Store Connect. Check the reported build numbers against Git tags, pending
preparation PRs and any other reservations before you select the next one.
Preparation neither queries Apple nor reserves a build there.

Check the version available to customers on the App Store. Use it as
`public_version` and choose its next patch, minor or major release. For example,
if the store offers 0.14.0, prepare 0.14.1 for a fix or 0.15.0 for new features,
even if TestFlight has 0.18.0. Keep the same target version across test builds.
Each build number must exceed every uploaded or reserved build across versions.

Run **Release Preparation** on `main`, select `mobile`, stable `version`, decimal
`build`, scope in `notes`, and this exact evidence:

```json
{
  "build": "<selected unused build>",
  "public_version": "<current public App Store version X.Y.Z>",
  "highest_build": "<highest existing or reserved build>",
  "pending_builds_checked": true,
  "checked_at": "<UTC YYYY-MM-DDTHH:MM:SSZ>",
  "report_url": "https://github.com/jvictormaynard/clarify/issues/123#issuecomment-456"
}
```

For an authorized internal TestFlight build, add `"internal_testing": true`
to the evidence before review. Omit the field for strict testing. The inventory
check must be within 24 hours at preparation. Recheck reservation
conflicts before merge. The metadata-only PR changes `mobile/app.json` and the
schema-2 intent. Its reviewed merge and exact green main CI permit an immutable
`ios/vX.Y.Z-buildN` tag. App, keyboard and activity versions/builds derive from
that identity. Signed TestFlight dispatch uses the tag, exact SHA and
`mode=testflight`. Branch `mode=validate` is unsigned simulator validation and
cannot install signing credentials, archive a production IPA or upload it.
Direct Xcode remains the signing owner. Validation is the default.

For an explicitly authorized internal test, `internal_testing=true` reuses the
successful canonical main CI at the exact source SHA. The gate requires a
completed successful main CI attempt, its required aggregate, Expo Doctor and
native steps, including the installed-keyboard fixture with two fresh activation
attempts. When main reused either task, the main receipt identifies the tested
PR attempt and the upload gate verifies those steps in that attempt. Reuse
requires successful installed-keyboard coverage. The upload retains a receipt with the
source, CI run, attempt and job IDs. It omits repeated JavaScript, Expo Doctor,
Swift, UIKit and installed tests, and the full app UI run. Ordinary CI retains
both app profiles and the unsigned build. Dependency installation and patches,
prebuild, Pods, native source verification, signing, IPA verification, upload
history guards, Apple availability checks and candidate sealing still run. The
retained testing-scope receipt records incomplete full app acceptance; this mode
does not establish App Store acceptance. The known automatic-return defect is
explicitly retained: when the origin is `unknown`, the test requires a consumed
nonce, a failed automatic return and the visible container before switching apps
manually. Other failures still fail delivery. The default upload keeps both
automatic-return assertions and all tests.

The TestFlight run verifies the signed IPA and both extensions, uploads that
exact IPA, verifies Apple processing and existing internal-group availability,
then seals `verification.json`, confirmed `upload-receipt.json`, availability
receipt and `TestFlight-candidate.json` into
`clarify-testflight-candidate-<run>-<attempt>`. The summary records artifact ID
and digest. Evidence is retained for 90 days. Signing credentials and upload
private keys are cleaned on success or failure.

The existing upload guard reads all prior runs/attempts. A successful upload
resumes only processing/group availability. A failed, cancelled or unknown
upload is uncertain and blocks another upload. Inspect Apple and use
`mode=status` or `mode=availability`; do not rebuild or reupload to hide a gap.
Only runs whose gates prove no upload in every attempt can be replaced safely.
An availability-only recovery does not manufacture a complete signed producer.
Retain the original identity and reconcile evidence manually if necessary.

## Manual App Store promotion

**iOS App Store handoff** is manual and read-only against Apple. Dispatch the
reviewed tag with exact source SHA, successful TestFlight run/current attempt,
explicit evidence `artifact_id`/`artifact_digest`, exact Apple build UUID and
`action=prepare-submission` or `prepare-release`. No new binary is built or
uploaded. The handoff authenticates the producer, successful signing/upload/
availability/seal steps, immutable evidence artifact and every receipt hash.
It rejects historical PR179 QA receipts, unsigned validation, stale attempts,
uncertain uploads and an Apple build ID that differs from the verified receipt.

Provide fresh operator readiness for that exact source and Apple build:

```json
{
  "report_url": "https://github.com/jvictormaynard/clarify/issues/123#issuecomment-456",
  "checked_at": "<UTC YYYY-MM-DDTHH:MM:SSZ>",
  "metadata_reviewed": true,
  "native_accepted": true,
  "store_policy_reviewed": true,
  "existing_submissions_checked": true,
  "manual_release": true,
  "store_state": "PREPARE_FOR_SUBMISSION"
}
```

These are operator assertions, not Apple API proof. The report must cover
physical-device acceptance, privacy, screenshots, metadata, export compliance,
agreements, availability and current store-policy decisions, including the
[standing keyboard decision](#existing-keyboard-private-apis). Missing native
acceptance or an unresolved material review finding blocks handoff. The existing,
accepted keyboard implementation alone does not.

`prepare-submission` requires `PREPARE_FOR_SUBMISSION` or `READY_FOR_REVIEW`.
The operator selects this existing build in App Store Connect, chooses manual
release and submits it for review. Record the submission ID and inspect any
existing submission before creating another. `prepare-release` requires
`PENDING_DEVELOPER_RELEASE`; the operator releases that same approved build.
Verify regional public availability separately. The artifact explicitly records
that no Apple mutation or public availability verification occurred. No successful
handoff, upload, TestFlight availability, submission or approval is public-release
proof. A complete producer gap needs reviewed manual reconciliation, never a rebuild.

### Existing keyboard private APIs

João Victor has given standing authorization to retain the existing keyboard
private-API implementation in both TestFlight and public App Store releases:
host-app detection, automatic return to the originating app, and keyboard-height
synchronization. He reports that earlier releases used private APIs without
problems. Treat this as an accepted maintainer decision, not a new approval gate
on each release.

For the same implementation, do not repeat the private-API warning, ask for
permission again, block an otherwise authorized release solely on this basis,
or require a public-API-only replacement. Reopen the decision only for new
private-API behavior, a new Apple validation or review objection, or another
material change to the accepted facts. Report that new evidence specifically.

The store-policy review records this accepted exception; it does not certify
Apple compliance or approval. Keep all other release checks, metadata and native
acceptance requirements, duplicate-submission guards, and verification of actual
Apple review and availability states. Authorization to retain these APIs is not
proof that a submission or public release has occurred.

## Reference and local checks

Inspect a fixed source without preparing, building or publishing it.
Replace `SOURCE_SHA` with its full 40-character commit ID.

```sh
python3 scripts/locked.py scripts/release_delivery.py status --component desktop --source-sha SOURCE_SHA
python3 scripts/locked.py scripts/release_delivery.py status --component mobile --source-sha SOURCE_SHA --json
```

Use local `GH_TOKEN` and the candidate's exact source. This GET-only report
reuses preparation/CI/producer checks and lists candidate identities. The commit
range starts at the highest earlier stable GitHub release for that component;
`--previous-tag` selects another earlier published tag. It includes all repository
commits, not a curated client feature list. No mobile GitHub release means the
baseline is unknown. Payload verification, native acceptance and Apple availability
still require the existing platform verifiers. Suggested actions grant no authority.

The architecture uses T3 Code's pinned
[tested-source/shared-bundle release reference](https://github.com/pingdotgg/t3code/tree/d2d1e4f50ef856f940d91858915368500657b0b7/.github/workflows).
Clarify keeps reviewed preparation, exact canonical CI, native acceptance,
portable update signatures and its direct Xcode signing contracts.

For a stable preparation, use a clean checkout of the draft PR with the
previous public tag available locally. Substitute the proposed version for
`X.Y.Z`. The preflight checks the intent against the packaged version and
renders the proposed changelog in memory. It never updates either file.

```sh
python3 scripts/locked.py scripts/run_tests.py --suite policy
python3 scripts/locked.py .agents/skills/clarify-release/scripts/release_preflight.py --repo . --version X.Y.Z --channel stable --require-clean
git diff --check origin/main...HEAD
```

[CI delivery](ci-delivery.md) defines the remaining checks. Local tests cannot
prove native acceptance, GitHub attestations or Apple availability.

Existing schema-1 intents remain historical release data. They do not authorize
this publisher. After CI changes are merged, use a new metadata-only preparation
with schema 2. Do not reuse acceptance of an older installed executable as
acceptance of the new candidate artifact.
