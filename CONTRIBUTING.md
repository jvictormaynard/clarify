# Contributing to Clarify

A reproducible bug, a clearer setup instruction or a small regression test
makes a good first contribution. Discuss broad UI rewrites, new background
services and large dependency changes in an issue before implementing them.

## Before opening an issue

[Search existing issues](https://github.com/jvictormaynard/clarify/issues)
and check whether the problem still occurs on the latest release or main
when possible. Use the [bug report](https://github.com/jvictormaynard/clarify/issues/new?template=bug_report.yml)
or [feature request](https://github.com/jvictormaynard/clarify/issues/new?template=feature_request.yml).
Use synthetic examples. See [support](SUPPORT.md) for troubleshooting and
[security](SECURITY.md) for private vulnerability reports.

## Where to start

| Change | Entry points | Focused contribution |
| --- | --- | --- |
| Settings and pill | `desktop/src/`, `desktop/tests/` | Reproduce a keyboard or layout issue with a browser test. |
| Desktop integration | `desktop/electron/`, `clarify/desktop/` | Check shortcuts, paste and focus on the affected OS. |
| Dictation and vocabulary | `provider_adapters.py`, `local_asr.py`, `dictionary_snippets.py` | Cover a routing or substitution case with synthetic input. |
| Translations | [Shared UI strings](docs/development.md#interface-localization) | Check placeholders and label widths at normal and scaled DPI. |
| iOS | [Mobile development](mobile/README.md#development) | Distinguish JS behavior from native keyboard or device behavior. |
| Accounts and sync | [Server setup](server/README.md#run-and-verify) | Reproduce a sync issue in an isolated test database. |
| Packaging | `scripts/`, `distribution/`, `.github/workflows/` | Check artifact contents without changing trust policy. |

See the [architecture](docs/architecture.md) before moving responsibilities
between modules. Use [Windows setup](docs/development.md#windows-setup) or
[macOS setup](docs/development.md#macos-setup) for a native desktop build.
Documentation and browser-only changes need neither a native build nor
signing credentials.

## Making a change

Fork and clone the repository. In a fresh clone of your fork, add the
canonical repository once and start a focused branch from its latest main.

```sh
git remote add upstream https://github.com/jvictormaynard/clarify.git
git fetch upstream main
git switch --no-track -c my-change upstream/main
```

If you cloned Clarify directly, skip the remote setup and substitute
`origin/main` for `upstream/main` and `git fetch origin main` for the fetch. Use separate worktrees for concurrent changes. Agents
should read the repository's `AGENTS.md` when present.

- Reproduce the problem first. For a regression, extend an existing case
  where possible and show that the test fails before the fix.
- Use temporary profiles, fake providers and synthetic audio. Keep logs,
  personal data, build products and scratch files out of the diff.
- For user-visible changes, update the relevant guide and add a short note
  under `## [Unreleased]` in [the changelog](CHANGELOG.md). Follow the
  [desktop headings](docs/release-automation.md#decide-whether-to-ship)
  and keep iPhone notes separate. Internal changes need no release note.
- Leave release versions, tags and release intent to the
  [maintainer workflow](docs/release-automation.md). Local testing does
  not consume a version.

## Checks for your change

From the repository root, use Git, Python 3 and uv. If uv is missing, install
[mise](https://mise.jdx.dev/getting-started.html) and run `mise install`.
The launcher selects Python 3.12 and the platform lock. On Windows, substitute
`py -3` for `python3`. Use Node 22.21.1 for JavaScript tasks.

```sh
git fetch upstream main
python3 scripts/locked.py scripts/ci.py --quick --base upstream/main
python3 scripts/locked.py scripts/ci.py --plan --base upstream/main
```

The first command refreshes the comparison branch. The quick check runs a
small set of checks. The plan includes committed and uncommitted changes.
`ci_status=unverified` is expected after a quick pass. Remote CI completes
validation. See [local checks and exit codes](docs/ci-delivery.md#local-validation).

- **For docs**, run `python3 scripts/locked.py scripts/check_agent_skills.py`
  for Markdown links, anchors and agent instructions.
- **For Python**, run a focused module, for example
  `python3 scripts/locked.py scripts/run_tests.py tests.policy.test_repository -v`.
  The [test runner](docs/development.md#checks) isolates user data.
- **For Settings**, run `npm ci` in `desktop/`. For browser checks on Windows
  or Linux, install Chromium there with `npx --no-install playwright install chromium`
  (add `--with-deps` before `chromium` for Linux system dependencies).
  From the root use `python3 scripts/locked.py scripts/ci.py --task settings_browser`.
  Use `--task desktop_shell` on Windows for native Electron smoke tests.
- **For dependencies**, update the matching npm lockfile or regenerate each
  affected Python lock on its platform using its header command. Audit
  exceptions require a reviewed rationale in `dependency-audit.json`.

## Pull requests

Push the branch to your fork with `git push -u origin my-change`.
Open a focused PR against `jvictormaynard/clarify` on `main`. Link the issue
if one exists. Explain the observed behavior, what changed and how to verify
it. List checks actually run and any affected platform still untested. A
browser result cannot verify native focus, shortcuts or tray behavior.

Attach sanitized before and after captures for visual changes, or a recording
for motion. If upload is unavailable, state that in the PR and keep the
evidence locally. Commit only assets used by the product or maintained docs.

A first-time fork may need workflow approval. Fork checks require no
publication credentials. Resolve review threads and check `CI required` on
the current revision. Maintainers handle [branch protection](docs/ci-delivery.md#branch-protection-migration)
and [native release acceptance](docs/release-readiness.md#required-desktop-checks).
Passing CI does not publish a release.

## Licensing

By submitting a contribution, you agree that it may be distributed under the
project's [MIT License](LICENSE). Do not submit code, images, icons, or other
material that you do not have permission to redistribute. Identify any
third-party material and its license in the pull request.
