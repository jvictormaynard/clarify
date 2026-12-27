# Agent guide

Clarify has a Python/Qt desktop app (`clarify/desktop/`; root modules own
providers, storage and workflows), an Electron/React Settings window
(`desktop/`), an Expo iOS app (`mobile/`) and a server (`server/`).

- Keep persisted-data migrations.
- Local processing never falls back to a cloud route. BYOK and Local Whisper
  keep their own routes.
- Keep these guarantees: stale results are rejected, publication and usage are
  counted once, clipboard effects are focus-safe, cancelled work releases its
  processes and files, writes are atomic, and newer schemas open read-only.
- Tests use temporary profiles and fake providers, keys and audio. Never touch
  real profiles, keys, microphones or recordings.
- Quick local check: `python3 scripts/locked.py scripts/ci.py --quick`. It needs no
  active virtual environment. On Windows, use `py -3` if needed. Start other
  repository Python the same way. Do not run `pip install`. For short text logs,
  put `--tail 20` after `scripts/locked.py` and check the exit code. Keep JSON
  reports intact.
  Complete validation runs in remote CI. Keep a new test only if it
  fails before the fix and covers a gap.
- Keep scratch files, captures and logs outside the repository. Commit, push,
  open PRs or publish only when asked.
- In zsh, quote each glob (`--include='*.py'`), because an unmatched glob stops the
  command. Do not assign `status`; use `rc=$?`. Set `pipefail` before you pipe a
  test to `tail` or `grep`. macOS has no `timeout` command; use the tool's option.
- For product UI, use the [clarify-ui](.agents/skills/clarify-ui/SKILL.md) skill.
  For a desktop release, use [clarify-release](.agents/skills/clarify-release/SKILL.md).
- Write to João Victor in ASD-STE100 Simplified Technical English. When he
  writes Portuguese, use simple controlled Portuguese. Apply
  [humanizer](.agents/skills/humanizer/SKILL.md) to project prose.

Add a rule here only if no test, lint or type can enforce it. Layer boundaries
are in `tests/policy/test_import_layers.py`; `scripts/check_agent_skills.py`
checks skills, links and anchors in all Markdown files.
