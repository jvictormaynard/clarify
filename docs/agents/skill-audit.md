# Skill sources and retention

`.agents/skills/` holds regular, versioned skill files. `scripts/check_agent_skills.py`
checks their metadata, inventory, licenses and the hashes of vendored files.
It also checks links and anchors in every tracked Markdown file. Use
`python scripts/check_agent_skills.py --upstream <checkout>` to verify the Matt
Pocock source pin and original file hashes.

## Sources

- [upstream-lock.json](../../.agents/skills/upstream-lock.json) records every
  [mattpocock/skills](https://github.com/mattpocock/skills/tree/c55ee46073ed923f86ce59a5eb3b6d895095d1b7)
  skill at its pinned commit, with the decision and reason for each. Excluded
  skills stay in the record. [MIT notice](../../.agents/skills/licenses/mattpocock-skills-MIT.txt).
- [emil-lock.json](../../.agents/skills/emil-lock.json) pins
  [emilkowalski/skills](https://github.com/emilkowalski/skills/tree/cdc447ac47ade70daa931b5134a56f9ba0b26e95).
  These skills are vendored unmodified. [MIT notice](../../.agents/skills/licenses/emilkowalski-skills-MIT.txt).
- [Humanizer](../../.agents/skills/humanizer/SKILL.md) is adapted from
  [blader/humanizer 3.1.0](https://github.com/blader/humanizer/tree/8c307f367c91bd974002f10f2be2965d642c13df);
  see its `UPSTREAM.json`. [MIT notice](../../.agents/skills/licenses/blader-humanizer-MIT.txt).

## Retention rule

Keep a guidance file only if it holds project-specific judgment that no test,
lint or type can enforce, and agents use it. On 2026-12-04, a pre-registered
ablation compared full guidance, domain-only guidance and a 1.2 KB root
`AGENTS.md` on two real Clarify fixes (3 Codex replicates each, hidden upstream
tests, stress probes and a blinded judge). The minimal root scored highest
(20.0 vs 19.5 vs 18.5 of 20) at about a third of the token cost. The full
set's `code-review` step caused unrequested scope in all three runs of one
task. The process skills and the engineering workflow were removed as a result.
UI, release, mobile and Swift skills were not exercised and remain. Test a new
guidance file against the same kind of baseline before you add it.

## Release and CI controls

At `9c1c4deb`, the [offline checks](../../.agents/evals/README.md#isolate-the-root-guide)
accepted the expected operations and rejected the counterexamples in all
17 cases with each guide. The appended prompt used 2,449 bytes with the
current guide, 1,976 with the guide from `45a03bc9` and 323 without one.
These are fixture checks. They do not rank model behavior or measure tokens.

The historical guide predates the locked Python launcher. In local Bash and
zsh probes, piping a failed check into `tail` returned 0 for exit 23. Both
`pipefail` and the launcher's `--tail` preserved 23. Keep the launcher easy to
find and compare live outcomes before removing the root guide.
