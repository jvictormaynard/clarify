import { t } from '../i18n';
import { useState } from 'react';
import { useIsFocused } from 'expo-router';
import { ActivityIndicator, Alert, FlatList, Text, View } from 'react-native';
import { SymbolView } from 'expo-symbols';
import Core, { type Snippet } from '../../modules/clarify-core';
import { ActionRow, Button, Card, EditorSheet, EmptyState, Field, Group, ModalHeader, Notice, SearchField, TableRow, ToggleRow, radius, space, type, ui, usePalette } from './ui';
import { ComputerLibraryLocation, ComputerLibraryProblem, libraryProblem, useLibraryList, type LibraryProblem } from './computer-library';
import { isBusy, report, useClarify } from '../state/clarify';


const empty = (): Snippet => ({ trigger: '', replacement: '', enabled: true, case_sensitive: false });
const key = (entry: Snippet) => entry.trigger.trim().toLocaleLowerCase();
const readSnippets = () => Core.getSnippets();
// `original` identifies the row being edited, so a reloaded list can keep the edit.
type Editing = { original: string | null; value: Snippet; base: Snippet[]; scope: string };

export function SnippetsLibrary() {
  const c = usePalette();
  const focused = useIsFocused();
  const { state, account, refresh, accountBusy } = useClarify();
  const scope = account?.historyContext ?? 'guest';
  // The computer list reloads on focus and after a save; dictation does not change it.
  const computerMode = account?.mode === 'computer';
  const { computer, entries, setEntries, loaded, loading, problem, reload } = useLibraryList(readSnippets, focused,
    [scope, computerMode ? 0 : state.libraryRevision]);
  const [search, setSearch] = useState('');
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [editorProblem, setEditorProblem] = useState<LibraryProblem | null>(null);
  const busy = isBusy(state) || accountBusy || !!account?.busy || saving || !!(account?.managed && !account.signedIn);
  const unavailable = computer && (problem?.kind === 'offline' || problem?.kind === 'unsupported');
  const edit = (index = -1) => {
    setEditorProblem(null);
    setEditing({ original: index < 0 ? null : key(entries[index]), value: index < 0 ? empty() : { ...entries[index] }, base: entries, scope });
  };
  const close = () => { setEditing(null); setEditorProblem(null); };
  async function save(values: Snippet[], remove = false) {
    if (!editing || editing.scope !== scope) return;
    setSaving(true);
    setDeleting(remove);
    try { await Core.saveSnippets(values, editing.base, account?.historyContext ?? ""); setEntries(await Core.getSnippets()); close(); await refresh(); }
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
    const value = { ...editing.value, trigger: editing.value.trigger.trim() };
    const values = [...editing.base];
    const index = editing.original === null ? -1 : values.findIndex(entry => key(entry) === editing.original);
    if (index < 0) values.push(value); else values[index] = value;
    void save(values);
  }
  function remove() {
    if (!editing) return;
    const values = editing.base.filter(entry => key(entry) !== editing.original);
    if (values.length === editing.base.length) { close(); return; }
    void save(values, true);
  }
  const visible = entries.map((entry, index) => ({ entry, index })).filter(({ entry }) =>
    `${entry.trigger} ${entry.replacement}`.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const update = (change: Partial<Snippet>) => setEditing(current => current ? { ...current, value: { ...current.value, ...change } } : null);
  const existing = editing?.original != null && editing.base.some(entry => key(entry) === editing.original);
  return <>
    <FlatList style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={[ui.content, { gap: 0 }]} contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      data={visible} keyExtractor={({ index }) => String(index)}
      ListHeaderComponent={<View style={{ gap: space.md, marginBottom: space.md }}>
        <View style={{ paddingHorizontal: space.xxs }}><Text style={[ui.body, { color: c.muted }]}>{t('Diga uma frase para inserir um texto salvo. Use para assinaturas, endereços e respostas frequentes.')}</Text></View>
        <Button primary testID="snippets.add" disabled={busy || !loaded || unavailable || entries.length >= 512} onPress={() => edit()}>{t('Adicionar snippet')}</Button>
        {computer && <ComputerLibraryLocation />}
        {computer && problem && <ComputerLibraryProblem problem={problem} disabled={loading || busy} onRetry={() => void reload(problem.kind === 'offline')} />}
        {!computer && account?.error && <Notice tone="danger">{t(account.error)}</Notice>}
        {entries.length > 0 && <SearchField label={t('Buscar snippets')} initialValue={search} onChangeText={setSearch} />}
      </View>}
      renderItem={({ item: { entry, index }, index: row }) => <TableRow first={row === 0} last={row === visible.length - 1} disabled={busy || unavailable} onPress={() => edit(index)}>
        <View style={[ui.row, { alignItems: 'flex-start' }]}>
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Text style={[type.headline, { color: entry.enabled ? c.text : c.muted }]}>{entry.trigger}</Text>
            <Text numberOfLines={3} style={[ui.small, { color: c.muted }]}>{entry.replacement}</Text>
          </View>
          <Text style={[ui.small, { color: c.muted, paddingTop: 2 }]}>{entry.enabled ? t('Ativa') : t('Desativada')}</Text>
          <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} style={{ marginTop: 4 }} />
        </View>
      </TableRow>}
      ListEmptyComponent={loading ? <ActivityIndicator /> : loaded ? search ? <EmptyState icon="magnifyingglass" title={t('Nenhum snippet encontrado.')} detail={search} /> : <EmptyState icon="text.quote" title={t('Adicione seu primeiro snippet.')} detail={t('Diga uma frase para inserir um texto salvo. Use para assinaturas, endereços e respostas frequentes.')}>
        <View style={{ gap: space.xxs, width: '100%', marginTop: space.xs, padding: 14, borderRadius: radius.control, backgroundColor: c.accentSoft }}>
          <Text style={[type.label, { color: c.muted }]}>{t('minha assinatura')} →</Text>
          <Text style={[ui.body, { color: c.text }]}>{t('Seu nome\nEquipe de suporte')}</Text>
        </View>
      </EmptyState>
        : computer ? null : <Button onPress={() => void reload()}>{t('Carregar snippets')}</Button>}
    />
    <EditorSheet visible={editing !== null} onRequestClose={() => { if (!saving) close(); }} header={<ModalHeader title={editing?.original === null ? t('Adicionar snippet') : t('Editar snippet')} cancelLabel={t('Cancelar')} saveLabel={t('Salvar')}
        onCancel={close} onSave={commit} busy={saving} loading={saving && !deleting} disabled={busy || !editing?.value.trigger.trim() || !editing?.value.replacement.trim()} />}>
      {editing && <>
        {editorProblem && <ComputerLibraryProblem problem={editorProblem} />}
        <Card style={{ gap: space.md }}>
          <Field label={t('Frase de ativação')} initialValue={editing.value.trigger} onChangeText={trigger => update({ trigger })} editable={!busy} autoCorrect={false} maxLength={256} />
          <Field label={t('Texto a inserir')} initialValue={editing.value.replacement} onChangeText={replacement => update({ replacement })} editable={!busy} multiline maxLength={4096} textAlignVertical="top" style={{ minHeight: 160 }} />
        </Card>
        <Group>
          <ToggleRow title={t('Usar snippet')} value={editing.value.enabled} disabled={busy} onValueChange={enabled => update({ enabled })} />
          <ToggleRow title={t('Diferenciar maiúsculas e minúsculas')} detail={t('A frase só funciona com as mesmas letras maiúsculas e minúsculas.')} value={editing.value.case_sensitive} disabled={busy} onValueChange={case_sensitive => update({ case_sensitive })} />
        </Group>
        {existing && <Group><ActionRow testID="snippets.delete" title={t('Excluir snippet')} destructive loading={deleting} disabled={busy} onPress={() => Alert.alert(t('Excluir snippet?'), editing.value.trigger,
          [{ text: t('Cancelar'), style: 'cancel' }, { text: t('Excluir'), style: 'destructive', onPress: remove }])} /></Group>}
      </>}
    </EditorSheet>
  </>;
}
