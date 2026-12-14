import { useEffect } from 'react';
import { ImageBackground, Text, View } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import colors from '../../../shared/ui-colors.json';
import { t } from '../i18n';
import { art } from './feature-art';
import { motion, radius, space, type, useMotionPreference } from './ui';

// Illustrate a spoken reply turning into text. This example never opens a session.
export function OnboardingDemo() {
  const reduced = useMotionPreference();
  const reply = useSharedValue(0);
  useEffect(() => {
    if (reduced !== false) return;
    const timer = setTimeout(() => {
      reply.set(withTiming(1, { duration: motion.enter, easing: motion.easeOut }));
    }, 850);
    return () => clearTimeout(timer);
  }, [reply, reduced]);
  // Fade the bars out before the reply appears so they never cover the words.
  const wave = useAnimatedStyle(() => ({
    opacity: Math.max(0, 1 - 2 * reply.get()), transform: [{ scale: 1 - 0.1 * reply.get() }],
  }));
  const message = useAnimatedStyle(() => ({
    opacity: Math.max(0, 2 * reply.get() - 1), transform: [{ translateY: motion.enterOffset * (1 - reply.get()) }],
  }));
  const bubble = { borderRadius: radius.hero, paddingVertical: space.sm, paddingHorizontal: space.md };
  return <ImageBackground source={art.voice} resizeMode="cover" accessible={false}
    style={{ borderRadius: radius.hero, overflow: 'hidden', backgroundColor: colors.dark.background, padding: space.lg, gap: space.sm }}>
    <View style={{ ...bubble, alignSelf: 'flex-start', borderBottomLeftRadius: space.xxs, backgroundColor: colors.dark.surface }}>
      <Text style={[type.callout, { color: colors.dark.foreground }]}>{t('Quando podemos conversar?')}</Text>
    </View>
    <View style={{ alignSelf: 'flex-end', justifyContent: 'center' }}>
      {!reduced && <Animated.View accessible={false} style={[wave, { position: 'absolute', right: 0, flexDirection: 'row', gap: space.xxs,
        alignItems: 'center', backgroundColor: colors.light.surface, ...bubble }]}>
        {[6, 12, 20, 10, 16, 8, 14, 18, 10, 6].map((height, index) =>
          <View key={index} style={{ width: 3, height, borderRadius: radius.round, backgroundColor: colors.light.foreground }} />)}
      </Animated.View>}
      <Animated.View style={[!reduced && message, { ...bubble, borderBottomRightRadius: space.xxs, backgroundColor: colors.light.surface }]}>
        <Text style={[type.callout, { color: colors.light.foreground }]}>{t('Olá! Podemos conversar amanhã?')}</Text>
      </Animated.View>
    </View>
  </ImageBackground>;
}
