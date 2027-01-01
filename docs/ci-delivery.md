# Validation and delivery

`CI` is the validation entry point. Pull requests and pushes to `main` run affected
tasks and their consumers. Exact merged PR evidence can satisfy selected components
under the rules below. Sunday runs at 03:17 UTC and default manual runs validate
every component, including the disposable installer lifecycle. On other days
only the dependency audit runs on that schedule. Manual `scope`
can select complete `desktop` or `mobile` validation without publishing.
A merge queue run also validates every component. When `main` has a merge queue
rule, a pull request leaves the native desktop, package, installer and iOS tasks
to the queue, and its plan names them. Without that rule, or when the rules cannot
be read, the pull request runs them itself.
Contribution-branch pushes do not start a duplicate run. Validation does not
publish a desktop or mobile release. Fork PRs need no signing or provider keys.

## Reuse successful PR validation on main

`ci/evidence.py` owns read-only PR evidence authentication. Successful PR
`CI required` emits schema-1 `proof.json`, then uploads it as its last step.
A failed emission or upload fails the aggregate. The proof records CI selection
and results, repository, workflow, run/current attempt, PR number, and the
checked-out synthetic merge SHA, tree and ordered parents. The second parent
must match the PR head. GitHub may report the first parent or the unique
merge base as the PR base. Selection and proof both use the first parent,
so changes already on main do not trigger unrelated jobs.

Canonical main pushes can reuse only selected successful components from the
latest canonical same-repository PR CI, which must be successful and within
24 hours. Authentication
requires one merged nonfork PR, an actual two-parent integration, matching tested
tree and ordered base/head parents, successful `CI required`, and the immutable
artifact ID and GitHub SHA-256 digest. It checks the producer attempt again after
reading the artifact. It does not depend on the run's `pull_requests` array or
confuse the run's PR head SHA with the tested synthetic merge SHA.

Planning uncertainty runs full CI. The main aggregate reauthenticates
the same artifact and recomputes the original plan minus verified coverage;
authentication failure or a changed selection fails the aggregate. Policy always
runs fresh. Mobile and iOS can reuse the successful PR attempt when it tested
the same tree and parents. Internal TestFlight verifies its required steps in
the main run or the PR attempt named by the main receipt. It rejects a missing
step or a changed attempt. Installer remains fresh and uses a package from the
same main run.
After verification, main emits a schema-2 coverage receipt in
`ci-proof-<run>-<attempt>`. It binds the exact Git source, successful direct tasks
and authenticated reused tasks to the canonical producer. Release consumers
authenticate its immutable artifact digest and current successful run attempt.
They require the full target coverage from `ci.tasks.release_jobs`, plus policy
and the aggregate. A green affected run with an untested component cannot authorize
that component's release. Missing or expired receipts fail closed. Main receipts
are retained for 30 days; reusable PR receipts retain their two-day lifetime.

CI control changes (including `ci/`, workflows/actions, scripts, policy tests and
shared classifier inputs) disable reuse for the integration. Changes to the
selector or top-level graph run full CI. An intent-only desktop preparation
requires complete desktop coverage. Recording the release afterwards runs the
mandatory checks without new builds only when the Git blobs differ by the two
version substitutions matching the unchanged desktop intent and the changelog.
Other edits retain normal affected coverage. Direct pushes,
squash/rebase integrations, changed base, foreign/fork PRs and absent or expired
artifacts use the affected plan without PR reuse. Scheduled and manual runs do
not reuse PR proof. Main coverage receipts cannot substitute
for reusable PR proof. Hosted validation of
the workflow and artifact transport remains separate from local fake-API tests.

Changed release-intent data selects the complete target component using the tested
Git blob. Other desktop version edits select full desktop coverage. Other
changed consumers remain selected. The planner reports selecting paths and a full
fallback reason; reuse diagnostics report a bounded error class without private URLs.

## iOS toolchain and optional Bitrise capacity

GitHub runs iOS jobs on `xcode-27` with Xcode 27.2 at
`/Applications/Xcode_27.2.app/Contents/Developer`. The app and keyboard tests
use the general `iOS-27-2` simulator runtime. The iPhone Duo runtime shares its
version prefix but cannot run the regular and compact iPhone profiles.

The keyboard tests use `xcodeproj` 1.27.0 to generate a temporary host app.
On iOS 27, a Swift package test process has no connected window scene, so
the system keyboard cannot open. The host gives the tests a foreground
scene. It is separate from the app sent to TestFlight.

