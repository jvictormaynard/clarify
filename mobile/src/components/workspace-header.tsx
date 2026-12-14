import type { ReactNode } from 'react';
import { router } from 'expo-router';
import { Text, View } from 'react-native';
import { t } from '../i18n';
import { ClarifyLogo } from './clarify-logo';
import { IconButton, size, space, titleMaxScale, type, useLargeText, usePalette } from './ui';

export function WorkspaceHeader({ title, subtitle, accessory }: { title: string; subtitle?: string; accessory?: ReactNode }) {
  const c = usePalette();
  const large = useLargeText();
  const home = title === 'Clarify';
  const heading = <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs, flexShrink: 1 }}>
    {home && <ClarifyLogo size={30} />}
    <Text accessibilityRole="header" maxFontSizeMultiplier={titleMaxScale} style={[type.largeTitle, { color: c.text, flexShrink: 1 }]}>{title}</Text>
  </View>;
  return <View style={{ width: '100%', maxWidth: size.contentMax, alignSelf: 'center', paddingHorizontal: space.lg, paddingTop: space.xs, gap: space.xs }}>
    <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginRight: -space.xs }}>
      {large && !home ? accessory : heading}
      <View style={{ flexDirection: 'row', alignItems: 'center', marginLeft: 'auto' }}>
        {!large && !home && accessory}
        <IconButton testID="workspace.settings" filled icon="gearshape" label={t('Ajustes')} onPress={() => router.push('/settings')} />
      </View>
    </View>
    {large && !home && heading}
    {home && <View style={{ alignSelf: 'flex-start', maxWidth: '100%' }}>{accessory}</View>}
    {subtitle && <Text style={[type.callout, { color: c.muted }]}>{subtitle}</Text>}
  </View>;
}
