# Test failure log

Record each test failure that you fix from 2026-12-15 to 2026-12-29. On
2026-12-29, the review uses this log to remove tests that only detect change.

Give each failure one kind:

- **Caught regression**: the product was wrong, and the test found it.
- **Change detector**: the product was correct. The test failed only because it
  checks an implementation detail, such as copied text, a private name or a
  file layout.
- **Test defect**: the test itself was wrong, for example a race. Fix the test.

Do not delete tests for authorization, privacy, migrations or concurrency, even
if they only detected change. A failure that a retry would hide is a test defect
or a product race; find the cause.

| Date | Test | Kind | Cause and fix |
| --- | --- | --- | --- |
| 2026-12-14 | `text-actions.spec.ts`, `settings.spec.ts` signed-in tests | Test defect | The automatic account refresh ran during the test. The fixtures now start after it. |
| 2026-12-14 | `settings.spec.ts` page-fit test | Test defect | One test visited 33 page states in 30 seconds. It is now one test per window width. |
| 2026-12-15 | `history.spec.ts` large history | Test defect | The click came while the entry panel moved. The tests wait until the panel is ready. |
| 2026-12-15 | Dictionary and snippet tests in Python, Qt and browser suites | Caught regression | Deliberate fault in `dictionary_snippets.py`, with the PR selection told to ignore that file. The selection chose no jobs, but the full suite failed in 11 jobs (run 49425409947). |
| 2026-12-15 | `test_pyside6_qml_runtime.py` held-fake tests | Test defect | Six checks gave a background thread 0.5 seconds. On a slow Windows runner, finalization took longer (run 49445809380). The checks now wait 2 seconds. That is still less than the 3-second hold, so a call that blocks still fails. |
| 2026-12-15 | `personal-setup.spec.ts` ChatGPT rewriting models | Caught regression | A background refresh disabled the rewriting model picker while its list was open. The list stayed open without keyboard focus, so Escape did nothing (run 49447357586, Windows shard 3). `Picker` now closes the list when it is disabled and returns focus to the trigger when it is enabled. `picker.test.tsx` covers it. |
| 2026-12-15 | `text-actions.spec.ts` outdated action choice; `history.spec.ts` audio playback | Test defect | Both failed in one Windows run (49459637463) and passed in every earlier run. Cause not found. Each Windows shard ran 4 workers on 4 cores, each with a Python controller and a browser. Windows shards now run 2 workers. If either test fails again, find the race. |
| 2026-12-25 | `personal-setup.spec.ts` ChatGPT rewriting models | Caught regression | The click on a rewriting choice had no effect (nightly run 51565232711, Linux shard 3). After sign-in, the background account refresh disabled the choices for a moment. A button that is disabled between press and release gets no click. The choices now stay available during that refresh. |
