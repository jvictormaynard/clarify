import { useEffect, useState, type ReactNode } from 'react';
import { router } from 'expo-router';
import { Modal, Pressable, ScrollView, Text, useWindowDimensions, View } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withTiming } from 'react-native-reanimated';
import { scheduleOnRN } from 'react-native-worklets';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useClarify } from '../state/clarify';
import { t } from '../i18n';
import colors from '../../../shared/ui-colors.json';
import { ClarifyLogo } from './clarify-logo';
import { Group, IconButton, IconTile, NavigationRow, PressableScale, StatusPill, motion, space, titleMaxScale, type, ui, usePalette, useReducedMotion } from './ui';
import { SymbolView } from 'expo-symbols';

// Tab page header: a menu control and an optional accessory, then the page title.
export function WorkspaceHeader({ title, subtitle, accessory }: { title: string; subtitle?: string; accessory?: ReactNode }) {
  const c = usePalette();
  const [open, setOpen] = useState(false);
  return <>
    <View style={{ width: '100%', maxWidth: 640, alignSelf: 'center', paddingHorizontal: space.xs, paddingBottom: space.xxs }}>
      <View style={{ minHeight: 44, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}>
        <IconButton testID="workspace.menu" icon="line.3.horizontal" label={t('Abrir menu')} expanded={open} onPress={() => setOpen(true)} />
        <View style={{ minWidth: 44, alignItems: 'center' }}>{accessory}</View>
      </View>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs, paddingHorizontal: space.sm, paddingTop: space.xxs }}>
        {title === 'Clarify' && <ClarifyLogo size={30} />}
        <Text accessibilityRole="header" maxFontSizeMultiplier={titleMaxScale} style={[type.largeTitle, { color: c.text, flexShrink: 1 }]}>{title}</Text>
      </View>
      {subtitle && <Text style={[ui.body, { color: c.muted, paddingHorizontal: space.sm, paddingTop: space.xs }]}>{subtitle}</Text>}
    </View>
    <WorkspaceMenu open={open} onClose={() => setOpen(false)} />
  </>;
}

// Side menu. It slides from the leading edge on the iOS sheet curve and leaves faster than it enters.
// Reduce Motion keeps only the fade.
function WorkspaceMenu({ open, onClose }: { open: boolean; onClose: () => void }) {
  const c = usePalette();
  const reduced = useReducedMotion();
  const insets = useSafeAreaInsets();
  const { width } = useWindowDimensions();
  const { account } = useClarify();
  const panelWidth = Math.min(width * 0.86, 360);
  const [mounted, setMounted] = useState(open);
  const progress = useSharedValue(0);
  if (open && !mounted) setMounted(true);
  useEffect(() => {
    if (!mounted) return;
    if (open) progress.set(withTiming(1, { duration: motion.drawerEnter, easing: motion.easeSheet }));
    else progress.set(withTiming(0, { duration: motion.drawerExit, easing: motion.easeOut }, finished => {
      if (finished) scheduleOnRN(setMounted, false);
    }));
  }, [open, mounted, progress]);
  const travel = reduced ? 0 : panelWidth;
  const scrimOpacity = motion.scrimOpacity;
  const panel = useAnimatedStyle(() => ({
    opacity: travel === 0 ? progress.get() : 1,
    transform: [{ translateX: (progress.get() - 1) * travel }],
  }));
  const scrim = useAnimatedStyle(() => ({ opacity: progress.get() * scrimOpacity }));
  function navigate(path: '/account' | '/settings' | '/processing' | '/guide' | '/text-actions') {
    onClose(); router.push(path);
  }
  return <Modal visible={mounted} transparent animationType="none" onRequestClose={onClose} statusBarTranslucent>
    <View style={{ flex: 1 }}>
      <Animated.View pointerEvents="none" style={[{ position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, backgroundColor: colors.dark.background }, scrim]} />
      <Pressable accessibilityRole="button" accessibilityLabel={t('Fechar')} onPress={onClose} style={{ position: 'absolute', top: 0, right: 0, bottom: 0, left: 0 }} />
      <Animated.View accessibilityViewIsModal style={[{ width: panelWidth, flex: 1, backgroundColor: c.background,
        borderRightWidth: 0.5, borderRightColor: c.line, paddingTop: insets.top, paddingBottom: insets.bottom }, panel]}>
        <ScrollView contentContainerStyle={{ paddingHorizontal: space.md, paddingTop: space.xs, paddingBottom: space.md, gap: space.lg, flexGrow: 1 }}>
          <View style={[ui.row, { paddingLeft: space.xxs }]}>
            <ClarifyLogo size={28} />
            <IconButton icon="xmark" label={t('Fechar')} filled onPress={onClose} />
          </View>
          {/* The paired computer is what the iPhone depends on, so it leads the menu. */}
          <PressableScale testID="menu.processing" accessibilityRole="button" onPress={() => navigate('/processing')}
            style={[ui.card, { backgroundColor: c.card, borderColor: c.line, flexDirection: 'row', alignItems: 'center', gap: space.sm }]}>
            <IconTile icon="desktopcomputer" size={44} tint={c.text} />
            <View style={{ flex: 1, minWidth: 0, gap: space.xxs }}>
              <Text numberOfLines={1} maxFontSizeMultiplier={titleMaxScale} style={[type.headline, { color: c.text }]}>{account?.computer?.paired ? account.computer.computerName || t('Meu computador') : t('Conecte seu computador')}</Text>
              <StatusPill tone={account?.computer?.paired && account.computer.status === 'ready' ? 'ok' : account?.computer?.paired ? 'idle' : 'warning'}
                label={t(account?.computer?.paired ? (account.computer.status === 'ready' ? 'Disponível' : account.computer.status === 'offline' ? 'Indisponível' : 'Pendente') : 'Pendente')} />
            </View>
            <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} />
          </PressableScale>
          <Group>
            <NavigationRow testID="menu.actions" title={t('Gerenciar ações')} icon="wand.and.stars" onPress={() => navigate('/text-actions')} />
          </Group>
          <View style={{ flex: 1 }} />
          <Group>
            <NavigationRow testID="menu.guide" title={t('Como usar')} icon="questionmark.circle" onPress={() => navigate('/guide')} />
            <NavigationRow testID="menu.settings" title={t('Ajustes')} icon="gearshape" onPress={() => navigate('/settings')} />
            <NavigationRow testID="menu.account" title={t('Conta')} icon="person.crop.circle" onPress={() => navigate('/account')} />
          </Group>
        </ScrollView>
      </Animated.View>
    </View>
  </Modal>;
}
