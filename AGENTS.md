# Clarify

Python/Qt owns the desktop engine in `clarify/desktop/`. Root modules handle
providers and storage. Electron/React owns presentation in `desktop/`.
See `mobile/` for iOS and `server/` for the backend.

- Keep local processing local. Preserve the user's provider choice, migrations
  and read-only access to newer schemas. Write atomically.
- Reject stale results, count publication and usage once, and paste only into
  the intended field. Cancellation must release processes and files.
- Use temporary profiles, fake providers and keys, and synthetic audio in tests.
  Never access personal profiles, keys, microphones or recordings in tests.
  Keep logs, captures and scratch files outside the repository.
- Run `python3 scripts/locked.py scripts/ci.py --quick` from the root.
  Use the same launcher for other Python commands (`py -3` on Windows).
  For short text logs add `--tail 20` after the launcher. Keep JSON intact
  and check the exit code. Remote CI completes validation.
- In zsh, quote globs, use `rc=$?` instead of assigning `status`, and set
  `pipefail` before filtering test output. Use tool timeouts on macOS.
- For product UI see [clarify-ui](.agents/skills/clarify-ui/SKILL.md).
  For desktop releases see [clarify-release](.agents/skills/clarify-release/SKILL.md).
  Local tests never consume public versions.
- Commit, push, open PRs or publish only within the user's authorization.
