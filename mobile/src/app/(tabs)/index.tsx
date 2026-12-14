import { t, uiLanguage } from "../../i18n";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { ActivityIndicator, Alert, SectionList, Text, View } from 'react-native';
import Core, { type HistoryEntry, type RecoveryRecording } from '../../../modules/clarify-core';
import { ActionRow, Button, Card, Divider, EditorSheet, EmptyState, Group, IconButton, Notice, space, type, ui, usePalette } from '../../components/ui';
import { ComputerChip } from '../../components/computer-connection';
import { report, useClarify } from '../../state/clarify';
import { MicrophoneSwitch } from '../../components/microphone-switch';
import { WorkspaceHeader } from '../../components/workspace-header';

import { groupHistory, historyDayTitle } from '../../history';


import { HistoryItem } from '../../components/history-item';

import { RecordButton } from '../../components/record-button';

const timestamp = (value: number) => new Date(value * 1000).toLocaleString(uiLanguage, { dateStyle: 'medium', timeStyle: 'short' });

export default function Home() {
  const c = usePalette();
  const { state, account, activate, refresh, setKeyboardEntry, setKeyboardToken } = useClarify();
  const params = useLocalSearchParams<{ activate?: string; request?: string; token?: string }>();
  const handled = useRef('');
  useEffect(() => {
    const source = params.activate;
    if (!source || (source !== 'keyboard' && source !== 'activity')) return;
    const id = `${source}:${params.request ?? ''}`;
    if (handled.current === id) return;
    handled.current = id;
    setKeyboardEntry(source === 'keyboard');
    const token = source === 'keyboard' ? params.token : undefined;
    setKeyboardToken(token);
    router.setParams({ activate: undefined, request: undefined, token: undefined });
    void refresh().then(async (next) => {
      if (!next.configured) { router.navigate('/settings'); return; }
      await activate(token);
    }).catch(report);
  }, [params.activate, params.request, params.token, activate, refresh, setKeyboardEntry, setKeyboardToken]);
  const [entries, setEntries] = useState<HistoryEntry[]>([]);
  const [recordings, setRecordings] = useState<RecoveryRecording[]>([]);
  const [pageContext, setPageContext] = useState('');
  const currentContext = useRef(account?.historyContext);
  useLayoutEffect(() => { currentContext.current = account?.historyContext; }, [account?.historyContext]);
  const [cursor, setCursor] = useState<string | undefined>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [selection, setSelected] = useState<HistoryEntry | null>(null);
  const selected = selection && selection.context === account?.historyContext ? entries.find(entry => entry.id === selection.id) ?? selection : null;
  const [original, setOriginal] = useState(false);
  const [action, setAction] = useState<'copy' | 'delete' | null>(null);
  const generation = useRef(0);
  const pending = useRef(false);
  const load = useCallback(async (before = '', append = false) => {
    if (append && pending.current) return;
    const id = append ? generation.current : ++generation.current;
    const context = currentContext.current;
    pending.current = true; setLoading(true); setError(false);
    try {
      const [page, audio] = await Promise.all([Core.getHistory(before), Core.getRecoveryRecordings()]);
      if (id !== generation.current || context !== currentContext.current || page.context !== currentContext.current) return;
      setPageContext(page.context);
      setRecordings(audio.filter(row => !row.linked));
      setEntries((previous) => append ? [...previous, ...page.entries] : page.entries);
      setCursor(page.nextCursor);
    } catch { if (id === generation.current) setError(true); }
    finally { if (id === generation.current) { pending.current = false; setLoading(false); } }
  }, []);
  useFocusEffect(useCallback(() => {
    void load();
    return () => { generation.current++; pending.current = false; };
  // The native library revision invalidates the focused page, including keyboard dictations.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, state.libraryRevision, account?.historyContext]));
  const remove = (entry: HistoryEntry) => Alert.alert(t("Excluir transcrição?"), (account?.mode === 'computer' || entry.localOnly ? t("Este texto será removido do histórico deste iPhone.") : t("Este texto será removido do histórico da sua conta em todos os dispositivos.")) + (entry.recording ? " " + t("O áudio salvo neste dispositivo também será excluído.") : ""), [
    { text: t("Cancelar"), style: 'cancel' }, { text: t("Excluir"), style: 'destructive', onPress: () => {
      setAction('delete');
      void Core.deleteHistory(entry.id, entry.localOnly, entry.context).then(async () => { setSelected(null); await refresh(); await load(); }).catch(report).finally(() => setAction(null));
    } },
  ]);
  type Item = HistoryEntry & { audioOnly?: boolean };
  const visible: Item[] = pageContext === account?.historyContext ? [...entries, ...recordings.map(recording => ({
    id: `audio:${recording.id}`, createdAt: recording.createdAt, transcript: '', text: t(recording.processing ? 'Processando áudio…' : recording.status === 'complete' ? 'Áudio salvo' : 'Áudio não processado'),
    rewritten: false, sourceDevice: 'mobile' as const, localOnly: true, context: account?.historyContext ?? '', recording, audioOnly: true,
  }))] : [];
  const sections = groupHistory(visible);
  const [today, setToday] = useState(() => new Date());
  useEffect(() => {
    const next = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
    const timer = setTimeout(() => setToday(new Date()), Math.max(0, next.getTime() - Date.now()));
    return () => clearTimeout(timer);
  }, [today]);
  return <>
    <SectionList style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={[ui.content, { gap: 0 }]} contentInsetAdjustmentBehavior="automatic"
      sections={sections} stickySectionHeadersEnabled={false} keyExtractor={(entry) => `${entry.localOnly ? 'local' : 'account'}:${entry.id}`}
      onEndReached={() => { if (cursor) void load(cursor, true); }} onEndReachedThreshold={0.4}
      ListHeaderComponent={<View testID="app.home" collapsable={false} style={{ gap: space.md }}>
        <View style={{ marginHorizontal: -space.lg }}><WorkspaceHeader title="Clarify" accessory={<ComputerChip />} /></View>
        {/* One dictation card: the keyboard switch, then the hold-to-talk control. */}
        <Card style={{ padding: 0, gap: 0 }}>
          <View style={{ paddingHorizontal: space.md, paddingVertical: space.sm }}><MicrophoneSwitch bare /></View>
          {account?.mode === 'computer' && <>
            <Divider />
            <View style={{ alignItems: 'center', gap: space.sm, paddingTop: space.xxl, paddingBottom: space.xl, paddingHorizontal: space.md }}>
              <RecordButton />
              <Text style={[ui.small, { color: c.muted, textAlign: 'center' }]}>{t('Segure para falar. Deslize para cima para travar.')}</Text>
            </View>
          </>}
        </Card>
        {state.phase === 'error' && !state.textOperation && state.message && <Notice tone="danger">{t(state.message)}</Notice>}
        {sections.length > 0 && <View style={{ paddingTop: space.md, paddingHorizontal: space.xxs }}><Text accessibilityRole="header" style={[type.title, { color: c.text }]}>{t('Histórico')}</Text></View>}
      </View>}
      renderSectionHeader={({ section }) => <View style={{ paddingTop: space.lg, paddingBottom: space.xs, paddingHorizontal: space.xxs }}><Text accessibilityRole="header" style={[type.label, { color: c.muted }]}>{historyDayTitle(section.date, today, uiLanguage, t("Hoje"))}</Text></View>}
      renderItem={({ item, index, section }) => <HistoryItem entry={item} first={index === 0} last={index === section.data.length - 1}
        onOpen={() => { setOriginal(false); setSelected(item); }} onDelete={() => remove(item)} />}
      ListEmptyComponent={!loading && !error ? <View style={{ paddingTop: space.xs }}><EmptyState title={t('Seu histórico está vazio')}
        detail={account?.historyAccount ? t("Seus próximos ditados aparecerão aqui e nos dispositivos conectados à sua conta.") : t("Seus próximos ditados aparecerão aqui. O histórico fica somente neste iPhone.")}>
        </EmptyState></View> : null}
      ListFooterComponent={loading ? <ActivityIndicator style={{ padding: space.lg }} /> : error ? <View style={{ paddingTop: space.md }}><Button onPress={() => void load()}>{t("Tentar carregar novamente")}</Button></View> : cursor ? <View style={{ paddingTop: space.md }}><Button onPress={() => void load(cursor, true)}>{t("Carregar mais")}</Button></View> : null}
    />
    <EditorSheet visible={selected !== null} onRequestClose={() => setSelected(null)} header={<View style={[ui.row, { paddingLeft: space.lg, paddingRight: space.sm, paddingTop: space.md }]}>
        <View style={{ flex: 1, gap: 2 }}>
          <Text accessibilityRole="header" style={[type.title, { color: c.text }]}>{t("Transcrição")}</Text>
          {selected && <Text style={[ui.small, { color: c.muted }]}>{timestamp(selected.createdAt)}</Text>}
        </View>
        <IconButton icon="xmark" label={t("Fechar")} filled onPress={() => setSelected(null)} />
      </View>}>
      {selected && <>
        <Card><Text selectable style={[ui.body, { color: c.text, lineHeight: 24 }]}>{original ? selected.transcript : selected.text}</Text></Card>
        <Group>
          <ActionRow title={t("Copiar texto")} loading={action === 'copy'} disabled={action !== null} onPress={() => { setAction('copy'); void Core.copyText(original ? selected.transcript : selected.text).then(() => Alert.alert('Clarify', t("Texto copiado."))).catch(report).finally(() => setAction(null)); }} />
          {selected.rewritten && <ActionRow title={original ? t("Mostrar texto revisado") : t("Mostrar transcrição original")} disabled={action !== null} onPress={() => setOriginal(!original)} />}
        </Group>
        <Group>
          <ActionRow title={t("Excluir transcrição")} destructive loading={action === 'delete'} disabled={action !== null} onPress={() => remove(selected)} />
        </Group>
      </>}
    </EditorSheet>
  </>;
}
