import { View } from 'react-native';
import Animated, { type CSSAnimationKeyframes } from 'react-native-reanimated';
import { cssEase, motion, radius, usePalette, useReducedMotion } from './ui';

const dots = [0, 1, 2, 3, 4];
const dotSize = 6;
// One light travels from the iPhone to the computer. Each dot runs the same keyframes a little later.
const glow: CSSAnimationKeyframes = {
  '0%': { opacity: 0, transform: [{ scale: 1 }] },
  '22%': { opacity: 1, transform: [{ scale: 1.6 }] },
  '50%': { opacity: 0, transform: [{ scale: 1 }] },
  '100%': { opacity: 0, transform: [{ scale: 1 }] },
};

/**
 * The line between the iPhone and the computer. Gray: not connected. A moving
 * blue light: connecting. Green, filled from the iPhone: connected. Decorative:
 * the status label next to it carries the meaning.
 */
export function ConnectionLine({ connected, connecting }: { connected: boolean; connecting: boolean }) {
  const c = usePalette();
  const reduced = useReducedMotion();
  const fill = { width: dotSize, height: dotSize, borderRadius: radius.round };
  return <View style={{ flexDirection: 'row', gap: dotSize }}>{dots.map(dot => <View key={dot}>
    <Animated.View style={[fill, { backgroundColor: connected && !connecting ? c.success : c.line,
      transitionProperty: 'backgroundColor', transitionDuration: motion.enter, transitionTimingFunction: cssEase.out,
      transitionDelay: connected && !connecting && !reduced ? dot * motion.stagger : 0 }]} />
    {/* Fade the light out where it is. The loop stops, but the dot does not jump. */}
    <Animated.View style={{ position: 'absolute', opacity: connecting ? 1 : 0,
      transitionProperty: 'opacity', transitionDuration: motion.exit, transitionTimingFunction: cssEase.out }}>
      <Animated.View style={[fill, { backgroundColor: c.brand }, reduced ? { opacity: 0.6 } : {
        opacity: 0, animationName: glow, animationDuration: motion.sweep, animationDelay: dot * motion.sweepStep,
        animationIterationCount: 'infinite', animationTimingFunction: cssEase.inOut,
        animationPlayState: connecting ? 'running' : 'paused' }]} />
    </Animated.View>
  </View>)}</View>;
}
