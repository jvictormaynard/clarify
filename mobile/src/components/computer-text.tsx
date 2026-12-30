import { useCallback, useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react';
import { ActivityIndicator, AppState, Text, View } from 'react-native';
import { DraftTextInput } from './draft-text-input';
import { router, useFocusEffect } from 'expo-router';
import Core from '../../modules/clarify-core';
import { t } from '../i18n';
import { isBusy, report, useClarify } from '../state/clarify';
import { actionChoices, composerResult, ownsTextOperation, targetLanguages, TextComposerSession } from '../text-actions';
import { errorMessage } from '../errors';
import { destinationLabel } from '../processing';
import { Button, Card, ChoiceRow, Group, NativeSheet, NavigationRow, Notice, TextButton, radius, space, type, ui, usePalette } from './ui';

export function ComputerText() {
  const c = usePalette();
  const { state, account, accountBusy, accountCommand, computerCommand, refresh } = useClarify();
  const [session] = useState(() => new TextComposerSession(Core, 'auto'));
  const model = useSyncExternalStore(session.subscribe, session.getState);
  const context = account?.historyContext ?? '';
  useLayoutEffect(() => { session.setContext(context); }, [context, session]);
  useEffect(() => () => { void session.cancel(); }, [session]);
  const [sheet, setSheet] = useState<'actions' | 'language' | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState('');
  const [runningTitle, setRunningTitle] = useState('');
  const [outputReady, setOutputReady] = useState(false);
  useFocusEffect(useCallback(() => {
    let active = true;
    const load = () => {
      setOutputReady(false);
      void Core.getOutputPreferences().then(preferences => {
        if (active) { session.setLanguage(preferences.language); setOutputReady(true); }
      }).catch(error => { if (active) setNotice(errorMessage(error)); });
    };
    load();
    const subscription = AppState.addEventListener('change', next => { if (next === 'active') load(); });
    return () => { active = false; subscription.remove(); };
  }, [session]));


  const choices = actionChoices(account);
  const choice = choices.find(item => item.key === model.selected);
  const choiceTitle = choice ? choice.saved ? choice.name : t(choice.name) : t('Escolher ação');
  const own = ownsTextOperation(model.operation, state, context);
  const result = composerResult(model, state, context);
  const running = model.starting || (own && isBusy(state));
  const busy = model.starting || model.cancelling || model.languagePending || !outputReady || isBusy(state);
  const catalog = account?.mode === 'computer' ? account.computer : account;
  const catalogMessage = catalog?.textActionsStatus === 'loading' ? 'Carregando ações…'
    : catalog?.textActionsStatus === 'ready' && !choices.length ? 'Nenhuma ação salva neste destino.'
    : !['ready', 'unsupported'].includes(catalog?.textActionsStatus ?? '') ? 'Não foi possível carregar as ações. Atualize para tentar novamente.'
    : !choice && model.selected ? 'A ação mudou. Escolha uma ação da lista atual.' : '';
  async function reload() {
    setRefreshing(true); setNotice('');
    try { if (account?.mode === 'computer') await computerCommand('refresh'); else await accountCommand('refresh'); }
    catch (error) { setNotice(errorMessage(error)); }
    finally { setRefreshing(false); }
  }
  async function copy() {
    const current = session.getState();
    if (!model.operation || current.operation !== model.operation || composerResult(current, state, context) === null) return;
    try {
      const copied = await Core.copyTextOperationResult(model.operation.id, model.operation.context);
      if (copied) setNotice(t('Texto copiado.'));
      else await refresh();
    } catch (error) { setNotice(errorMessage(error)); }
  }
  return <View style={{ gap: space.lg }}>
    <View style={{ gap: space.xs }}>
      <View style={{ paddingHorizontal: space.xxs }}><Text accessibilityRole="header" style={[type.label, { color: c.muted }]}>{t('Texto para processar')}</Text></View>
      <DraftTextInput testID="actions.text" accessibilityLabel={t('Texto para processar')} multiline initialValue={model.draft}
        onChangeText={value => session.setDraft(value)} maxLength={8000} selectionColor={c.text}
        placeholder={t('Cole ou escreva o texto')} placeholderTextColor={c.muted}
        style={[ui.input, { color: c.text, borderColor: c.line, backgroundColor: c.card, borderRadius: radius.card, minHeight: 168, paddingTop: 14, textAlignVertical: 'top' }]} />
    </View>
    <Group>
      <NavigationRow testID="actions.choose" title={running ? runningTitle : choiceTitle} icon="wand.and.stars" onPress={() => setSheet('actions')} />
      <NavigationRow testID="actions.language" title={t('Idioma de saída')}
        detail={model.language === 'auto' ? t('Idioma original') : targetLanguages.find(item => item.value === model.language)?.label} icon="globe" onPress={() => setSheet('language')} />
      {!running && choice && (!choice.enabled || !choice.ready) && <Text style={[ui.small, { color: c.muted }]}>{t(!choice.enabled ? 'Esta ação está desativada.' : 'Esta ação não está pronta neste destino.')}</Text>}
      {!running && !!catalogMessage && <Text testID="actions.catalog-status" accessibilityLiveRegion="polite" style={[ui.small, { color: c.muted }]}>{t(catalogMessage)}</Text>}
    </Group>
    {/* A late tap on Cancel must not start a retry when the connection fails. */}
    {!!(model.error || (own && state.phase === 'error' && state.message)) && <Notice testID="actions.error" tone="danger"
      action={own && state.phase === 'error' && state.errorRecovery === 'refresh_actions'
        ? { testID: 'actions.recover-refresh', label: t('Atualizar ações'), disabled: refreshing || accountBusy || busy, onPress: () => void reload() } : undefined}>
      {t(model.error || state.message!)}</Notice>}
    {running
      ? <Button key="cancel" testID="actions.cancel" loading={model.cancelling} onPress={() => void session.cancel().then(refresh).catch(report)}>{t('Cancelar')}</Button>
      : <Button key="run" testID="actions.run" primary disabled={busy || refreshing || accountBusy || !choice?.enabled || !choice?.ready || !model.draft.trim() || !context}
          onPress={() => {
            if (!choice) return;
            setNotice(''); setRunningTitle(choiceTitle);
            void session.start(choice).then(refresh).catch(report);
          }}>{t('Executar ação')}</Button>}
    {running && <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: space.xs }}>
      <ActivityIndicator accessibilityLabel={t('Processando texto…')} color={c.muted} />
      <Text testID={`actions.operation.${model.operation?.id ?? 'starting'}`} accessibilityLiveRegion="polite" style={[ui.body, { color: c.muted }]}>{t('Processando texto…')}</Text>
    </View>}
    {result !== null && <Card style={{ gap: space.md }}>
      <Text accessibilityRole="header" style={[type.label, { color: c.muted }]}>{t('Resultado')}</Text>
      <Text testID="actions.result" selectable style={[ui.body, { color: c.text, lineHeight: 24 }]}>{result}</Text>
      <Button testID="actions.copy" onPress={() => void copy()}>{t('Copiar texto')}</Button>
    </Card>}
    {!!notice && <Notice icon={notice === t('Texto copiado.') ? 'checkmark.circle' : undefined}>{t(notice)}</Notice>}
    {/* The task comes first. Where it runs and action management follow it. */}
    <Group>
      <NavigationRow testID="actions.destination" title={t(destinationLabel(account))} icon={account?.mode === 'computer' ? 'desktopcomputer' : 'cloud'} onPress={() => router.push('/processing')} />
      <NavigationRow testID="actions.manage" title={t('Gerenciar ações')} icon="wand.and.stars" onPress={() => router.push('/text-actions')} />
    </Group>
    <NativeSheet visible={sheet !== null} title={t(sheet === 'language' ? 'Idioma de saída' : 'Escolher ação')} onClose={() => setSheet(null)}>
      {sheet === 'language' ? <Group>{[{ value: 'auto' as const, label: t('Idioma original') }, ...targetLanguages].map(item => <ChoiceRow key={item.value} testID={`actions.target.${item.value}`} title={item.label} selected={model.language === item.value}
        disabled={busy} onPress={() => { void session.saveLanguage(item.value).then(saved => { if (saved) setSheet(null); }); }} />)}</Group>
        : <>
          {!!catalogMessage && <Notice action={!choices.length && catalog?.textActionsStatus === 'ready' && account?.mode !== 'computer'
            ? { testID: 'actions.empty-manage', label: t('Gerenciar ações'), onPress: () => { setSheet(null); router.push('/text-actions'); } } : undefined}>
            {t(catalogMessage)}</Notice>}
          {choices.length > 0 && <Group>{choices.map(item => <ChoiceRow key={item.key} testID={`actions.option.${item.key}`} title={item.saved ? item.name : t(item.name)} selected={model.selected === item.key}
            detail={!item.enabled ? t('Esta ação está desativada.') : !item.ready ? t('Esta ação não está pronta neste destino.') : undefined}
            disabled={!item.enabled || !item.ready} onPress={() => { session.select(item.key); setSheet(null); }} />)}</Group>}
          <TextButton testID="actions.refresh" disabled={refreshing || accountBusy || model.starting || isBusy(state)} onPress={() => void reload()}>{t('Atualizar ações')}</TextButton>
        </>}
    </NativeSheet>
  </View>;
}
