---
name: clarify-ui
description: "Design, implement, or review Clarify desktop and mobile UI with shared controls, clear task flows, and rendered checks."
---

Read the [desktop design system](../../../docs/desktop-design-system.md) for
desktop work or the [mobile guide](../../../mobile/AGENTS.md) for mobile work.
For the iOS keyboard extension, read the
[keyboard design](../../../mobile/docs/keyboard-design.md).

## Emil workflows

**Run the Emil flow for every UI change, before you write UI code and without
waiting for the user to ask: [`emil-design-eng`](../emil-design-eng/SKILL.md),
then [`animate`](../animate/SKILL.md) for each motion decision, then
[`break-ui`](../break-ui/SKILL.md), then
[`review-animations`](../review-animations/SKILL.md), then
[`learn-taste`](../learn-taste/SKILL.md) for the user's corrections.** Report
`break-ui` findings and `learn-taste` rules before you change them.
<!-- 2026-12-06: "Use Emil's skills to design it" and "Use Emils skills and workflows. Ensure everything follows it." -->

Use the [upstream workflow map](../ask-emil/SKILL.md) to choose the route.
For new UI, follow the applicable build and verification steps in its main
flow. For existing UI, use the matching review, troubleshooting, or upkeep
workflow. Read the selected skills and their required references at each step.
This includes explicit-only skills when the selected flow calls for them.
Keep their standalone invocation policy and use the current task as input
when applying them as workflow steps.
Use [`emil-design-eng`](../emil-design-eng/SKILL.md) for component interactions
when no more specific skill applies.

- Use [`pick-ui-library`](../pick-ui-library/SKILL.md) when the task needs a
  frontend dependency. Check the existing stack first.
- Use [`animate`](../animate/SKILL.md) for web motion, [`choreograph`](../choreograph/SKILL.md)
  for coordinated motion, and [`gestures`](../gestures/SKILL.md) for web gestures.
- Use [`animate-expo`](../animate-expo/SKILL.md) for React Native motion and
  gestures. Use [`mobile-native`](../mobile-native/SKILL.md) for mobile web.
- Use [`break-ui`](../break-ui/SKILL.md) to stress-test applicable data and states.
  For a motion change, follow [`review-animations`](../review-animations/SKILL.md)
  and read its standards before recording the review result.
- To explore UI variants with the user, use Emil's [`prototype`](../prototype/SKILL.md)
  and its live picker. For one Clarify behavior or platform experiment, use
  [`clarify-prototype`](../clarify-prototype/SKILL.md).

Apply the upstream method in Clarify's existing components and platform.
The desktop design system and mobile guide govern shared tokens, dependencies,
and native behavior. Keep capture, progress and completion feedback immediate;
check interruption and reduced motion in the real shell, and say which platform
you could verify. If the user made design corrections during the session,
follow [`learn-taste`](../learn-taste/SKILL.md) at the close of the UI workflow.
