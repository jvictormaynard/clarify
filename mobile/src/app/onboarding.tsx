import { useState } from 'react';
import { ActivityIndicator, Linking, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { OnboardingDemo } from '../components/onboarding-demo';
import { OnboardingHeader, WelcomeBenefits, PrivacyNote, PrivacyLink, onboardingStyles, OnboardingTitle as Title } from '../components/onboarding-ui';
import { QuickStartGuide } from '../components/quick-start-guide';
import { Button, KeyboardPage, Notice, StepContent, TextButton, space, usePalette } from '../components/ui';
import { t } from '../i18n';
import { isBusy, report, useClarify } from '../state/clarify';
import { MicrophonePermissionDeniedError } from '../state/activation';

import { ComputerConnectionCard } from '../components/computer-connection';
import { processingAvailable } from '../processing';

export default function Onboarding() {
  const c = usePalette();
  const { account, refreshAccount, markOnboardingPresented, dismissOnboarding, completeOnboarding, accountBusy, activate, activating, state } = useClarify();
  const [page, setPage] = useState<'welcome' | 'computer' | 'keyboard'>('welcome');
  const [saving, setSaving] = useState(false);
  const [permissionDenied, setPermissionDenied] = useState(false);
  const busy = saving || activating || accountBusy || !!account?.busy || isBusy(state);
  // A paired computer may be offline or ready for text actions only. A
  // transient check must not unmount an open keyboard practice draft.
  const step = page === 'welcome' ? 'welcome' : !processingAvailable(account) ? 'pair'
    : page === 'keyboard' ? 'guide' : account?.computer?.status === 'ready' && account.computer.ready ? 'ready' : 'pair';
  async function finish(withMicrophone = false) {
    if (busy) return;
    setSaving(true);
    try {
      if (withMicrophone && !state.sessionActive) {
        setPermissionDenied(false);
        try { await activate(); }
        catch (error) { setPermissionDenied(error instanceof MicrophonePermissionDeniedError); report(error); return; }
      }
      // Only the keyboard guide can confirm a successful practice.
      await dismissOnboarding();
    }
    catch (error) { report(error); }
    finally { setSaving(false); }
  }
  return <SafeAreaView style={{ flex: 1, backgroundColor: c.background }}>
    <KeyboardPage contentContainerStyle={{ paddingTop: 8, gap: 0 }}>
      <View onLayout={() => void markOnboardingPresented().catch(report)} style={{ width: '100%', flexGrow: 1 }}>
        <StepContent step={step} style={{ flexGrow: 1 }}>
          {step === 'welcome' ? <View testID="onboarding.welcome" collapsable={false} style={{ flexGrow: 1, gap: 16 }}>
            <OnboardingHeader testID="onboarding.skip" title="Clarify" close onBack={() => void finish()} disabled={busy} />
            <Title subtitle={t('Diga o que precisa. O Clarify cuida do texto.')}>{t('Boas-vindas ao Clarify')}</Title>
            <OnboardingDemo />
            <WelcomeBenefits />
            <PrivacyNote>{t('setup_mobile_privacy')}</PrivacyNote>
            <View style={onboardingStyles.footer}>
              <Button primary testID="onboarding.continue" disabled={busy} onPress={() => setPage('computer')}>{t('Vamos começar')}</Button>
              <PrivacyLink />
            </View>
          </View> : !account ? <>
            <ActivityIndicator color={c.text} />
            <Button onPress={() => void refreshAccount().catch(report)}>{t('Tentar carregar novamente')}</Button>
            <TextButton testID="onboarding.skip" onPress={() => void finish()}>{t('Fechar')}</TextButton>
          </> : step === 'guide' ? <QuickStartGuide onBack={() => setPage('computer')} key={account.computer?.computerID}
            onFinish={confirmed => confirmed ? completeOnboarding() : dismissOnboarding()} busy={busy} />
          : step === 'ready' ? <View testID="onboarding.ready" style={{ flexGrow: 1, gap: space.lg }}>
            <OnboardingHeader title="Clarify" close testID="onboarding.skip" onBack={() => void finish()} disabled={busy} />
            <Title subtitle={t('setup_dictate_here_hint')}>{t('Dite no Clarify')}</Title>
            <PrivacyNote>{t('setup_dictation_microphone')}</PrivacyNote>
            {permissionDenied && !state.sessionActive && <TextButton testID="onboarding.microphoneSettings" disabled={busy}
              onPress={() => void Linking.openSettings().catch(report)}>{t('Abrir Ajustes do iPhone')}</TextButton>}
            <View style={onboardingStyles.footer}>
              <Button primary testID="onboarding.dictate" disabled={busy} loading={activating}
                onPress={() => void finish(true)}>{t(state.sessionActive ? 'Continuar' : 'Ativar microfone')}</Button>
              <TextButton testID="onboarding.keyboardSetup" disabled={busy}
                onPress={() => { setPermissionDenied(false); setPage('keyboard'); }}>{t('Configurar teclado para outros apps')}</TextButton>
            </View>
          </View> : <>
            <OnboardingHeader title="Clarify" onBack={() => setPage('welcome')} disabled={busy} />
            <Title>{t(account.computer?.paired ? 'Meu computador' : 'Conecte seu computador')}</Title>
            <ComputerConnectionCard />
            {account.error && <Notice tone="danger">{t(account.error)}</Notice>}
            <TextButton testID="onboarding.skip" disabled={busy} onPress={() => void finish()}>{t('Fechar introdução')}</TextButton>
          </>}
        </StepContent>
      </View>
    </KeyboardPage>
  </SafeAreaView>;
}
