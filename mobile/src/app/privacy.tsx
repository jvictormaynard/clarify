import { t } from '../i18n';
import { useEffect, useState } from 'react';
import { Alert, ScrollView, Text } from 'react-native';
import Core from '../../modules/clarify-core';
import { ActionRow, Group, Section, ToggleRow, ui, usePalette } from '../components/ui';
import { isBusy, report, useClarify } from '../state/clarify';

export default function Details() {
  const c = usePalette();
  const { state, refresh, accountBusy, account } = useClarify();
  const [action, setAction] = useState('');
  const [metrics, setMetrics] = useState<boolean | null>(null);
  useEffect(() => {
    let active = true;
    Core.getUsageMetricsEnabled().then(value => { if (active) setMetrics(value); }).catch(report);
    return () => { active = false; };
  }, []);
  const busy = isBusy(state) || accountBusy || !!account?.busy || !!action;
  async function perform(name: string, operation: () => Promise<unknown>) {
    setAction(name);
    try { await operation(); } catch (error) { report(error); } finally { setAction(''); }
  }
  return <ScrollView style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={ui.content} contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled">
    <Section title={t('Onde ficam seus dados')}>
      <Text style={[ui.body, { color: c.muted }]}>{t(account?.mode === 'computer' ? 'O histórico desta conexão fica neste iPhone.' : "Novos ditados da conta são sincronizados entre seus dispositivos. Registros antigos e ditados sem conta permanecem neste iPhone.")}</Text>
      <Text style={[ui.body, { color: c.muted }]}>{t('O áudio completo fica neste iPhone até você excluir. Apagar o histórico remove os textos. Os áudios restantes continuam como itens no histórico.')}</Text>
    </Section>
    <Group>
      <ActionRow title={t("Apagar histórico")} loading={action === 'history'} disabled={busy || !account} destructive onPress={() => Alert.alert(t("Apagar todo o histórico?"), account?.mode === 'computer' ? t('Esta ação apaga somente o histórico desta conexão neste iPhone.') : account?.historyAccount ? t("Esta ação apaga o histórico da conta em todos os dispositivos e os registros locais deste iPhone. Seu dicionário será mantido.") : t("Esta ação remove todos os textos salvos neste iPhone. Seu dicionário e sua chave serão mantidos."), [{ text: t("Cancelar"), style: 'cancel' }, { text: t("Apagar"), style: 'destructive', onPress: () => void perform('history', () => Core.clearHistory(account?.historyContext ?? '').then(refresh)) }])} />
    </Group>
    <Group>
      <ToggleRow title={t('Compartilhar dados de uso')} value={metrics === true}
        detail={t('O Railway registra seu IP por até 90 dias. O Clarify envia estatísticas de uso, erros e tempo de espera por modo de processamento, sem áudio, texto ou ID da conta.')}
        disabled={metrics === null || !!action}
        onValueChange={value => void perform('metrics', async () => {
          await Core.setUsageMetricsEnabled(value);
          setMetrics(value);
        })} />
    </Group>
  </ScrollView>;
}
