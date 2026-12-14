import { t } from "../../i18n";
import { usePalette } from '../../components/ui';
import { NativeTabs } from 'expo-router/unstable-native-tabs';

export default function TabsLayout() {
  const c = usePalette();
  return <NativeTabs tintColor={c.brand}>
    <NativeTabs.Trigger name="index"><NativeTabs.Trigger.Label>{t("Início")}</NativeTabs.Trigger.Label><NativeTabs.Trigger.Icon sf={{ default: 'house', selected: 'house.fill' }} /></NativeTabs.Trigger>
    <NativeTabs.Trigger name="library"><NativeTabs.Trigger.Label>{t("Biblioteca")}</NativeTabs.Trigger.Label><NativeTabs.Trigger.Icon sf={{ default: 'books.vertical', selected: 'books.vertical.fill' }} /></NativeTabs.Trigger>
    <NativeTabs.Trigger name="style"><NativeTabs.Trigger.Label>{t("Estilo")}</NativeTabs.Trigger.Label><NativeTabs.Trigger.Icon sf="textformat" /></NativeTabs.Trigger>
    <NativeTabs.Trigger name="actions"><NativeTabs.Trigger.Label>{t("Ações")}</NativeTabs.Trigger.Label><NativeTabs.Trigger.Icon sf={{ default: 'bolt', selected: 'bolt.fill' }} /></NativeTabs.Trigger>
    <NativeTabs.Trigger name="words" hidden />
    <NativeTabs.Trigger name="phrases" hidden />
    <NativeTabs.Trigger name="preferences" hidden />
  </NativeTabs>;
}
