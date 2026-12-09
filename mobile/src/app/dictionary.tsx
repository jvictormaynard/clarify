import { t } from "../i18n";
import { useState } from 'react';
import { useIsFocused } from 'expo-router';
import { ActivityIndicator, Alert, FlatList, Text, View } from 'react-native';
import { SymbolView } from 'expo-symbols';
import { SafeAreaView } from 'react-native-safe-area-context';
import Core, { type VocabularyEntry } from '../../modules/clarify-core';
import { ActionRow, Button, Card, EditorSheet, EmptyState, Field, Group, ModalHeader, Notice, SearchField, TableRow, ToggleRow, space, type, ui, usePalette } from '../components/ui';
import { ComputerLibraryLocation, ComputerLibraryProblem, libraryProblem, useLibraryList, type LibraryProblem } from '../components/computer-library';
import { isBusy, report, useClarify } from '../state/clarify';


const empty = (): VocabularyEntry => ({ term: '', pronunciation: '', aliases: [], enabled: true });
const key = (entry: VocabularyEntry) => entry.term.trim().toLocaleLowerCase();
const readDictionary = () => Core.getDictionary();
export default function Dictionary() {
  const c = usePalette();
  const { account } = useClarify();
  const scope = account?.historyContext ?? 'guest';
  return <SafeAreaView edges={[]} style={{ flex: 1, backgroundColor: c.background }}>
    <Words key={scope} />
  </SafeAreaView>;
}

// `original` identifies the row being edited, so a reloaded list can keep the edit.
type Editing = { original: string | null; value: VocabularyEntry; base: VocabularyEntry[] };

