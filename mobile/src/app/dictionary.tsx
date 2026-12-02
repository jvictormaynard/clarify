import { ComputerLibraryNotice } from '../components/computer-connection';
import { t } from "../i18n";
import { useEffect, useState } from 'react';
import { useIsFocused } from 'expo-router';
import { ActivityIndicator, Alert, FlatList, Text, View } from 'react-native';
import { SymbolView } from 'expo-symbols';
import { SafeAreaView } from 'react-native-safe-area-context';
import Core, { type VocabularyEntry } from '../../modules/clarify-core';
import { ActionRow, Button, Card, EditorSheet, EmptyState, Field, Group, ModalHeader, Notice, SearchField, TableRow, ToggleRow, space, type, ui, usePalette } from '../components/ui';
import { isBusy, report, useClarify } from '../state/clarify';

import { NatureCard } from '../components/nature-card';

const empty = (): VocabularyEntry => ({ term: '', pronunciation: '', aliases: [], enabled: true });
export default function Dictionary() {
  const c = usePalette();
  const { account } = useClarify();
  const scope = account?.historyContext ?? 'guest';
  return <SafeAreaView edges={[]} style={{ flex: 1, backgroundColor: c.background }}>
    <Words key={scope} />
  </SafeAreaView>;
}

function Words() {
  const c = usePalette();
  const focused = useIsFocused();
  const { state, refresh, account, accountBusy } = useClarify();
  const [entries, setEntries] = useState<VocabularyEntry[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<{ index: number; value: VocabularyEntry; base: VocabularyEntry[] } | null>(null);
  const [aliases, setAliases] = useState('');
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [loading, setLoading] = useState(true);
  const busy = isBusy(state) || saving || accountBusy || !!account?.busy;
  useEffect(() => {
    if (!focused || account?.mode === 'computer') return;
    let active = true;
    void Core.getDictionary().then((values) => { if (active) { setEntries(values); setLoaded(true); } }).catch(report).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [focused, state.libraryRevision, account?.signedIn, account?.syncEnabled, account?.mode]);
  const edit = (index = -1) => { const value = index < 0 ? empty() : { ...entries[index] }; setAliases(value.aliases.join(', ')); setEditing({ index, value, base: entries }); };
  async function save(values: VocabularyEntry[], remove = false) {
    setSaving(true);
    setDeleting(remove);
    try { await Core.saveDictionary(values, editing?.base ?? entries); setEntries(await Core.getDictionary()); setEditing(null); await refresh(); }
    catch (error) { report(error); }
    finally { setSaving(false); setDeleting(false); }
  }
  function commit() {
    if (!editing) return;
    const value = { ...editing.value, aliases: aliases.split(',').map((s) => s.trim()).filter(Boolean) };
    const values = [...editing.base];
    if (editing.index < 0) values.push(value); else values[editing.index] = value;
    void save(values);
  }
  const visibleEntries = entries.map((entry, index) => ({ entry, index })).filter(({ entry }) =>
    [entry.term, entry.pronunciation, ...entry.aliases].join(' ').toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const update = (change: Partial<VocabularyEntry>) => setEditing(current => current ? { ...current, value: { ...current.value, ...change } } : null);
  if (account?.mode === 'computer') return <View style={[ui.content, { flex: 1, backgroundColor: c.background }]}><ComputerLibraryNotice /></View>;
  return <>
    <FlatList style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={[ui.content, { gap: 0 }]} contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      data={visibleEntries}
      keyExtractor={({ index }) => String(index)}
      ListHeaderComponent={<View style={{ gap: space.md, marginBottom: space.md }}>
        <NatureCard kind="dictionary" title={t('Nomes e palavras que você usa.')} detail={t('Adicione nomes e termos que o Clarify deve reconhecer.')}>
          <Button primary disabled={busy || !loaded || entries.length >= 512} onPress={() => edit()}>{t("Adicionar palavra")}</Button>
        </NatureCard>
        {account?.error && <Notice tone="danger">{t(account.error)}</Notice>}
        {entries.length > 0 && <SearchField label={t("Buscar no dicionário")} initialValue={search} onChangeText={setSearch} />}
      </View>}
      renderItem={({ item: { entry, index }, index: rowIndex }) => <TableRow first={rowIndex === 0} last={rowIndex === visibleEntries.length - 1} disabled={busy} onPress={() => edit(index)}>
        <View style={[ui.row, { alignItems: 'flex-start' }]}>
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Text style={[type.headline, { color: entry.enabled ? c.text : c.muted }]}>{entry.term}</Text>
            {(entry.pronunciation || entry.aliases.length > 0) && <Text numberOfLines={2} style={[ui.small, { color: c.muted }]}>{[entry.pronunciation, entry.aliases.join(', ')].filter(Boolean).join(' · ')}</Text>}
          </View>
          <Text style={[ui.small, { color: c.muted, paddingTop: 2 }]}>{entry.enabled ? t("Ativa") : t("Desativada")}</Text>
          <SymbolView name="chevron.right" size={13} weight="semibold" tintColor={c.muted} accessible={false} style={{ marginTop: 4 }} />
        </View>
      </TableRow>}
      ListEmptyComponent={loading ? <ActivityIndicator /> : loaded ? search ? <EmptyState icon="magnifyingglass" title={t("Nenhuma palavra encontrada.")} detail={search} /> : <EmptyState icon="book" title={t('Seu dicionário está vazio')} detail={t('Adicione nomes e termos que o Clarify deve reconhecer.')} /> : <Button onPress={() => { setLoading(true); void Core.getDictionary().then((values) => { setEntries(values); setLoaded(true); }).catch(report).finally(() => setLoading(false)); }}>{t("Carregar dicionário")}</Button>}
    />
    <EditorSheet visible={editing !== null} onRequestClose={() => { if (!saving) setEditing(null); }} header={<ModalHeader title={editing?.index === -1 ? t("Adicionar palavra") : t("Editar palavra")} cancelLabel={t("Cancelar")} saveLabel={t("Salvar")}
        onCancel={() => setEditing(null)} onSave={commit} busy={saving} loading={saving && !deleting} disabled={busy || !editing?.value.term.trim()} />}>
      {editing && <>
        <Card style={{ gap: space.md }}>
          <Field label={t("Palavra")} initialValue={editing.value.term} onChangeText={term => update({ term })} editable={!busy} autoCorrect={false} placeholder={t("Nome ou termo")} maxLength={256} />
          <Field label={t("Pronúncia")} initialValue={editing.value.pronunciation} onChangeText={pronunciation => update({ pronunciation })} editable={!busy} autoCorrect={false} placeholder={t("Opcional")} maxLength={256} />
          <Field label={t("Variações")} initialValue={aliases} onChangeText={setAliases} editable={!busy} autoCorrect={false} placeholder={t("Separe por vírgulas (opcional)")} maxLength={8192} />
        </Card>
        <Group><ToggleRow title={t("Usar esta palavra")} value={editing.value.enabled} disabled={busy} onValueChange={enabled => update({ enabled })} /></Group>
        {editing.index >= 0 && <Group><ActionRow title={t("Excluir palavra")} destructive loading={deleting} disabled={busy} onPress={() => Alert.alert(t("Excluir palavra?"), editing.value.term, [{ text: t("Cancelar"), style: 'cancel' }, { text: t("Excluir"), style: 'destructive', onPress: () => void save(editing.base.filter((_, index) => index !== editing.index), true) }])} /></Group>}
      </>}
    </EditorSheet>
  </>;
}
