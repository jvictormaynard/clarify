import { FeatureInfo } from '../components/feature-info';
import { t } from "../i18n";
import { DarkTheme, DefaultTheme, ThemeProvider, Stack } from 'expo-router';
import { ActivityIndicator, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { Button, space, usePalette, useReducedMotion } from '../components/ui';
import { ClarifyLogo } from '../components/clarify-logo';
import { ClarifyProvider, report, useClarify } from '../state/clarify';

import { processingAvailable } from '../processing';

export const unstable_settings = { anchor: '(tabs)' };

function Navigation() {
  const c = usePalette();
  const reducedMotion = useReducedMotion();
  const { account, onboardingRequired, setupError, refreshOnboarding, refreshAccount } = useClarify();
  if (onboardingRequired === null || !account) return <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center', gap: space.xl, padding: space.xl, backgroundColor: c.background }}>
    <ClarifyLogo size={48} />
    <ActivityIndicator color={c.muted} />
    {(setupError || !account) && <View style={{ alignSelf: 'stretch' }}><Button onPress={() => { void refreshOnboarding(); void refreshAccount().catch(report); }}>{t("Tentar carregar novamente")}</Button></View>}
  </View>;
  const showOnboarding = onboardingRequired;
  const showSignIn = !showOnboarding && !processingAvailable(account);
  return <Stack screenOptions={{ headerShown: false, animation: reducedMotion ? 'none' : 'fade', headerBackButtonDisplayMode: 'minimal' }}>
    <Stack.Protected guard={showOnboarding}><Stack.Screen name="onboarding" /></Stack.Protected>
    <Stack.Protected guard={showSignIn}><Stack.Screen name="sign-in" options={{ animation: reducedMotion ? 'none' : 'fade' }} /></Stack.Protected>
    <Stack.Protected guard={!showOnboarding && processingAvailable(account)}>
      <Stack.Screen name="(tabs)" />
      <Stack.Screen name="account" options={{ headerShown: true, title: t('Conta'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="dictionary" options={{ headerRight: () => <FeatureInfo kind="dictionary" />, headerShown: true, title: t('Dicionário'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="text-actions" options={{ headerRight: () => <FeatureInfo kind="actions" />, headerShown: true, title: t('Gerenciar ações'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="snippets" options={{ headerRight: () => <FeatureInfo kind="snippets" />, headerShown: true, title: t('Snippets'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="processing" options={{ headerShown: true, title: t('Processamento'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="output" options={{ headerRight: () => <FeatureInfo kind="style" />, headerShown: true, title: t('Estilo do ditado'), presentation: 'formSheet', animation: reducedMotion ? 'none' : 'slide_from_bottom' }} />
      <Stack.Screen name="microphone" options={{ headerShown: true, title: t('Microfone e teclado'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="privacy" options={{ headerShown: true, title: t('Histórico e privacidade'), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="settings" options={{ headerShown: false, title: t("Ajustes"), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
      <Stack.Screen name="guide" options={{ headerShown: false, title: t("Como usar"), animation: reducedMotion ? 'none' : 'slide_from_right' }} />
    </Stack.Protected>
  </Stack>;
}

export default function Layout() {
  const c = usePalette();
  const theme = c.dark ? DarkTheme : DefaultTheme;
  return <ClarifyProvider><ThemeProvider value={{ ...theme, colors: { ...theme.colors, primary: c.text, background: c.background, card: c.card, text: c.text, border: c.line, notification: c.text } }}>
    <StatusBar style={c.dark ? 'light' : 'dark'} />
    <Navigation />
  </ThemeProvider></ClarifyProvider>;
}
