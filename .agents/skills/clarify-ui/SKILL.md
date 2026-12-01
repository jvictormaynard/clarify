---
name: clarify-ui
description: "Design, implement, or review Clarify desktop and mobile UI with shared controls, clear task flows, and rendered checks."
---

Read the [desktop design system](../../../docs/desktop-design-system.md) for
desktop work or the [mobile guide](../../../mobile/AGENTS.md) for mobile work.
Follow the [delivery workflow](../../../docs/agents/workflow.md) for validation.

## Emil workflows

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
  Read the [Clarify motion notes](references/motion.md) for shell-specific checks.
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
and native behavior. If the user made design corrections during the session,
follow [`learn-taste`](../learn-taste/SKILL.md) at the close of the UI workflow.
Use the existing design system or mobile guide for approved project rules.
Follow the delivery workflow for worktree isolation, test data, evidence,
and which actions the request authorizes.

## Clarify UI checks

1. Name the user's task, the next action, and how they can recover. Start with
   the shortest supported path. Show detailed choices and setup instructions
   where the user needs them. Keep errors beside their controls.
2. Find the closest existing screen and its shared controls. Compose those
   controls with semantic colors and tokens. Keep the primary action easy to
   find. Use a short label that describes its effect. Use borders, icons, and
   motion only when they clarify an action, state, or relationship.
3. Check the flow in its actual shell. Use keyboard or touch as applicable.
   Cover relevant empty, loading, failure, and retry states. Check focus,
   long text, compact windows, and reduced motion. Tell the user which platform
   you could verify.

Read [interaction checks](references/interaction.md) when layout, focus, or
state transitions change. See the [source audit](../../../docs/agents/skill-audit.md)
for source pins and licenses.
