import { FeatureInfo } from '../../components/feature-info';
import { SafeAreaView } from 'react-native-safe-area-context';
import { View } from 'react-native';
import { KeyboardPage, space, usePalette } from '../../components/ui';
import { WorkspaceHeader } from '../../components/workspace-header';
import { ComputerText } from '../../components/computer-text';
import { t } from '../../i18n';

export default function Actions() {
  const c = usePalette();
  // The large title scrolls with the page, as on Home and Library.
  return <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: c.background }}>
    <KeyboardPage contentContainerStyle={{ paddingTop: 0 }}>
      <View style={{ marginHorizontal: -space.lg }}>
        <WorkspaceHeader title={t('Ações')} subtitle={t('Mude qualquer texto com suas ações salvas.')} accessory={<FeatureInfo kind="actions" />} />
      </View>
      <ComputerText />
    </KeyboardPage>
  </SafeAreaView>;
}
