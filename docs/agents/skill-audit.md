# Skill sources and adaptation decisions

Clarify keeps project methods, selected adaptations, and Emil Kowalski's
complete skill set. [AGENTS.md](../../AGENTS.md) owns task routing and the
[engineering workflow](workflow.md) owns execution.

## Provenance and maintenance

[upstream-lock.json](../../.agents/skills/upstream-lock.json) is the complete
Matt Pocock source inventory. It records the immutable source commit, original
file hashes, each adaptation or exclusion, and the reason. Excluded skills
remain in the record after their local entrypoints are removed. The manifest
pins original source bytes, not the evolving local adaptations.

Source: [mattpocock/skills at c55ee460](https://github.com/mattpocock/skills/tree/c55ee46073ed923f86ce59a5eb3b6d895095d1b7).
The [MIT notice](../../.agents/skills/licenses/mattpocock-skills-MIT.txt)
preserves Matt Pocock's copyright. The adapted PR skill retains
[Dex Horthy/HumanLayer credits](../../.agents/skills/pr/CREDITS.md).

[Humanizer](../../.agents/skills/humanizer/SKILL.md) has its own
[source record](../../.agents/skills/humanizer/UPSTREAM.json), pinned to
[blader/humanizer 3.1.0 at 8c307f36](https://github.com/blader/humanizer/tree/8c307f367c91bd974002f10f2be2965d642c13df).
Its [MIT notice](../../.agents/skills/licenses/blader-humanizer-MIT.txt)
preserves Siqi Chen's copyright. AGENTS requires it for project prose in every
language. It does not grant permission to send or publish that prose.

The delivery and release skills are project methods. Release operations follow
the current [release automation](../release-automation.md) and
[release contract](../../.agents/skills/clarify-release/references/release-contract.md),
not historical accounts in this audit.

## Adaptation criteria

Keep methods that resolve a distinct project need: ownership and interface
design, diagnosis, regression proof, review, planning on request, and publication.
Consolidate wrappers that only route to another skill. The manifest records
the retired router, implementation wrapper, interview wrappers, and explanation
wrapper with their replacement.

Preserve normal architecture terms and thin adapters with a real platform,
lifecycle, typing, or security purpose. Do not import mandatory interviews,
test-boundary approvals, document chains, global setup, automatic tracker writes,
or automatic publication from upstream.

[T3 Code's working rules at 15fe283](https://github.com/pingdotgg/t3code/blob/15fe2832727893cbdd2214383f9f971474849695/AGENTS.md)
inform the local rules for distinct test value, durable documentation, and
external PR evidence. Clarify retains its shared validation plan, profile
isolation, independent review, and native/release gates. Temporary experiments
and validation logs stay outside the repository; Git and PR history record
completed changes.

## Validation

Run [the skill validator](../../scripts/check_agent_skills.py) for metadata,
local references, regular-file scope, license integrity, inventory coverage,
and hashes of the vendored Emil files.
Use the creator's validator when available. Its YAML checks complement this
project's metadata format.

Use `python scripts/check_agent_skills.py --upstream <checkout>` with a Matt
Pocock checkout to verify its pinned commit and original file hashes. The
shared [policy task](../ci-delivery.md) checks the imported Emil files against
their lock file. Routine local and CI checks run offline.

Before an upstream update, inspect the immutable source in a temporary checkout,
compare changed bodies and resources, preserve each source's adoption method,
update the affected source record, and run the checks. Keep skills as regular
versioned repository files.

After changing behavior in the instructions, walk through representative tasks
and review the routes and evidence requirements. Keep temporary walkthrough
results with task evidence. Metadata checks and written walkthroughs do not
prove agent judgment, native acceptance, or measured delivery improvements.

## Product UI guidance

The [Emil source lock](../../.agents/skills/emil-lock.json) records the commit
and hashes for all skill files from
[emilkowalski/skills at cdc447ac](https://github.com/emilkowalski/skills/tree/cdc447ac47ade70daa931b5134a56f9ba0b26e95).
Each skill retains its upstream name, instructions, and supporting files.
Local Codex metadata preserves upstream explicit-only invocation. The
[Emil MIT notice](../../.agents/skills/licenses/emilkowalski-skills-MIT.txt)
preserves Emil Kowalski's copyright.

[Clarify UI](../../.agents/skills/clarify-ui/SKILL.md#emil-workflows) routes work
through the [upstream workflows](../../.agents/skills/ask-emil/SKILL.md) and
provides local platform rules. Emil's `prototype` owns the visual variant
picker. [`clarify-prototype`](../../.agents/skills/clarify-prototype/SKILL.md)
owns single-question experiments in the Clarify stack.

The Clarify interaction checks also draw from Break UI and Apple Design at
[the earlier Emil source pin](https://github.com/emilkowalski/skills/tree/64eb3deb9a5fbfa041faf783e0bc3fd635872e9c).

[Taste-skill](https://github.com/Leonxlnx/taste-skill/tree/f6b76575f949707b4e3c37cd86cb44b0b98643e8)
at `f6b76575f949707b4e3c37cd86cb44b0b98643e8` informs action labels,
field errors, layout checks, and asset restraint. Its website kit, visual
effects, and hooks remain external. See the [upstream MIT notice](https://github.com/Leonxlnx/taste-skill/blob/f6b76575f949707b4e3c37cd86cb44b0b98643e8/LICENSE).
