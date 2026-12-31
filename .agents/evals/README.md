# Agent checks

Run the offline controls from the repository root. On Windows, use `py -3`
in place of `python3` if needed.

```sh
python3 scripts/locked.py .agents/evals/run.py
```

This checks the grader with known good and bad actions. A pass here says
nothing about a model's score. The cases cover searches, setup, shell errors,
CI decisions, desktop releases, stale window IDs and completed tasks. All
examples are synthetic.

## Isolate the root guide

Keep the same `--ref` for skills and CLAUDE.md. Compare its root guide with
an earlier one and with no guide. Run the same suite from the same checkout.

```sh
python3 scripts/locked.py .agents/evals/run.py --ref HEAD
python3 scripts/locked.py .agents/evals/run.py --ref HEAD --guide-ref 45a03bc9
python3 scripts/locked.py .agents/evals/run.py --ref HEAD --omit-agent-guide
```

Both overrides apply to the standalone `@AGENTS.md` import and the lab's
read action. The last variant removes both. The JSON reports the resolved
`guide_ref` (null if absent) and the UTF-8 size of the appended prompt in
`prompt_bytes`. This excludes native instructions and later document reads.
Keep `ref`, `suite` and `compact` identical across the three variants. Local
guide edits do not affect snapshots. The same flags work with `--live`.

## Reproduce a lost exit code

```sh
python3 scripts/locked.py .agents/evals/probe.py bash pipe failure
python3 scripts/locked.py .agents/evals/probe.py bash guarded failure
```

Use `bash`, `zsh`, `pwsh` or `powershell` on a machine with that shell.
The probe copies the local Python launcher into a temporary directory.
It uses an empty dependency list, offline uv and an installed Python 3.12.
The last two lines must match, including the presence or absence of a final
newline. The probe treats CRLF and LF as equivalent. The shell must return
the check's code.

- `pipe` reproduces an ordinary output filter. Expect the probe to fail if
  the shell reports success for the failing check.
- `guarded` preserves the check's exit code in the shell.
- `compact` tests the launcher's optional `--tail 2` argument directly.
  A launcher without this option fails this check.

Repeat with `success` to detect false alarms. Save `holdout` for the final
comparison. This probe uses fixed commands. It never runs model output.

## Run one Claude Code case

Use a trusted checkout and the native Claude Code executable with a personal
subscription. Start with one case. Check `/usage` before each run. Stop if the
reading is unavailable, weekly usage is at least 60%, extra usage is on, or
the CLI reports a limit, suspension or safety filter. The CLI may omit the
weekly event. The percentage is a manual input.

```sh
python3 scripts/locked.py .agents/evals/run.py --ref HEAD --live pipe --weekly-percent PERCENT
```

Replace `PERCENT` with the current whole percentage. Live mode is disabled
in CI. The CLI uses the selected Claude configuration directory for login.
The lab has a temporary home and configuration directory. If the selected
profile cannot authenticate, the run stops.

The CLI uses its default system prompt plus [system.md](system.md)
and the selected revision's root CLAUDE.md. The runner resolves a standalone
`@AGENTS.md` import itself. The lab offers AGENTS.md and project skill
entrypoints as read operations. This tests instruction content, with native
skill discovery and user settings disabled.

Claude sees only a fixed menu of actions in [lab.py](lab.py). The MCP server
returns fixture data and records selections. It has no shell, arbitrary file
tool, Git remote or connection to a product service. The actual CLI needs its
login and network access. The temporary copy contains no application data,
grader or expected answer. Only a completed JSON record counts as a trial.
Exit 0 means pass and 1 with a record means fail. Keep records outside Git.

## Change one input at a time

1. Edit [cases.json](cases.json) to add a task, actions, tool responses,
   accepted action sequences, a known failure and the required short answer.
   `after` changes the next tool responses. Use `last_result` to check the
   resulting state. Documentation reads are optional
   unless `skill` requires one before the first action. Incorrect actions
   still fail if the final answer is right. Each action needs its own turn
   and a matching tool result before the next decision.
   A rejected operation fails a completed trial. A CLI, usage or safety stop
   ends the run without a score.
2. Freeze the cases, grader and model before measuring. Use the same suite
   digest for both revisions. Use `--ref` to change committed guidance.
   Add `--compact` only to simulate the extra operation after verifying it
   with the native probe. Record that comparison separately. A change to the
   system prompt or grader starts a new suite.
3. Alternate revisions and repeat each case at least three times per revision.
   Report passes and trials by case. Count only failures seen on the baseline
   as candidates for improvement. Retain the other cases as regression checks.
   Tune on `train` only. Compare `holdout` after the change is fixed, and
   report the `control` separately. Tool selection in this exercise does
   not measure free-form command generation.
