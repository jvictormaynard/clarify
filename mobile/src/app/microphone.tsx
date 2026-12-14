import { t } from '../i18n';
import { useCallback, useState } from 'react';
import { useFocusEffect } from 'expo-router';
import { Linking, ScrollView, Text, View } from 'react-native';
import Core from '../../modules/clarify-core';
import { Button, Card, IconTile, StatusPill, Steps, Section, ToggleRow, space, type, ui, usePalette } from '../components/ui';
import { isBusy, report, useClarify } from '../state/clarify';

export default function Details() {
  const c = usePalette();
  const { state, refresh, activate, activating, accountBusy, account } = useClarify();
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
  const [action, setAction] = useState('');
  const busy = isBusy(state) || accountBusy || !!account?.busy || !!action;
  async function perform(name: string, operation: () => Promise<unknown>) {
    setAction(name);
    try { await operation(); } catch (error) { report(error); } finally { setAction(''); }
  }
  return <ScrollView style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={ui.content} contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled">
    <Card style={{ gap: space.md }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <IconTile icon={state.sessionActive ? 'mic.fill' : 'mic.slash'} size={44} tint={state.sessionActive ? c.background : c.muted} background={state.sessionActive ? c.text : c.accentSoft} />
        <View style={{ flex: 1, minWidth: 0, gap: space.xxs }}>
          <Text accessibilityRole="header" style={[type.headline, { color: c.text }]}>{t('Microfone')}</Text>
          <StatusPill tone={state.sessionActive ? 'ok' : 'idle'} label={t(state.sessionActive ? 'Ativo' : 'Desativado')} />
        </View>
      </View>
      <Text style={[ui.small, { color: c.muted }]}>{t('Depois de ativado, fica pronto até você desativar. Cada gravação pode durar até 5 minutos.')}</Text>
      <Button primary={!state.sessionActive} loading={activating || action === 'microphone'} disabled={busy || !state.configured} onPress={() => void perform('microphone', () => state.sessionActive ? Core.deactivate().then(refresh) : activate())}>{state.sessionActive ? t("Desativar microfone") : t("Ativar microfone")}</Button>
    </Card>
    <View style={{ gap: space.xs }}>
      <Section title={t('Teclado')}>
        <ToggleRow testID="settings.autocorrect" title={t('Correção automática')} detail={t('Mostra sugestões e corrige palavras ao digitar no teclado Clarify.')}
          value={autocorrect} disabled={!loaded || saving} onValueChange={value => void changeAutocorrect(value)} />
      </Section>
      <Steps items={[t('Abra os Ajustes do iPhone.'), t('Toque em Geral › Teclado › Teclados › Adicionar Novo Teclado e escolha Clarify.'), t('Toque em Clarify e ative “Acesso Total”.'), t('Em qualquer app, toque no globo e escolha Clarify.')]} />
    </View>
    <Button onPress={() => void Linking.openSettings().catch(report)}>{t("Abrir Ajustes do iPhone")}</Button>
    {Core.keyboardDiagnosticAvailable && <Button loading={action === 'keyboard-test'} disabled={busy} onPress={() => void perform('keyboard-test', () => Core.openKeyboardDiagnostic())}>{t("Teste de abertura do teclado")}</Button>}
  </ScrollView>;
}
