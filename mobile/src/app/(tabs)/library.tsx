import { router } from 'expo-router';
import { ScrollView, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Card, IconTile, NavigationRow, Section, space, type, ui, usePalette } from '../../components/ui';
import { WorkspaceHeader } from '../../components/workspace-header';
import { useClarify } from '../../state/clarify';
import { t } from '../../i18n';

// Dictionary and snippets in one place. In computer mode the computer owns them, so the page
// says so once instead of repeating the same notice on two tabs.
export default function Library() {
  const c = usePalette();
  const { account } = useClarify();
  const computer = account?.mode === 'computer';
  return <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.background }}>
    <ScrollView testID="app.library" style={{ flex: 1 }} contentContainerStyle={[ui.content, { paddingTop: 0 }]} contentInsetAdjustmentBehavior="automatic">
      <View style={{ marginHorizontal: -space.lg }}><WorkspaceHeader title={t('Biblioteca')} subtitle={t('Suas palavras, textos e ações.')} /></View>
      {computer ? <Card style={{ alignItems: 'center', gap: space.sm, paddingVertical: space.xl, paddingHorizontal: space.lg }}>
        <View style={{ flexDirection: 'row', gap: space.xs, marginBottom: space.xs }}>
          <IconTile icon="book" size={52} tint={c.text} />
          <IconTile icon="text.quote" size={52} tint={c.text} />
        </View>
        <Text accessibilityRole="header" style={[type.title, { color: c.text, textAlign: 'center' }]}>{t('Sua biblioteca fica no computador.')}</Text>
        <Text style={[ui.body, { color: c.muted, textAlign: 'center' }]}>{t('Use o dicionário e os snippets configurados no computador.')}</Text>
        <Text style={[ui.small, { color: c.muted, textAlign: 'center' }]}>{t('Esta conexão não envia o dicionário, os snippets ou o histórico do iPhone para uma conta Clarify.')}</Text>
      </Card> : <Section title={t('Personalizar o Clarify')}>
        <NavigationRow testID="library.dictionary" title={t('Dicionário')} detail={t('Nomes e palavras que você usa.')} icon="book" onPress={() => router.push('/dictionary')} />
        <NavigationRow testID="library.snippets" title={t('Snippets')} detail={t('Insira textos salvos com uma frase.')} icon="text.quote" onPress={() => router.push('/snippets')} />
      </Section>}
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