Set repository variable `CLARIFY_IOS_RUNNER=bitrise` to use the existing
`bitrise-runner-clarify-ios-validation` pool for canonical main pushes, same-repo
PRs and manual iOS runs. Fork PRs and unrecognized events use GitHub-hosted
runners. Before enabling the pool, select the Xcode 27.2 stack on Bitrise.
It must provide `/Applications/Xcode-27.2.0.app/Contents/Developer`.
Removing the variable restores the GitHub-hosted defaults.

The unsigned build and the containing-app tests keep Xcode's compilation cache
between runs. Only `main` and manual runs write this cache. Pull requests read it.
The weekly run compiles from scratch and writes a new cache. A build that passes only because of the cache fails there.

TestFlight checks the device SDK before installing dependencies. Before upload,
it checks that the signed app, keyboard and Live Activity each used the iOS 27
SDK or later. This does not change the minimum iOS version for users. Manual
TestFlight runs retain the reviewed tag and source checks, protected signing
environment, temporary keychain cleanup and IPA checks.

The pool needs active Bitrise capacity. The Build Hub trial ended on
2026-11-15. No paid plan or RDE beta is enabled
by this variable. This runner selection does not enable release promotion.
Verify available capacity before relying on the pool; the configured variable
alone does not prove that a runner will accept work.

## Ownership and commands

`ci/impact.py` owns dependency selection. `ci/tasks.py` owns component commands.
`ci/cli.py` owns bounded execution and explicit unexecuted results. Workflows
install pinned tools, start services, select runners and transfer artifacts.
Component runners own collection and assertions.

| Task | Checks |
| --- | --- |
| `policy` | Skills, parsed workflow contracts and Python policies |
| `static` | Ruff lint and format for maintained Python, targeted mypy, compilation |
| `settings_unit` | UI design policy, shared-color synchronization, types and headless units; no controller or browser |
| `python` | Unit, contract and integration suites; two shards on Linux and Windows |
| `qt` | Qt/QML and DPI on both platforms, plus Windows contracts on Windows |
| `settings_browser` | Production build and boot, browser behavior, isolated Python bridge; three shards |
| `desktop_shell` | Windows Electron host tests, actual package build and native smoke with isolated Python fixture |
| `macos` | Apple Silicon bindings, synthetic audio, native package, signature, architecture and isolated launch after extraction |
| `package` | Electron shell, inventory, Windows EXE, embedded payload, startup, update recovery |
| `installer` | Disposable Windows install, upgrade, repair, rollback and removal |
| `server` | PostgreSQL behavior, migrations, container startup and database health |
| `mobile` | Types, lint, contracts, locale synchronization, iOS JavaScript bundle |
| `ios` | Swift library, keyboard simulator, installed keyboard typing/activation, containing-app UI, unsigned app/extension build |
| `audit` | Locked Python and JavaScript dependency audits |

The job `Repository and delivery policy` runs `policy`, `static` and `settings_unit`
for every change. Each group runs after a failure in another one, so one run lists
every failure.

The full standard set includes every task except `installer`. An affected
installer change requires that task on its PR. Required native Windows and iOS
coverage stays in CI when its contract is affected, in full validation, and in
the corresponding release scope.

Mac build scripts and the desktop setup action select the Mac job. Native
input, audio, host and shared packaging changes keep their existing Windows
and Linux checks. When both Mac and audit are selected, the Mac job also
audits its own Python lock. A manual desktop run includes the Mac job.
For a version-only PR,
the candidate workflow already builds and checks the final Mac ZIP. CI
does not upload another copy or count a PR smoke test as release acceptance.
A sealed main receipt from the preceding workflow can still be read when its
source matches the pinned workflow digest. It cannot supply a Mac job result.

The iPhone UI job builds once and runs native text-input tests and both
regular and compact profiles on separate simulators. One artifact holds
the summary and individual results. A failed scenario stops the job and
blocks the aggregate. Keyboard, library and unsigned build checks still run
independently. The job timeout is 60 minutes on Bitrise or 90 minutes on
GitHub-hosted macOS. The aggregate also enforces the execution budget.

The explicit installed-keyboard fixture uses `xcodeproj` 1.27.0 and retains its
receipts, captures and logs. Ordinary required CI runs this same fixture after
native keyboard/library tests, including typing, opening/final height and two
fresh activation attempts. It permits the authorized internal manual return
below. This does not establish automatic-return or App Store acceptance.
The mobile CI job also runs Expo Doctor. Internal publication can reuse this
proof from successful canonical main CI at its exact source SHA. The receipt
can point to the authenticated PR attempt that supplied the native coverage.
Missing, failed or skipped installed coverage blocks reuse.
Strict installed typing and both automatic returns remain in default signed
publication and the default focused manual validation.

