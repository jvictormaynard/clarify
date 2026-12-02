// Clarify iOS design tokens. Colors come from shared/ui-colors.json through usePalette().
// Screens use these values through the components in ui.tsx. See docs/design-system.md.
import { StyleSheet } from 'react-native';
import { cubicBezier, Easing } from 'react-native-reanimated';

// 4-point spacing scale.
export const space = { xxs: 4, xs: 8, sm: 12, md: 16, lg: 20, xl: 24, xxl: 32 } as const;

// Corner radii. Nested shapes use a smaller radius than their container.
export const radius = { icon: 8, control: 12, card: 16, hero: 20, round: 999 } as const;

// Fixed sizes. touch is the minimum iOS hit target.
export const size = { touch: 44, control: 50, row: 52, iconTile: 30, glyph: 17, contentMax: 640 } as const;

// Type scale. Weight and size set hierarchy; large text has negative tracking.
export const type = StyleSheet.create({
  largeTitle: { fontSize: 32, lineHeight: 38, fontWeight: '700', letterSpacing: -0.6 },
  title: { fontSize: 22, lineHeight: 28, fontWeight: '600', letterSpacing: -0.35 },
  headline: { fontSize: 17, lineHeight: 22, fontWeight: '600', letterSpacing: -0.2 },
  row: { fontSize: 17, lineHeight: 22 },
  body: { fontSize: 16, lineHeight: 22 },
  callout: { fontSize: 15, lineHeight: 20 },
  footnote: { fontSize: 13, lineHeight: 18 },
  label: { fontSize: 13, lineHeight: 18, fontWeight: '600', letterSpacing: 0.1 },
});

// Large titles stop growing at this Dynamic Type multiplier so that they wrap instead of truncating.
export const titleMaxScale = 1.6;

// Dynamic Type multiplier of the first accessibility size (AX1). See useLargeText().
export const largeTextScale = 1.6;

// Motion. Durations are in milliseconds. Never use ease-in on interface motion.
const easeOut = [0.23, 1, 0.32, 1] as const;
const easeInOut = [0.77, 0, 0.175, 1] as const;
const easeSheet = [0.32, 0.72, 0, 1] as const;
export const motion = {
  // Press feedback: shown on touch-down, released fast.
  pressScale: 0.97,
  press: 120,
  // Small state changes: a checkmark, a chip, a value.
  state: 180,
  // Content that enters (a step, a notice). Exits are faster than entries.
  enter: 240,
  exit: 180,
  // The side menu uses the iOS sheet curve.
  drawerEnter: 320,
  drawerExit: 220,
  // Entering content moves this far before it rests.
  enterOffset: 8,
  // The scrim behind the side menu reaches this opacity over the dark background color.
  scrimOpacity: 0.4,
  // Reduced-motion feedback replaces scale with this opacity.
  reducedPressOpacity: 0.6,
  easeOut: Easing.bezier(...easeOut),
  easeInOut: Easing.bezier(...easeInOut),
  easeSheet: Easing.bezier(...easeSheet),
} as const;

// Curves for Reanimated CSS transitions (press feedback, row highlight). Kept apart from
// motion because worklets cannot copy these objects.
export const cssEase = { out: cubicBezier(...easeOut), inOut: cubicBezier(...easeInOut) } as const;
