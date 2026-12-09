import { useRef, useState, type ReactNode } from 'react';
import { requireNativeView } from 'expo';
import { Alert, Pressable, Text, View, type NativeSyntheticEvent, type ViewProps } from 'react-native';
import { SymbolView } from 'expo-symbols';
import Core, { type HistoryEntry } from '../../modules/clarify-core';
import { t, uiLanguage } from '../i18n';
import { historyTime } from '../history';
import { isBusy, report, useClarify } from '../state/clarify';
import { TableRow, space, ui, useLargeText, usePalette } from './ui';

type MenuAction = { id: string; title: string; systemImage: string; disabled: boolean; destructive?: boolean };
const ContextMenu = requireNativeView<ViewProps & {
  menuID: string; actions: MenuAction[]; children: ReactNode;
  onAction: (event: NativeSyntheticEvent<{ id: string; menuID: string }>) => void;
}>('ClarifyCore', 'HistoryContextMenu');

type Item = HistoryEntry & { audioOnly?: boolean };
export function HistoryItem({ entry, first, last, onOpen, onDelete }: {
  entry: Item; first: boolean; last: boolean; onOpen: () => void; onDelete: () => void;
}) {
  const c = usePalette();
  const large = useLargeText();
  const { state, account, accountBusy, refresh } = useClarify();
  const [action, setAction] = useState('');
  const pending = useRef(false);
  const recording = entry.recording;
  const busy = !!action || isBusy(state) || accountBusy || !!account?.busy || !!recording?.processing;
  const playing = !!recording && state.playingRecordingID === recording.id;
  const failed = !!recording && recording.status !== 'complete' && !recording.processing;
  const menuID = JSON.stringify([entry.context, entry.localOnly, entry.id]);
  async function perform(name: string, operation: () => Promise<unknown>) {
    if (pending.current || entry.context !== (account?.historyContext ?? '')) return;
    pending.current = true; setAction(name);
    try { await operation(); await refresh(); }
    catch (error) { report(error); }
    finally { pending.current = false; setAction(''); }
  }
  const retry = () => { if (recording && !busy && state.configured) void perform('retry', () => Core.reprocessRecording(recording.id, entry.context)); };
  const remove = () => {
    if (!entry.audioOnly) { onDelete(); return; }
    if (!recording) return;
    Alert.alert(t('Excluir transcrição?'), t('Esta ação remove o áudio salvo deste iPhone.'), [
      { text: t('Cancelar'), style: 'cancel' },
      { text: t('Excluir'), style: 'destructive', onPress: () => { void perform('delete', () => Core.deleteRecoveryRecording(recording.id)); } },
    ]);
  };
  const actions: MenuAction[] = [
    ...(!entry.audioOnly ? [{ id: 'copy', title: t('Copiar texto'), systemImage: 'doc.on.doc', disabled: !!action }] : []),
    ...(recording ? [
      { id: 'play', title: t(playing ? 'Pausar áudio' : 'Reproduzir áudio'), systemImage: playing ? 'pause' : 'play', disabled: !!action || ['recording', 'locked'].includes(state.phase) },
      { id: 'retry', title: t('Tentar transcrição novamente'), systemImage: 'arrow.clockwise', disabled: busy || !state.configured },
      { id: 'undo', title: t('Desfazer edição de IA'), systemImage: 'arrow.uturn.backward', disabled: busy || !entry.rewritten || entry.text === entry.transcript },
      { id: 'export', title: t('Extrair áudio'), systemImage: 'square.and.arrow.up', disabled: !!action },
    ] : []),
    { id: 'delete', title: t('Excluir transcrição'), systemImage: 'trash', disabled: busy, destructive: true },
  ];
  function choose(id: string) {
    const selected = actions.find(item => item.id === id);
    if (!selected || selected.disabled || entry.context !== (account?.historyContext ?? '')) return;
    switch (id) {
      case 'copy': void perform('copy', () => Core.copyText(entry.text)); break;
      case 'retry': retry(); break;
      case 'delete': remove(); break;
      case 'play': if (recording) void perform('play', () => Core.playRecoveryRecording(recording.id)); break;
      case 'undo': if (recording) void perform('undo', () => Core.undoRecoveryEdit(recording.id, entry.context)); break;
      case 'export': if (recording) void perform('export', () => Core.exportRecoveryRecording(recording.id)); break;
    }
  }
  const duration = Math.max(0, Math.floor(recording?.duration ?? 0));
  const time = `${Math.floor(duration / 60)}:${String(duration % 60).padStart(2, '0')}`;
  const source = entry.sourceDevice === 'desktop' ? 'Desktop' : 'Mobile';
  const text = failed ? t('Tentar transcrever áudio de {duration}.', { duration: time }) : entry.text;
  return <ContextMenu style={{ width: '100%' }} menuID={menuID} actions={actions}
    onAction={event => { if (event.nativeEvent.menuID === menuID) choose(event.nativeEvent.id); }}>
    <TableRow first={first} last={last}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 16 }}>
        <Pressable accessibilityRole={entry.audioOnly ? undefined : 'button'} accessibilityLabel={`${text}. ${historyTime(entry.createdAt, uiLanguage)}. ${source}`}
          accessibilityActions={actions.filter(item => !item.disabled).map(item => ({ name: item.id, label: item.title }))}
          onAccessibilityAction={event => choose(event.nativeEvent.actionName)}
          onPress={entry.audioOnly ? undefined : onOpen} style={({ pressed }) => ({ flex: 1, minWidth: 0, flexDirection: large ? 'column' : 'row', alignItems: 'flex-start', gap: large ? space.xxs : 14, opacity: pressed && !entry.audioOnly ? 0.6 : 1 })}>
          {/* At accessibility sizes the time and source go above the text instead of in a narrow column. */}
          <View style={large ? { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: space.sm, rowGap: 2 } : { alignItems: 'flex-start', gap: 4, width: 64, flexShrink: 0, paddingTop: 2 }}>
            <Text style={[ui.small, { color: c.muted, fontVariant: ['tabular-nums'] }]}>{historyTime(entry.createdAt, uiLanguage)}</Text>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
              <SymbolView name={entry.sourceDevice === 'desktop' ? 'desktopcomputer' : 'iphone'} size={13} tintColor={c.muted} accessible={false} />
              <Text style={[ui.small, { color: c.muted }]}>{source}</Text>
            </View>
          </View>
          <Text numberOfLines={large ? 6 : 4} style={[ui.body, { color: failed ? c.warning : entry.audioOnly ? c.muted : c.text, flex: large ? undefined : 1, minWidth: 0, alignSelf: 'stretch' }]}>{text}</Text>
        </Pressable>
        {failed && <Pressable accessibilityRole="button" accessibilityLabel={t('Tentar transcrição novamente')}
          disabled={busy || !state.configured} onPress={retry}
          style={{ minWidth: 44, minHeight: 44, borderRadius: 22, backgroundColor: c.warningSoft, alignItems: 'center', justifyContent: 'center', opacity: busy ? 0.4 : 1 }}>
          <SymbolView name="arrow.clockwise" size={21} tintColor={c.warning} accessible={false} />
        </Pressable>}
      </View>
    </TableRow>
  </ContextMenu>;
}
