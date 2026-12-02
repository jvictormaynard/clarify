# Apply motion in Clarify

Follow the applicable [Emil motion workflow](../SKILL.md#emil-workflows).

- Reuse shared motion tokens and reduced-motion behavior. The
  [desktop design system](../../../../docs/desktop-design-system.md) defines
  shared desktop timings and control behavior.
- Keep capture, progress, and completion feedback immediate. Check rapid
  repetition, interruption, and the final state with reduced motion in the
  real shell.
- Check Qt/QML focus and native geometry in the native shell. Use web motion
  guidance for concepts that apply to QML and use QML APIs for implementation.
- On Expo, reuse the animation tools in the feature. Check SDK compatibility
  before introducing an animation dependency and verify the result on iOS.
