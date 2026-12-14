import { useCallback, useRef, useState } from 'react';
import { router, useFocusEffect } from 'expo-router';
import { ActivityIndicator, Text, View } from 'react-native';
import Core, { type DictationPolicy, type OutputLanguage } from '../../modules/clarify-core';
import { Button, ChoiceRow, EmptyState, Group, NativeSheet, Notice, Section, TextButton, space, ui, usePalette } from './ui';
import { useClarify } from '../state/clarify';
import { errorMessage } from '../errors';
import { t } from '../i18n';
import { targetLanguages } from '../text-actions';
import { dictationPolicyOptions } from '../dictation-policy';

// The action mode needs an action. Its row opens a picker sheet, and a choice in the sheet
// saves at once. Closing the sheet without a choice keeps the saved policy.
export function DictationPolicyControls({ outputLanguage, tone, more }: { outputLanguage?: OutputLanguage; tone?: React.ReactNode; more?: React.ReactNode }) {
  const c = usePalette();
  const { account, accountCommand, computerCommand } = useClarify();
  const context = account?.historyContext ?? '';
  const computer = account?.mode === 'computer';
  const catalog = computer ? account.computer : account;
  const [policy, setPolicy] = useState<DictationPolicy>();
  const [picking, setPicking] = useState(false);
  const [choice, setChoice] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const saving = useRef(false);
  const generation = useRef(0);
  useFocusEffect(useCallback(() => {
    if (!context) return;
    const request = ++generation.current;
    setPolicy(undefined); setPicking(false); setError('');
    void Core.getDictationPolicy().then(value => { if (request === generation.current) setPolicy(value); })
      .catch(error => { if (request === generation.current) setError(errorMessage(error)); });
    return () => { ++generation.current; };
  }, [context]));
  async function save(mode: DictationPolicy['mode'], actionID = '', revision = '', language: DictationPolicy['language'] = 'auto') {
    if (saving.current || !context) return;
    saving.current = true; setPending(true); setError('');
    const request = generation.current;
    try {
      const value = await Core.setDictationPolicy(mode, actionID, revision, language, context);
      if (request === generation.current) { setPolicy(value); setPicking(false); }
    } catch (error) { if (request === generation.current) setError(errorMessage(error)); }
    finally { saving.current = false; setPending(false); setChoice(''); }
  }
  async function reload() {
    if (refreshing) return;
    setRefreshing(true); setError('');
    try { if (computer) await computerCommand('refresh'); else await accountCommand('refresh'); }
    catch (error) { setError(errorMessage(error)); }
    finally { setRefreshing(false); }
  }
  const options = dictationPolicyOptions(policy, catalog, computer, outputLanguage);
  const action = policy?.mode === 'action';
  const stale = action && !options.selected;
  const retired = action && options.selected?.kind === 'translation' ? options.selected : undefined;
  const choose = (id: string, revision: string) => {
    if (action && options.selected?.id === id && options.selected.revision === revision) { setPicking(false); return; }
    if (saving.current) return;
    setChoice(id);
    void save('action', id, revision, outputLanguage ?? 'auto');
  };
  // A paired computer owns its actions, so the sheet can only reload them there.
  const footer = computer
    ? { testID: 'output.policy.action.refresh', label: t('Atualizar ações'), onPress: () => void reload() }
    : { testID: 'output.policy.action.manage', label: t('Gerenciar ações'), onPress: () => { setPicking(false); router.push('/text-actions'); } };
  const language = targetLanguages.find(item => item.value === outputLanguage)?.label ?? t('Idioma original');
  const listed = options.actions.length > 0 || !!retired;
  return <>
    <Section title={t('Edição do texto')}>
      {options.modes.map(mode => <ChoiceRow key={mode.value} testID={`output.policy.${mode.value}`} title={t(mode.label)}
        selected={policy?.mode === mode.value} disabled={!policy || pending || !mode.supported}
        onPress={() => void save(mode.value)} />)}
      <ChoiceRow testID="output.policy.action" title={t('Aplicar ação de texto')} detail={action ? options.selected?.name : undefined}
        selected={action} disabled={!policy || pending || !options.actionsSupported} opens hint={t('Abre a lista de ações.')}
        onPress={() => { setError(''); setPicking(true); }} />
      {options.compatibilityLabel && <ChoiceRow testID="output.policy.compatibility" title={t(options.compatibilityLabel)} selected disabled onPress={() => {}} />}
    </Section>
    {stale && <Notice testID="output.policy.action.stale" tone="danger"
      action={{ label: t('Escolher ação'), disabled: pending || !options.actionsSupported, onPress: () => { setError(''); setPicking(true); } }}>
      {t('A ação mudou. Escolha uma ação da lista atual.')}</Notice>}
    {options.toneAllowed && tone}
    <TextButton testID="output.more" expanded={expanded} onPress={() => setExpanded(!expanded)}>{`${t('Idioma de saída')} · ${language}`}</TextButton>
    {expanded && <>
      <View style={{ paddingHorizontal: space.xxs }}><Text style={[ui.small, { color: c.muted }]}>{t('Idioma e tom se aplicam à revisão e às ações de texto.')}</Text></View>
      {more}
      <View style={{ paddingHorizontal: space.xxs }}><Text style={[ui.small, { color: c.muted }]}>{t('Snippets isolados inserem o texto salvo exatamente. Outros snippets são expandidos uma vez antes da revisão.')}</Text></View>
    </>}
    {pending && !picking && <ActivityIndicator />}
    {!!error && <Text accessibilityRole="alert" style={[ui.small, { color: c.danger }]}>{t(error)}</Text>}
    <NativeSheet visible={picking} title={t('Aplicar ação de texto')} onClose={() => setPicking(false)}>
      <Text style={[ui.body, { color: c.muted }]}>{t('Escolha a ação que o Clarify aplica depois de cada ditado.')}</Text>
      {stale && <Notice tone="danger">{t('A ação mudou. Escolha uma ação da lista atual.')}</Notice>}
      {listed ? <Group>
        {retired && <ChoiceRow testID="output.policy.action.retired-translation" title={retired.name} selected disabled onPress={() => {}} />}
        {options.actions.map(item => <ChoiceRow key={item.id} testID={`output.policy.action.${item.id}`} title={item.name}
          detail={item.selectable ? undefined : t('Esta ação não está pronta neste destino.')}
          selected={choice ? choice === item.id : options.selected?.id === item.id}
          disabled={pending || !item.selectable} onPress={() => choose(item.id, item.revision)} />)}
      </Group> : catalog?.textActionsStatus === 'loading' ? <ActivityIndicator />
        : catalog?.textActionsStatus === 'ready' ? <EmptyState icon="wand.and.stars" title={t('Nenhuma ação salva neste destino.')}
          detail={t(computer ? 'Gerencie estas ações no computador pareado.' : 'Adicione uma ação para aplicar depois de cada ditado.')}>
          <View style={{ alignSelf: 'stretch', marginTop: space.xs }}>
            <Button testID={footer.testID} primary loading={refreshing} onPress={footer.onPress}>{footer.label}</Button>
          </View>
        </EmptyState>
        : <Notice testID="output.policy.action.unavailable" tone="warning"
          action={{ label: t('Atualizar ações'), disabled: refreshing, onPress: () => void reload() }}>
          {t('Não foi possível carregar as ações. Atualize para tentar novamente.')}</Notice>}
      {!!error && <Notice tone="danger">{t(error)}</Notice>}
      {listed && <TextButton testID={footer.testID} disabled={refreshing || pending} onPress={footer.onPress}>{footer.label}</TextButton>}
    </NativeSheet>
  </>;
}
