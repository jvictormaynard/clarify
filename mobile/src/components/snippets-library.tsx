import { ComputerLibraryNotice } from './computer-connection';
import { t } from '../i18n';
import { useEffect, useState } from 'react';
import { useIsFocused } from 'expo-router';
import { ActivityIndicator, Alert, FlatList, Text, View } from 'react-native';
import { SymbolView } from 'expo-symbols';
import Core, { type Snippet } from '../../modules/clarify-core';
import { ActionRow, Button, Card, EditorSheet, EmptyState, Field, Group, ModalHeader, Notice, SearchField, TableRow, ToggleRow, radius, space, type, ui, usePalette } from './ui';
import { isBusy, report, useClarify } from '../state/clarify';

import { NatureCard } from './nature-card';

const empty = (): Snippet => ({ trigger: '', replacement: '', enabled: true, case_sensitive: false });
export function SnippetsLibrary() {
  const c = usePalette();
  const focused = useIsFocused();
  const { state, account, refresh, accountBusy } = useClarify();
  const scope = account?.historyContext ?? 'guest';
  const [entries, setEntries] = useState<Snippet[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [search, setSearch] = useState('');
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<{ index: number; value: Snippet; base: Snippet[]; scope: string } | null>(null);
  const busy = isBusy(state) || accountBusy || !!account?.busy || saving || !!(account?.managed && !account.signedIn);
  useEffect(() => {
    if (!focused || account?.mode === 'computer') return;
    let active = true;
    void Core.getSnippets().then(values => { if (active) { setEntries(values); setLoaded(true); } }).catch(report).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [focused, scope, state.libraryRevision, account?.mode]);
  const edit = (index = -1) => setEditing({ index, value: index < 0 ? empty() : { ...entries[index] }, base: entries, scope });
  async function save(values: Snippet[]) {
    if (!editing || editing.scope !== scope) return;
    setSaving(true);
    try { await Core.saveSnippets(values, editing.base, account?.historyContext ?? ""); setEntries(await Core.getSnippets()); setEditing(null); await refresh(); }
    catch (error) { report(error); }
    finally { setSaving(false); }
  }
  function commit() {
    if (!editing) return;
    const value = { ...editing.value, trigger: editing.value.trigger.trim() };
    const values = [...editing.base];
    if (editing.index < 0) values.push(value); else values[editing.index] = value;
    void save(values);
  }
  const visible = entries.map((entry, index) => ({ entry, index })).filter(({ entry }) =>
    `${entry.trigger} ${entry.replacement}`.toLocaleLowerCase().includes(search.toLocaleLowerCase()));
  const update = (change: Partial<Snippet>) => setEditing(current => current ? { ...current, value: { ...current.value, ...change } } : null);
  if (account?.mode === 'computer') return <View style={[ui.content, { flex: 1, backgroundColor: c.background }]}><ComputerLibraryNotice /></View>;
  return <>
    <FlatList style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={[ui.content, { gap: 0 }]} contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      data={visible} keyExtractor={({ index }) => String(index)}
      ListHeaderComponent={<View style={{ gap: space.md, marginBottom: space.md }}>
        <NatureCard kind="snippets" title={t('Salve uma frase')} detail={t('Diga uma frase para inserir um texto salvo. Use para assinaturas, endereços e respostas frequentes.')}><Button primary disabled={busy || !loaded || entries.length >= 512} onPress={() => edit()}>{t('Adicionar snippet')}</Button></NatureCard>
        {account?.error && <Notice tone="danger">{t(account.error)}</Notice>}
        {entries.length > 0 && <SearchField label={t('Buscar snippets')} initialValue={search} onChangeText={setSearch} />}
      </View>}
      renderItem={({ item: { entry, index }, index: row }) => <TableRow first={row === 0} last={row === visible.length - 1} disabled={busy} onPress={() => edit(index)}>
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
        : <Button onPress={() => { setLoading(true); void Core.getSnippets().then(values => { setEntries(values); setLoaded(true); }).catch(report).finally(() => setLoading(false)); }}>{t('Carregar snippets')}</Button>}
    />
    <EditorSheet visible={editing !== null} onRequestClose={() => { if (!saving) setEditing(null); }} header={<ModalHeader title={editing?.index === -1 ? t('Adicionar snippet') : t('Editar snippet')} cancelLabel={t('Cancelar')} saveLabel={t('Salvar')}
        onCancel={() => setEditing(null)} onSave={commit} busy={saving} loading={saving} disabled={busy || !editing?.value.trigger.trim() || !editing?.value.replacement.trim()} />}>
      {editing && <>
        <Card style={{ gap: space.md }}>
          <Field label={t('Frase de ativação')} initialValue={editing.value.trigger} onChangeText={trigger => update({ trigger })} editable={!busy} autoCorrect={false} maxLength={256} />
          <Field label={t('Texto a inserir')} initialValue={editing.value.replacement} onChangeText={replacement => update({ replacement })} editable={!busy} multiline maxLength={4096} textAlignVertical="top" style={{ minHeight: 160 }} />
        </Card>
        <Group>
          <ToggleRow title={t('Usar snippet')} value={editing.value.enabled} disabled={busy} onValueChange={enabled => update({ enabled })} />
          <ToggleRow title={t('Diferenciar maiúsculas e minúsculas')} value={editing.value.case_sensitive} disabled={busy} onValueChange={case_sensitive => update({ case_sensitive })} />
        </Group>
        {editing.index >= 0 && <Group><ActionRow title={t('Excluir snippet')} destructive disabled={busy} onPress={() => Alert.alert(t('Excluir snippet?'), editing.value.trigger,
          [{ text: t('Cancelar'), style: 'cancel' }, { text: t('Excluir'), style: 'destructive', onPress: () => void save(editing.base.filter((_, index) => index !== editing.index)) }])} /></Group>}
      </>}
    </EditorSheet>
  </>;
}
