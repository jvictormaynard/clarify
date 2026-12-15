// Clarify iOS design tokens. Colors come from shared/ui-colors.json through usePalette().
// Screens use these values through the components in ui.tsx. See docs/design-system.md.
import { StyleSheet } from 'react-native';
import { cubicBezier, Easing } from 'react-native-reanimated';

// 4-point spacing scale.
export const space = { xxs: 4, xs: 8, sm: 12, md: 16, lg: 20, xl: 24, xxl: 32 } as const;

// Corner radii. Nested shapes use a smaller radius than their container.
export const radius = { icon: 10, control: 14, card: 18, hero: 22, round: 999 } as const;

// Fixed sizes. touch is the minimum iOS hit target.
export const size = { touch: 44, control: 50, row: 56, iconTile: 34, glyph: 17, contentMax: 640 } as const;

// Type scale. Weight and size set hierarchy; large text has negative tracking.
export const type = StyleSheet.create({
  largeTitle: { fontSize: 34, lineHeight: 40, fontWeight: '700', letterSpacing: -0.9 },
  title: { fontSize: 22, lineHeight: 28, fontWeight: '600', letterSpacing: -0.35 },
  headline: { fontSize: 17, lineHeight: 22, fontWeight: '600', letterSpacing: -0.2 },
  row: { fontSize: 17, lineHeight: 22 },
  body: { fontSize: 16, lineHeight: 22 },
  callout: { fontSize: 15, lineHeight: 20 },
  footnote: { fontSize: 13, lineHeight: 18 },
  label: { fontSize: 15, lineHeight: 20, fontWeight: '600', letterSpacing: -0.15 },
});

// Large titles stop growing at this Dynamic Type multiplier so that they wrap instead of truncating.
export const titleMaxScale = 1.6;

// Dynamic Type multiplier of the first accessibility size (AX1). See useLargeText().
export const largeTextScale = 1.6;

// Motion. Durations are in milliseconds. Never use ease-in on interface motion.
const easeOut = [0.23, 1, 0.32, 1] as const;
const easeInOut = [0.77, 0, 0.175, 1] as const;
export const motion = {
  // Press feedback: shown on touch-down, released fast.
  pressScale: 0.97,
  press: 140,
  release: 100,
  // Small state changes: a checkmark, a chip, a value.
  state: 140,
  // Content that enters (a step, a notice). Exits are faster than entries.
  enter: 240,
  exit: 180,
  // Entering content moves this far before it rests.
  enterOffset: 8,
  // A short sequence, such as dots that change one after the other.
  stagger: 45,
  // Waiting on a connection: one pass of the light, and the delay between dots.
  sweep: 1200,
  sweepStep: 110,
  // Reduced-motion feedback replaces scale with this opacity.
  reducedPressOpacity: 0.6,
  easeOut: Easing.bezier(...easeOut),
  easeInOut: Easing.bezier(...easeInOut),
} as const;

// Curves for Reanimated CSS transitions (press feedback, row highlight). Kept apart from
// motion because worklets cannot copy these objects.
export const cssEase = { out: cubicBezier(...easeOut), inOut: cubicBezier(...easeInOut) } as const;
