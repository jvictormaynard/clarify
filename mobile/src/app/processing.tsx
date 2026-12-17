import { useCallback } from 'react';
import { ScrollView } from 'react-native';
import { router, Stack, useFocusEffect } from 'expo-router';
import { ProcessingChoice, ComputerConnectionCard } from '../components/computer-connection';
import { Group, NavigationRow, Title, ui, usePalette } from '../components/ui';
import { useClarify } from '../state/clarify';
import { t } from '../i18n';

export default function Processing() {
  const c = usePalette();
  const { account, checkConnection } = useClarify();
  // This page shows the connection, so do not wait for the next automatic check.
  useFocusEffect(useCallback(() => { checkConnection(); }, [checkConnection]));
  // People reach this page from the computer chip or menu card, so in computer
  // mode it is named after the computer, not after the processing setting.
  return <><Stack.Screen options={{ title: t(account?.mode === 'computer' ? 'Meu computador' : 'Processamento') }} />
  <ScrollView testID="app.processing" style={{ flex: 1, backgroundColor: c.background }} contentContainerStyle={ui.content} contentInsetAdjustmentBehavior="automatic">
    {account?.mode === 'computer' && !account.computer?.paired && <Title subtitle={t('O iPhone usa o Clarify do seu computador para transcrever e revisar seus textos.')}>{t('Conecte seu computador')}</Title>}
    <ProcessingChoice />
    {account?.mode === 'computer' ? <ComputerConnectionCard /> : <Group>
      <NavigationRow title={t('Conta Clarify')} detail={account?.signedIn ? account.email : t('Entrar ou criar conta')} icon="person.crop.circle" onPress={() => router.push('/account')} />
    </Group>}
  </ScrollView></>;
}
