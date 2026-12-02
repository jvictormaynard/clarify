import { useEffect, useState } from 'react';
import { router, useIsFocused } from 'expo-router';
import { ScrollView, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import Core from '../../../modules/clarify-core';
import { NavigationRow, Section, space, ui, usePalette } from '../../components/ui';
import { WorkspaceHeader } from '../../components/workspace-header';
import { useComputerName } from '../../components/computer-library';
import { useClarify } from '../../state/clarify';
import { t } from '../../i18n';

const count = (value: number, one: string, many: string) => value === 1 ? t(one) : t(many, { count: value });

// Dictionary, snippets and saved actions in one place. In computer mode the rows
// open the computer's lists, so the computer stays the only copy.
export default function Library() {
  const c = usePalette();
  const focused = useIsFocused();
  const { account } = useClarify();
  const computer = account?.mode === 'computer';
  const computerName = useComputerName();
  const [counts, setCounts] = useState<{ dictionary: number; snippets: number } | null>(null);
  useEffect(() => {
    if (!focused || !computer) return;
    let active = true;
    // Counts are a hint. The lists show their own loading and offline states.
    void Core.getLibrarySummary().then(value => { if (active) setCounts(value); }).catch(() => { if (active) setCounts(null); });
    return () => { active = false; };
  }, [focused, computer, account?.computer?.status]);
  const detail = (value: number | undefined, one: string, many: string, fallback: string) =>
    !computer ? t(fallback) : value === undefined ? computerName : `${count(value, one, many)} · ${computerName}`;
  return <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.background }}>
    <ScrollView testID="app.library" style={{ flex: 1 }} contentContainerStyle={[ui.content, { paddingTop: 0 }]} contentInsetAdjustmentBehavior="automatic">
      <View style={{ marginHorizontal: -space.lg }}><WorkspaceHeader title={t('Biblioteca')} subtitle={t('Suas palavras, textos e ações.')} /></View>
      <Section title={t('Personalizar o Clarify')}
        detail={computer ? t('O dicionário e os snippets ficam em {computer}. As alterações feitas aqui valem para o ditado no iPhone e no computador.', { computer: computerName }) : undefined}>
        <NavigationRow testID="library.dictionary" title={t('Dicionário')} icon="book" onPress={() => router.push('/dictionary')}
          detail={detail(counts?.dictionary, '1 palavra', '{count} palavras', 'Nomes e palavras que você usa.')} />
        <NavigationRow testID="library.snippets" title={t('Snippets')} icon="text.quote" onPress={() => router.push('/snippets')}
          detail={detail(counts?.snippets, '1 snippet', '{count} snippets', 'Insira textos salvos com uma frase.')} />
      </Section>
      <Section title={t('Ações de texto')}>
        <NavigationRow testID="library.actions" title={t('Gerenciar ações')} detail={t(computer ? 'Gerencie estas ações no computador pareado.' : 'Crie e edite suas instruções de texto.')}
          icon="wand.and.stars" onPress={() => router.push('/text-actions')} />
      </Section>
      {computer && <Section title={t('Meu computador')}>
        <NavigationRow title={t('Gerenciar conexão')} icon="desktopcomputer" onPress={() => router.push('/processing')} />
      </Section>}
    </ScrollView>
  </SafeAreaView>;
}
