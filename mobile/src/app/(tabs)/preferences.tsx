import { router, useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { ScrollView } from 'react-native';
import Core from '../../../modules/clarify-core';
import { Section, NavigationRow, ScreenHeader, TextButton, ToggleRow, ui, usePalette } from '../../components/ui';
import { report, useClarify } from '../../state/clarify';
import { destinationLabel } from '../../processing';
import { t } from '../../i18n';

export default function Preferences() {
  const c = usePalette();
  const { account } = useClarify();
  const [autocorrect, setAutocorrect] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loaded, setLoaded] = useState(false);
  useFocusEffect(useCallback(() => {
    let active = true;
    Core.getKeyboardAutocorrectEnabled().then(value => {
      if (active) { setAutocorrect(value); setLoaded(true); }
    }).catch(report);
    return () => { active = false; };
  }, []));
  async function changeAutocorrect(value: boolean) {
    if (saving) return;
    setSaving(true);
    try { await Core.setKeyboardAutocorrectEnabled(value); setAutocorrect(value); }
    catch (error) { report(error); }
    finally { setSaving(false); }
  }
  return <ScrollView testID="app.preferences" style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={ui.content} contentInsetAdjustmentBehavior="automatic">
    <ScreenHeader title={t('Ajustes')} action={<TextButton onPress={() => router.back()}>{t('Fechar')}</TextButton>} />
    <Section title={t('Conta e processamento')}>
      <NavigationRow testID="settings.account" title={t('Conta')} detail={account?.signedIn ? account.email : t('Entrar ou criar conta')} icon="person.crop.circle" onPress={() => router.push('/account')} />
      <NavigationRow testID="settings.processing" title={t(account?.mode === 'computer' ? 'Meu computador' : 'Processamento')} detail={t(destinationLabel(account))} icon="desktopcomputer" onPress={() => router.push('/processing')} />
    </Section>
    <Section title={t('Ditado e teclado')}>
      <NavigationRow testID="settings.output" title={t('Estilo do ditado')} detail={t('Edição, tom e idioma de saída')} icon="textformat" onPress={() => router.push('/output')} />
      <NavigationRow testID="settings.microphone" title={t('Microfone e teclado')} icon="keyboard" onPress={() => router.push('/microphone')} />
      <ToggleRow testID="settings.autocorrect" icon="textformat.abc" title={t('Correção automática')} detail={t('Mostra sugestões e corrige palavras ao digitar no teclado Clarify.')}
        value={autocorrect} disabled={!loaded || saving} onValueChange={value => void changeAutocorrect(value)} />
    </Section>
    <Section title={t('Privacidade e ajuda')}>
      <NavigationRow testID="settings.privacy" title={t('Histórico e privacidade')} icon="lock.shield" onPress={() => router.push('/privacy')} />
      <NavigationRow testID="settings.guide" title={t('Como usar')} icon="questionmark.circle" onPress={() => router.push('/guide')} />
    </Section>
  </ScrollView>;
}
