import { t } from '../i18n';
import { useCallback, useState } from 'react';
import { useFocusEffect } from 'expo-router';
import { Alert, Linking, ScrollView, Text, View } from 'react-native';
import Core from '../../modules/clarify-core';
import { ActionRow, Button, Card, IconTile, StatusPill, Steps, Section, ToggleRow, space, type, ui, usePalette } from '../components/ui';
import { isBusy, report, useClarify } from '../state/clarify';

export default function Details() {
  const c = usePalette();
  const { state, refresh, activate, activating, accountBusy, account } = useClarify();
  const [autocorrect, setAutocorrect] = useState(false);
  const [learning, setLearning] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loaded, setLoaded] = useState(false);
  useFocusEffect(useCallback(() => {
    let active = true;
    Promise.all([Core.getKeyboardAutocorrectEnabled(), Core.getKeyboardLearningEnabled()]).then(([value, enabled]) => {
      if (active) { setAutocorrect(value); setLearning(enabled); setLoaded(true); }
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
  async function resetLearning(enabled: boolean) {
    if (saving) return;
    setSaving(true);
    try {
      await Core.resetKeyboardLearning(enabled);
      setLearning(enabled);
      if (enabled && learning) Alert.alert(t('Dados de aprendizado apagados.'));
    } catch (error) { report(error); }
    finally { setSaving(false); }
  }
  function confirmReset(keepLearning: boolean) {
    Alert.alert(t('Apagar dados de aprendizado?'), t(keepLearning
      ? 'O teclado voltará a aprender a partir de agora.'
      : 'Ao desativar, você apaga as contagens deste iPhone.'), [
      { text: t('Cancelar'), style: 'cancel' },
      { text: t('Apagar'), style: 'destructive', onPress: () => void resetLearning(keepLearning) },
    ]);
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
        <ToggleRow testID="settings.learning" title={t('Personalizar sugestões')}
          detail={t('Com a correção ativa, o teclado conta palavras e pares frequentes apenas neste iPhone. Desativar apaga as contagens.')}
          value={learning} disabled={!loaded || saving || (!autocorrect && !learning)}
          onValueChange={value => value ? void resetLearning(true) : confirmReset(false)} />
        {learning && <ActionRow testID="settings.clearLearning" title={t('Apagar dados de aprendizado')}
          disabled={saving} destructive onPress={() => confirmReset(true)} />}
      </Section>
      <Steps items={[t('Abra os Ajustes do iPhone.'), t('Toque em Geral › Teclado › Teclados › Adicionar Novo Teclado e escolha Clarify.'), t('Toque em Clarify e ative “Acesso Total”.'), t('Em qualquer app, toque no globo e escolha Clarify.')]} />
    </View>
    <Button onPress={() => void Linking.openSettings().catch(report)}>{t("Abrir Ajustes do iPhone")}</Button>
    {Core.keyboardDiagnosticAvailable && <Button loading={action === 'keyboard-test'} disabled={busy} onPress={() => void perform('keyboard-test', () => Core.openKeyboardDiagnostic())}>{t("Teste de abertura do teclado")}</Button>}
  </ScrollView>;
}
