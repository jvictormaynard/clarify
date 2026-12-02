import { FeatureInfo } from '../../components/feature-info';
import { SafeAreaView } from 'react-native-safe-area-context';
import { WorkspaceHeader } from '../../components/workspace-header';
import { usePalette } from '../../components/ui';
import { t } from '../../i18n';
import Output from '../output';

export default function Style() {
  const c = usePalette();
  return <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.background }}>
    <WorkspaceHeader title={t('Estilo')} subtitle={t('Escolha a edição, o tom e o idioma dos seus ditados.')} accessory={<FeatureInfo kind="style" />} /><Output close={false} />
  </SafeAreaView>;
}
