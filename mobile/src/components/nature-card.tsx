import type { ReactNode } from 'react';
import { ImageBackground, Text, View } from 'react-native';
import colors from '../../../shared/ui-colors.json';
import { ButtonSurface, radius, space, type, ui } from './ui';

const landscapes = {
  dictionary: require('../../assets/guides/guide-dictionary-landscape.webp'),
  snippets: require('../../assets/guides/guide-snippets-landscape.webp'),
  actions: require('../../assets/guides/guide-actions-landscape.webp'),
};

// Repository-owned desktop landscapes, bundled locally for offline iOS use.
export function NatureCard({ kind, title, detail, children }: { kind: keyof typeof landscapes; title: string; detail: string; children?: ReactNode }) {
  return <View style={{ borderRadius: radius.hero, borderCurve: 'continuous', overflow: 'hidden' }}>
    <ImageBackground source={landscapes[kind]} resizeMode="cover">
      <View style={{ backgroundColor: kind === 'snippets' ? '#2a140999' : '#07171d99', padding: space.lg, paddingTop: space.xl, gap: space.xs }}>
        <Text accessibilityRole="header" style={[type.title, { color: colors.dark.foreground }]}>{title}</Text>
        <Text style={[ui.body, { color: colors.dark.foreground, opacity: 0.86 }]}>{detail}</Text>
        {children && <View style={{ paddingTop: space.sm }}><ButtonSurface.Provider value="image">{children}</ButtonSurface.Provider></View>}
      </View>
    </ImageBackground>
  </View>;
}