function Words() {
  const c = usePalette();
  const focused = useIsFocused();
  const { state, refresh, account, accountBusy } = useClarify();
  // The computer list reloads on focus and after a save; dictation does not change it.
  const computerMode = account?.mode === 'computer';
  const { computer, entries, setEntries, loaded, loading, problem, reload } = useLibraryList(readDictionary, focused,
    [computerMode ? 0 : state.libraryRevision, account?.signedIn, account?.syncEnabled]);
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<Editing | null>(null);
  const [editorProblem, setEditorProblem] = useState<LibraryProblem | null>(null);
  const [aliases, setAliases] = useState('');
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const busy = isBusy(state) || saving || accountBusy || !!account?.busy;
  const unavailable = computer && (problem?.kind === 'offline' || problem?.kind === 'unsupported');
  const edit = (index = -1) => {
    const value = index < 0 ? empty() : { ...entries[index] };
    setAliases(value.aliases.join(', ')); setEditorProblem(null);
    setEditing({ original: index < 0 ? null : key(entries[index]), value, base: entries });
  };
  const close = () => { setEditing(null); setEditorProblem(null); };
  async function save(values: VocabularyEntry[], base: VocabularyEntry[], remove = false) {
    setSaving(true);
    setDeleting(remove);
    try { await Core.saveDictionary(values, base); setEntries(await Core.getDictionary()); close(); await refresh(); }
    catch (error) {
      if (!computer) { report(error); return; }
      const failure = libraryProblem(error);
      setEditorProblem(failure);
      if (failure.kind !== 'conflict') return;
      // Show the computer's rows and keep the user's edit open on top of them.
      const fresh = await reload();
      if (fresh) setEditing(current => current && { ...current, base: fresh });
    }
    finally { setSaving(false); setDeleting(false); }
  }
  function commit() {
    if (!editing) return;
    const value = { ...editing.value, aliases: aliases.split(',').map((s) => s.trim()).filter(Boolean) };
    const values = [...editing.base];
    const index = editing.original === null ? -1 : values.findIndex(entry => key(entry) === editing.original);
    if (index < 0) values.push(value); else values[index] = value;
    void save(values, editing.base);
  }
  function remove() {
    if (!editing) return;
    const values = editing.base.filter(entry => key(entry) !== editing.original);
    if (values.length === editing.base.length) { close(); return; }
    void save(values, editing.base, true);
  }
  const visibleEntries = entries.map((entry, index) => ({ entry, index })).filter(({ entry }) =>
    [entry.term, entry.pronunciation, ...entry.aliases].join(' ').toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const update = (change: Partial<VocabularyEntry>) => setEditing(current => current ? { ...current, value: { ...current.value, ...change } } : null);
  const existing = editing?.original != null && editing.base.some(entry => key(entry) === editing.original);
  return <>
    <FlatList style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={[ui.content, { gap: 0 }]} contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      data={visibleEntries}
      keyExtractor={({ index }) => String(index)}
      ListHeaderComponent={<View style={{ gap: space.md, marginBottom: space.md }}>
        {/* One guiding sentence and the primary action, as on every library page. */}
        <View style={{ paddingHorizontal: space.xxs }}><Text style={[ui.body, { color: c.muted }]}>{t('Adicione nomes e termos que o Clarify deve reconhecer.')}</Text></View>
        <Button primary testID="dictionary.add" disabled={busy || !loaded || unavailable || entries.length >= 512} onPress={() => edit()}>{t("Adicionar palavra")}</Button>
        {computer && <ComputerLibraryLocation />}
        {computer && problem && <ComputerLibraryProblem problem={problem} disabled={loading || busy} onRetry={() => void reload(problem.kind === 'offline')} />}
        {!computer && account?.error && <Notice tone="danger">{t(account.error)}</Notice>}
        {entries.length > 0 && <SearchField label={t("Buscar no dicionário")} initialValue={search} onChangeText={setSearch} />}
      </View>}
      renderItem={({ item: { entry, index }, index: rowIndex }) => <TableRow first={rowIndex === 0} last={rowIndex === visibleEntries.length - 1} disabled={busy || unavailable} onPress={() => edit(index)}>
        <View style={[ui.row, { alignItems: 'flex-start' }]}>
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Text style={[type.headline, { color: entry.enabled ? c.text : c.muted }]}>{entry.term}</Text>
            {(entry.pronunciation || entry.aliases.length > 0) && <Text numberOfLines={2} style={[ui.small, { color: c.muted }]}>{[entry.pronunciation, entry.aliases.join(', ')].filter(Boolean).join(' · ')}</Text>}
          </View>
          <Text style={[ui.small, { color: c.muted, paddingTop: 2 }]}>{entry.enabled ? t("Ativa") : t("Desativada")}</Text>
          <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} style={{ marginTop: 4 }} />
        </View>
      </TableRow>}
      ListEmptyComponent={loading ? <ActivityIndicator /> : loaded ? search ? <EmptyState icon="magnifyingglass" title={t("Nenhuma palavra encontrada.")} detail={search} /> : <EmptyState icon="book" title={t('Seu dicionário está vazio')} detail={t('Adicione nomes e termos que o Clarify deve reconhecer.')} /> : computer ? null : <Button onPress={() => void reload()}>{t("Carregar dicionário")}</Button>}
    />
    <EditorSheet visible={editing !== null} onRequestClose={() => { if (!saving) close(); }} header={<ModalHeader title={editing?.original === null ? t("Adicionar palavra") : t("Editar palavra")} cancelLabel={t("Cancelar")} saveLabel={t("Salvar")}
        onCancel={close} onSave={commit} busy={saving} loading={saving && !deleting} disabled={busy || !editing?.value.term.trim()} />}>
      {editing && <>
        {editorProblem && <ComputerLibraryProblem problem={editorProblem} />}
        <Card style={{ gap: space.md }}>
          <Field label={t("Palavra")} initialValue={editing.value.term} onChangeText={term => update({ term })} editable={!busy} autoCorrect={false} placeholder={t("Nome ou termo")} maxLength={256} />
          <Field label={t("Pronúncia")} initialValue={editing.value.pronunciation} onChangeText={pronunciation => update({ pronunciation })} editable={!busy} autoCorrect={false} placeholder={t("Opcional")} maxLength={256} />
          <Field label={t("Variações")} initialValue={aliases} onChangeText={setAliases} editable={!busy} autoCorrect={false} placeholder={t("Separe por vírgulas (opcional)")} maxLength={8192} />
        </Card>
        <Group><ToggleRow title={t("Usar esta palavra")} value={editing.value.enabled} disabled={busy} onValueChange={enabled => update({ enabled })} /></Group>
        {existing && <Group><ActionRow testID="dictionary.delete" title={t("Excluir palavra")} destructive loading={deleting} disabled={busy} onPress={() => Alert.alert(t("Excluir palavra?"), editing.value.term, [{ text: t("Cancelar"), style: 'cancel' }, { text: t("Excluir"), style: 'destructive', onPress: remove }])} /></Group>}
      </>}
    </EditorSheet>
  </>;
}
