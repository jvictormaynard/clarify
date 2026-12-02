import { FeatureInfo } from '../../components/feature-info';
import { SafeAreaView } from 'react-native-safe-area-context';
import { WorkspaceHeader } from '../../components/workspace-header';
import { View } from 'react-native';
import { space, usePalette } from '../../components/ui';
import { t } from '../../i18n';
import Output from '../output';

export default function Style() {
  const c = usePalette();
  return <SafeAreaView edges={['top']} style={{ flex: 1, backgroundColor: c.background }}>
    {/* The large title scrolls with the page, as on Home and Library. */}
    <Output close={false} introduction={<View style={{ marginHorizontal: -space.lg }}>
      <WorkspaceHeader title={t('Estilo')} subtitle={t('Escolha a edição, o tom e o idioma dos seus ditados.')} accessory={<FeatureInfo kind="style" />} /></View>} />
  </SafeAreaView>;
}