For an activation regression, the manual `ios-validation.yml` run accepts
`activation_only=true` with the exact reviewed `source_sha`. It runs the original
installed-keyboard fixture first, with a 20-minute job limit and required
evidence. The containing-app profiles, unsigned build and full iOS aggregate
are skipped in this focused mode. This result proves only the installed-keyboard
scenario. An explicitly authorized internal test can additionally select
`manual_return=true`: it accepts only the known `unknown` origin with a consumed
nonce, failed automatic return and visible container, then switches apps manually
for each of the two attempts. Its summary records incomplete keyboard acceptance.
The default remains strict; signing and package checks are unchanged.

Use the first failed step and its retained evidence to choose the repair. A
fixture assertion is a native acceptance failure; runner or tool setup is an
environment failure. Credential, archive and Apple upload failures require their
own signing or Apple evidence. Passing one layer does not clear another layer's
failure. An uncertain upload requires Apple reconciliation before another upload.

A job that gets no hosted runner ends after about 15 minutes with no steps.
`retry-starved-ci.yml` runs such jobs again once, on pull requests and the weekly run.
It does nothing if any job failed on a runner, and it does not retry a push to `main`.

For a recurring failure, record its first failed step, evidence, owner and next
hypothesis in the existing issue. A bounded unchanged-source rerun needs evidence
for a transient cause. Trace job, process, test and helper budgets together before
changing a timeout; preserve behavioral assertions.

Use `python scripts/ci.py --inspect-run RUN_ID` with local `GH_TOKEN` to read one
canonical CI attempt, including fork PR sources. It reports matrix rows, waiting
and execution times, and first failed steps without fetching logs or running checks.
For a cancellation with no assigned runner and zero steps,
`cancelled_without_runner_seconds` records the wait and execution time is
unknown. Waiting can include dependencies and approvals. Exit zero means
inspection succeeded, not that CI passed.

`runner_usage` sums measured execution for completed jobs in this attempt.
It excludes skipped jobs and the running `CI required` gate. The gate writes
the same metrics to its job summary when it checks budgets, using the existing
jobs response. Compare the number of unmeasured jobs and the longest delay
before starting alongside the total. Parallel workers count separately.
These times cannot determine billing or the elapsed time of the whole PR.

Python test modules have explicit suite ownership under `tests/`. Shared fakes
belong in `tests/support/`. Tests must not import another test-case module as a
fixture. The runner rejects unknown suites and unclassified tests. Preserve
behavior assertions when moving tests; file count does not prove coverage.

```sh
python scripts/run_tests.py --list-suites --json
python scripts/run_tests.py --suite unit --suite contract -v
python scripts/run_tests.py --suite qt -v
python scripts/run_tests.py
```

No arguments run all suites for the current platform. `--shard N/M` splits the
inventory without duplicate collection. Temporary profiles and removal of
provider credentials precede product imports. Qt uses the Basic style. Personal
keys, accounts, microphones and recordings are not test fixtures.

The full Qt suite requires six [first dictation checks](../tests/qt/test_first_dictation.py).
One starts with an empty profile. Five fix a setup problem and reopen the saved
profile in a new process. Each must paste the expected text once, restore the
clipboard and count one use. A missing, skipped or failed check blocks desktop
release validation. These checks use synthetic audio and simulated devices and
services. Test the packaged app and real devices separately.

<a id="selected-checks"></a>
## Selection and terminal results

PR selection compares the tested merge with its base, including both paths of
renames. Unknown controls, invalid paths, symlinks and unavailable ranges request
full validation. A checkout that does not match the event SHA fails. Shared
inputs select all consumers. A locale change can avoid native iOS only when its
native catalog projection is unchanged and the inputs are regular Git blobs.
Uncertainty retains native checks.

