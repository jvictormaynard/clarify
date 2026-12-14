import { router } from 'expo-router';
import { ScrollView, Text, View } from 'react-native';
import { SymbolView } from 'expo-symbols';
import { Group, IconButton, NavigationRow, PressableScale, ScreenHeader, radius, space, type, ui, useLargeText, usePalette } from '../../components/ui';
import { useClarify } from '../../state/clarify';
import { destinationLabel } from '../../processing';
import { t } from '../../i18n';

export default function Preferences() {
  const c = usePalette();
  const large = useLargeText();
  // At accessibility sizes, the row's own padding supplies the page inset.
  const groupStyle = large ? { marginHorizontal: -space.sm } : undefined;
  const { account, state } = useClarify();
  const email = account?.signedIn ? account.email : '';
  const identity = email || t('Entrar ou criar conta');
  return <ScrollView testID="app.preferences" style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={ui.content} contentInsetAdjustmentBehavior="automatic">
    <ScreenHeader title={t('Ajustes')} action={<IconButton icon="xmark" filled label={t('Fechar')} onPress={() => router.back()} />} />
    <PressableScale testID="settings.account" accessibilityRole="button" accessibilityLabel={`${t('Conta')}, ${identity}`}
      onPress={() => router.push('/account')} style={[ui.row, { paddingVertical: space.xs }]}>
      {!large && <View style={{ width: 56, height: 56, borderRadius: radius.round, backgroundColor: c.accentSoft, alignItems: 'center', justifyContent: 'center' }}>
        {email ? <Text style={[type.title, { color: c.text }]} allowFontScaling={false}>{Array.from(email)[0]?.toUpperCase()}</Text>
          : <SymbolView name="person.fill" size={24} tintColor={c.muted} accessible={false} />}
      </View>}
      <View style={{ flex: 1, gap: space.xxs }}>
        <Text style={[type.headline, { color: c.text }]}>{t('Conta')}</Text>
        <Text style={[type.callout, { color: c.muted }]}>{identity}</Text>
      </View>
      <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} />
    </PressableScale>
    <Group style={groupStyle}>
      <NavigationRow testID="settings.processing" title={t(account?.mode === 'computer' ? 'Meu computador' : 'Processamento')}
        detail={t(destinationLabel(account))} icon="desktopcomputer" onPress={() => router.push('/processing')} />
      <NavigationRow testID="settings.microphone" title={t('Microfone e teclado')} detail={t(state.sessionActive ? 'Microfone ativo' : 'Microfone desativado')}
        icon="keyboard" onPress={() => router.push('/microphone')} />
    </Group>
    <Group style={groupStyle}>
      <NavigationRow testID="settings.privacy" title={t('Histórico e privacidade')} icon="lock.shield" onPress={() => router.push('/privacy')} />
      <NavigationRow testID="settings.guide" title={t('Como usar')} icon="questionmark.circle" onPress={() => router.push('/guide')} />
    </Group>
  </ScrollView>;
}
