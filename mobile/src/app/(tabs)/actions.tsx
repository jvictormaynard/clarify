import { FeatureInfo } from '../../components/feature-info';
import { SafeAreaView } from 'react-native-safe-area-context';
import { KeyboardPage, usePalette } from '../../components/ui';
import { WorkspaceHeader } from '../../components/workspace-header';
import { ComputerText } from '../../components/computer-text';
import { t } from '../../i18n';

export default function Actions() {
  const c = usePalette();
  return <SafeAreaView edges={['top', 'bottom']} style={{ flex: 1, backgroundColor: c.background }}>
    <WorkspaceHeader title={t('Ações')} subtitle={t('Execute a ação. Revise o resultado e copie quando quiser.')} accessory={<FeatureInfo kind="actions" />} /><KeyboardPage><ComputerText /></KeyboardPage>
  </SafeAreaView>;
}