This follows the ownership and dependent-selection pattern in
[T3 Code's CI selector](https://github.com/pingdotgg/t3code/blob/a9e709f15f825cacac1b6d665fa1920c328d68b7/.github/scripts/ci-changes.cjs),
checked on 8 November 2026. Clarify keeps its Python planner as the shared owner
for local commands and CI. A change to that planner or the top-level CI graph
requires the complete validation set because it changes the selection rules.

Settings page content and page-specific styles select unit and browser checks.
Other renderer changes select Settings unit, browser and Electron checks without the
Python/Qt or portable EXE jobs. Electron host changes select `desktop_shell`.
The Python Electron adapter also selects Python/Qt checks. Shared inputs keep
their existing client dependents. Packaging inputs select the shell and EXE jobs.
The Windows shell lane installs locked Python and npm dependencies and requires
no Rust toolchain. Its build includes renderer type checks. It retains native
captures and diagnostics from `CLARIFY_TEST_ARTIFACTS_DIR` on success or failure.

Native builds use `scripts/build-desktop.ps1 -Python <path> -SkipInstall` after
`npm ci`. The output is the complete app in `dist/desktop-shell`; inventory keeps
`Clarify-settings.sbom.json` and `Clarify-settings-NOTICES.txt` in `dist/`.
The portable build embeds that directory through `-DesktopShellDirectory`.
The Settings browser job runs on Linux. When CI selects Windows packaging, it
also runs the Windows browser and startup checks in parallel with the package
job. Three shards split the browser tests on each platform. The last shard
also builds the production bundle and runs the boot tests. An unsharded run
does both. A workflow contract fails when a shard is missing. Each shard
uses a development bundle that keeps the React warnings. The Vite dev server
is too slow for parallel pages. The browser action does not repeat the
independent Settings unit lane. The package job does not repeat the Electron
suite from the required shell lane.
Release candidates run native packaged smoke after building their shell.
Electron downloads are cached by exact runtime version, platform and
architecture. Browser-only jobs skip the unused Electron binary download.
The portable EXE embeds the complete shell and its file manifest. Payload
verification checks every renderer, runtime and license file, so the existing
atomic EXE updater also replaces the Electron presentation.

`CI required` is the terminal aggregate. The planner and policy job must succeed.
Every selected job and every matrix row must succeed. Only unselected jobs can
be skipped. Missing or unexpected jobs, invalid flags, failures and cancellation
cannot produce a green aggregate. A cache hit is not a test result.

<a id="branch-protection-migration"></a>
Keep `CI required` as the required branch-protection check. Source changes do not
change live protection. Read it before merging or an authorized settings change.
The aggregate name is retained. Release verification authenticates the canonical
workflow, exact source SHA, successful attempt and aggregate, without a duplicate
hardcoded checklist of historical jobs.

<a id="local-validation"></a>
## Local execution and evidence

Run the planner and local checks with Git and the Python 3.12 environment.
Start with `python3 scripts/locked.py` from the repository root.
It finds uv, on `PATH` or in the mise tool directory, and builds or reuses the locked
Python environment. An activated locked environment also works. On Windows,
use `py -3` in place of `python3` if needed.

For a short text log, run
`python3 scripts/locked.py --tail 20 scripts/run_tests.py tests.policy.test_repository -v`.
The launcher prints the last 20 lines of combined output when the check ends.
It returns the check's exit code. Earlier errors can fall outside those lines.
Use the full output for diagnosis and JSON reports, including `--quick`.
In a PowerShell script, clear `$LASTEXITCODE` before the command. Read it
immediately afterwards. Treat a missing code as a failure.

For full local policy checks, install the policy tool dependencies.

```sh
cd ci
npm ci --ignore-scripts --no-fund
cd ..
```

Install the locked dependencies in `desktop/` or `mobile/` when those components
are selected. The component guides describe their platform setup. Choose
the command for your task. For a fork, [set the base explicitly](../CONTRIBUTING.md#checks-for-your-change).

```sh
python3 scripts/locked.py scripts/ci.py --plan
python3 scripts/locked.py scripts/ci.py --quick --plan
python3 scripts/locked.py scripts/ci.py --quick
python3 scripts/locked.py scripts/ci.py
python3 scripts/locked.py scripts/ci.py --full
python3 scripts/locked.py scripts/ci.py --task settings_unit
python3 scripts/locked.py scripts/ci.py --task desktop_shell
python3 scripts/locked.py scripts/ci.py --task python --shard 1/2
```

Use `--quick` for routine local feedback. It checks changed Python files, focused
unit/policy cases, affected headless frontend checks and applicable instruction or
workflow contracts. It installs missing packages, then runs the checks in parallel.
It starts no browser, Qt shell,
packaging, service or mobile export. It includes committed and dirty changes.
Its report uses `scope=quick`, leaves `ci_status=unverified` and lists complete
`ci_required` obligations. Exit 0 proves only the quick scope. Focused reproduction
and visible-client evidence remain necessary when the changed behavior needs them.
Complete affected validation runs in remote CI; use the ordinary local command
only when that broader local work is needed.

The npm aliases are `ci:plan`, `ci:quick`, `ci` and `ci:full`. `--base` defaults to
`origin/main`. Local planning includes committed, staged, unstaged and untracked
paths from its merge base. Invalid references fail even with `--full`. The
planner reads local Git history without fetching refs. The launcher can
provision Python dependencies and quick checks can install npm packages.
Neither command publishes.

JSON reports record each check, status and duration. `--timeout` limits the run;
`--check-timeout` limits each command. Defaults are 3600 and 1800 seconds;
quick defaults are 300 and 120 seconds. A timeout fails the check and stops its
owned descendants; it does not turn missing evidence into success.
Cancellation and timeout stop owned descendants. Missing tools and platform or
service requirements remain `unexecuted`. Exit 0 means passed, 1 means failed,
and 2 means selected gates remain open. A local Windows result cannot prove
Linux, PostgreSQL, Xcode or remote CI results.

Browser supervision supports Linux and Windows. Linux uses a standard-library
Python child subreaper; Windows uses a kill-on-close Job Object. Both include
detached browser and web-server sessions. Other local platforms report the
browser task as unexecuted. Headless Settings units do not need the Python supervisor.

Set `CLARIFY_TEST_DURATIONS_JSON` for Python timings and
`CLARIFY_TEST_DURATIONS_UNIT=test|file` for granularity. CI retains each lane's
reports through `CLARIFY_CI_DURATIONS_DIR`. Use measurements to balance shards.
Each shard also reports the tests that it collected and the tests that it ran.
`CI required` fails if a test ran in no shard or in two shards.

`ci/budgets.json` gives each job a time limit without the wait for a runner.
`CI required` fails if a job exceeds its limit or has none. Find the cause before
you increase a limit.

Record each test failure that you fix in the [test failure log](test-failures.md).

Caches hold packages and tools: `.deb` files, Chromium, CocoaPods and the
installed `mobile/node_modules`. Each key is the exact lock and runner version, so
a changed lock installs again. Passing tests are not cached. A pull request can
read the caches of `main`, but not those of another pull request. Desktop and
iOS cache workflows run on relevant dependency or setup changes on `main`,
or on manual dispatch. The daily dependency audit fills the Linux mobile
cache. App version changes alone do not start a dedicated cache workflow.
The iOS setup can restore earlier CocoaPods downloads and always runs
`pod install`. The Mac desktop build caches pip, npm and pinned Qt downloads.

Compare queue, setup, build, test and publication times separately, including
failed/canceled attempts. Track delivery intervals, repeated checks and escaped
defects in existing task records or CI artifacts; one run does not prove a gain.
Qt screenshots use `CLARIFY_TEST_ARTIFACTS_DIR` and stay with CI evidence.
Without an explicit artifact path, tests use temporary output directories.
Upload them as PR attachments or CI artifacts; do not commit them. The repository
policy check rejects tracked files in reserved evidence/runtime output directories.
It does not judge test value or block maintained product and documentation assets.

## Runners

GitHub runners are the default: Ubuntu 24.04, Windows 2025 and macOS 26. Node is
22.21.1 and Python is 3.12. Lockfiles and native toolchain files own dependency
versions. Destructive installer checks always use disposable GitHub Windows.

An organization repository can set `CI_RUNNER_PROVIDER=blacksmith` to route
eligible Linux jobs to `blacksmith-4vcpu-ubuntu-2404`. Invalid values fail. The
planner rejects Blacksmith on personal repositories. Clarify is currently under
a personal account, so this option is inactive. Install and verify the
organization integration before changing the variable. Xcode routing uses the
separate optional Bitrise setting above. Windows packaging
remains on GitHub runners. See [Blacksmith setup](https://docs.blacksmith.sh/introduction/quickstart)
and [runner images](https://docs.blacksmith.sh/blacksmith-runners/overview).

## Delivery and reference

Desktop candidates and public releases follow [release automation](release-automation.md).
TestFlight receives a signed production-identity candidate. Public App Store
handoff uses that same verified Apple build ID. Server delivery follows
[native Railway delivery](server-delivery.md).

[T3 Code CI](https://github.com/pingdotgg/t3code/blob/a9e709f15f825cacac1b6d665fa1920c328d68b7/.github/workflows/ci.yml)
is the reference for task ownership, PR selection, full main checks, separate
browser boot checks and sharding. Clarify keeps required Windows coverage and
direct Xcode builds for its Python/Qt and keyboard contracts. T3's EAS/OTA policy
does not prove Clarify's native extension compatibility.
