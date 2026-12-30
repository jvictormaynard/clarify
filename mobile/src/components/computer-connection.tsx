import { useState } from 'react';
import { AccessibilityInfo, Alert, Text, View } from 'react-native';
import { router } from 'expo-router';
import { ActionRow, Button, Card, Group, IconButton, IconTile, NativeSheet, Notice, PressableScale, Section, StatusPill, Steps, TextButton, radius, space, titleMaxScale, type, ui, useLargeText, usePalette } from './ui';
import { AccountCard } from './account-card';
import { ConnectionLine } from './connection-line';
import { t } from '../i18n';
import { report, useClarify } from '../state/clarify';
import { errorMessage } from '../errors';
import { computerStatus } from '../processing';
import type { AccountSnapshot } from '../../modules/clarify-core';

// Hosted accounts can still switch to computer processing. Computer mode needs no choice.
export function ProcessingChoice() {
  const { account, accountBusy, computerCommand } = useClarify();
  const busy = accountBusy || !!account?.busy;
  if (account?.mode === 'computer') return null;
  return <Button testID="processing.computer" disabled={busy} onPress={() => void computerCommand('computer').catch(report)}>{t('Meu computador')}</Button>;
}

// iPhone and computer, linked: the picture that explains pairing before any text.
function PairingPicture({ connected = false, connecting = false }: { connected?: boolean; connecting?: boolean }) {
  const c = usePalette();
  return <View accessible={false} style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: space.sm, paddingVertical: space.lg }}>
    <IconTile icon="iphone" size={64} tint={c.text} />
    <ConnectionLine connected={connected} connecting={connecting} />
    <IconTile icon="desktopcomputer" size={64} tint={c.text} />
  </View>;
}

// The main Account route is protected until a computer is paired. Remote
// pairing needs the same account first. Mount the form only on request.
function PairingAccount({ account, busy }: { account: AccountSnapshot; busy: boolean }) {
  const [open, setOpen] = useState<'login' | 'account' | null>(null);
  const mode = account.signedIn ? 'account' : 'login';
  return <>
    <TextButton testID={account.signedIn ? 'computer.pairAccount' : 'computer.pairSignIn'} disabled={busy} onPress={() => setOpen(mode)}>
      {t(account.signedIn ? 'Conta Clarify' : account.pending ? 'Confirmar código' : 'Entrar para usar outra rede')}
    </TextButton>
    {open === mode && <NativeSheet visible title={t(account.pending ? 'setup_check_email' : 'Usar em qualquer rede')} onClose={() => { if (!busy) setOpen(null); }}>
      <AccountCard />
    </NativeSheet>}
  </>;
}

export function ComputerPairing() {
  const { account, accountBusy, computerCommand } = useClarify();
  const c = usePalette();
  const [helpOpen, setHelpOpen] = useState(false);
  const busy = accountBusy || !!account?.computer?.busy;
  return <View style={{ gap: space.lg }}>
    <PairingPicture />
    <Steps items={[t('Abra o Clarify no computador.'), t('setup_pairing_devices'), t('setup_pairing_scan')]} />
    <View style={{ gap: space.xxs }}>
      <Button primary testID="computer.scan" disabled={busy} onPress={() => void computerCommand('scan').catch(report)}>{t('Ler QR do computador')}</Button>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center' }}>
        <Text style={[ui.small, { color: c.muted, flexShrink: 1, textAlign: 'center' }]}>{t(account?.endpoint && account.signedIn
          ? 'setup_pairing_signed_in' : 'setup_pairing_wifi')}</Text>
        <IconButton testID="computer.pairHelp" icon="info.circle" label={t('Privacidade e ajuda')} tint={c.muted}
          expanded={helpOpen} onPress={() => setHelpOpen(true)} />
      </View>
      {!!account?.endpoint && <PairingAccount busy={busy} account={account} />}
    </View>
    {helpOpen && <NativeSheet visible title={t('Privacidade e ajuda')} onClose={() => setHelpOpen(false)}>
      <Text style={[ui.body, { color: c.text }]}>{t('setup_pairing_help')}</Text>
      {!!account?.endpoint && <Text style={[ui.body, { color: c.text }]}>{t('setup_pairing_networks')}</Text>}
      <Text style={[ui.body, { color: c.muted }]}>{t('setup_mobile_privacy')}</Text>
    </NativeSheet>}
  </View>;
}

/**
 * Where the paired computer works, from the iPhone's connection state. There is
 * one connection: the iPhone tries the local network first and the internet
 * next, without a mode the user must choose.
 */
export function computerReach(remote: string | undefined, signedIn: boolean) {
  switch (remote) {
    case 'connected': case 'registered': case 'webrtc_ready':
      return 'anywhere' as const;
    case 'webrtc_account_required': return 'sign_in' as const;
    case 'webrtc_pairing_required': return 'computer_sign_in' as const;
    case 'account_required': return signedIn ? 'reauthenticate' as const : 'sign_in' as const;
    case 'authorization_required': return signedIn ? 'authorize' as const : 'sign_in' as const;
    case 'registering': case 'webrtc_checking': return 'pending' as const;
    case 'webrtc_failed': return 'unconfirmed' as const;
    case 'failed': case 'cancelled': return 'retry' as const;
    default: return 'update' as const;
  }
}

export function ComputerConnectionCard() {
  const { account, accountBusy, connecting, computerCommand, accountCommand } = useClarify();
  const c = usePalette();
  const computer = account?.computer;
  // The app's own check must not lock the page. Native commands wait for it.
  const busy = accountBusy || (!!computer?.busy && !connecting);
  const paired = computer?.paired === true;
  // This card shows every result, so a check never opens an alert. VoiceOver
  // does not see the card change; read the result to it.
  const refresh = () => computerCommand('refresh').then(next => computerStatus(next.computer?.status), errorMessage)
    .then(result => AccessibilityInfo.announceForAccessibility(t(result)));
  const scan = () => void computerCommand('scan').catch(report);
  const disconnect = () => Alert.alert(t('Desconectar computador?'),
    t('Para conectar novamente, será preciso ler outro QR.'), [
      { text: t('Cancelar'), style: 'cancel' },
      { text: t('Desconectar'), style: 'destructive', onPress: () => void computerCommand('disconnect').catch(report) },
    ]);
  if (!paired || !account) return <ComputerPairing />;
  const tone = connecting ? 'idle' : computer.status === 'ready' ? 'ok' : computer.status === 'offline' ? 'idle' : computer.status === 'revoked' ? 'danger' : 'warning';
  const pill = connecting ? 'Conectando…' : computer.status === 'ready' ? 'Disponível' : computer.status === 'offline' ? 'Indisponível' : 'Pendente';
  const reach = computerReach(computer.remoteStatus, account.signedIn);
  const reachLabel = reach === 'anywhere' ? 'Funciona em qualquer rede.' : reach === 'pending' ? 'Ativando o acesso em qualquer rede…'
    : reach === 'unconfirmed' ? 'setup_remote_unconfirmed' : 'Funciona só na mesma rede Wi-Fi.';
  return <View style={{ gap: space.xl }}>
    <Card style={{ alignItems: 'center', gap: space.xs, paddingTop: space.xs, paddingBottom: space.xl }}>
      <PairingPicture connected={computer.status === 'ready'} connecting={connecting} />
      <Text accessibilityRole="header" style={[type.title, { color: c.text, textAlign: 'center' }]}>{computer.computerName || t('Meu computador')}</Text>
      <StatusPill tone={tone} label={t(pill)} align="center" testID={computer.status === 'ready' ? 'computer.status' : undefined} />
      <View style={{ gap: space.xxs, marginTop: space.xs }}>
        {computer.status !== 'ready' && <Text testID="computer.status" accessibilityLiveRegion="polite" style={[ui.body, { color: c.muted, textAlign: 'center' }]}>
          {t(computer.status === 'offline' ? 'Abra o Clarify no computador e mantenha-o ligado.' : computerStatus(computer.status))}</Text>}
        <Text testID="computer.reach" accessibilityLiveRegion="polite" style={[ui.body, { color: c.muted, textAlign: 'center' }]}>{t(reachLabel)}</Text>
      </View>
      {computer.status === 'offline' && <View style={{ alignSelf: 'stretch', marginTop: space.sm }}>
        <Button primary testID="computer.refresh" loading={connecting} disabled={busy} onPress={refresh}>{t('Verificar conexão')}</Button>
      </View>}
    </Card>
    {['ready', 'not_ready'].includes(computer.status) && !computer.ready &&
      <Notice testID="computer.dictationSetup" tone="warning">{t('setup_computer_dictation')}</Notice>}
    <AnywhereAccess reach={reach} account={account} busy={busy} reachable={['ready', 'not_ready'].includes(computer.status)}
      accountCommand={accountCommand} refresh={refresh} />
    <Group>
      {computer.status !== 'offline' && <ActionRow testID="computer.refresh" title={t('Verificar conexão')} loading={connecting} disabled={busy || connecting} onPress={refresh} />}
      <ActionRow testID="computer.replace" title={t('Conectar outro computador')} disabled={busy} onPress={scan} />
    </Group>
    <Group>
      <ActionRow testID="computer.disconnect" title={t('Desconectar computador')} destructive disabled={busy} onPress={disconnect} />
    </Group>
  </View>;
}

/** The one next step that makes the computer work from any network. Nothing when it already does. */
function AnywhereAccess({ reach, account, busy, reachable, accountCommand, refresh }: {
  reach: ReturnType<typeof computerReach>; account: AccountSnapshot; busy: boolean; reachable: boolean;
  accountCommand: (action: string, value?: string) => Promise<void>; refresh: () => void;
}) {
  const c = usePalette();
  const { onboardingRequired } = useClarify();
  if (reach === 'anywhere' || reach === 'pending' || reach === 'unconfirmed') return null;
  const message = {
    sign_in: 'Entre com a mesma conta Clarify do computador. Depois, o iPhone conecta por qualquer rede.',
    computer_sign_in: 'No computador, entre na sua conta Clarify. O iPhone recebe o acesso na próxima verificação na mesma rede Wi-Fi.',
    reauthenticate: 'Entre novamente para usar em qualquer rede. O pareamento será mantido.',
    authorize: 'Este computador usa uma versão anterior do acesso pela internet. Ative-o uma vez.',
    retry: 'Não foi possível confirmar o acesso em qualquer rede. A conexão na mesma rede Wi-Fi continua.',
    update: 'Atualize o Clarify no iPhone e no computador para usar em qualquer rede.',
  }[reach];
  // Both devices need the same account; the form below is the iPhone's half.
  const text = reach === 'computer_sign_in' && !account.signedIn
    ? 'Entre com a mesma conta Clarify aqui e no computador. Depois, o iPhone conecta por qualquer rede.' : message;
  return <Section title={t('Usar em qualquer rede')}>
    <Text testID="computer.remote-status" accessibilityLiveRegion="polite" style={[ui.body, { color: c.text }]}>{t(text)}</Text>
    {(reach === 'sign_in' || (reach === 'computer_sign_in' && !account.signedIn)) &&
      (onboardingRequired ? <PairingAccount account={account} busy={busy} /> :
        <Button primary testID="computer.sign-in" disabled={busy} onPress={() => router.push('/account')}>{t('Entrar ou criar conta')}</Button>)}
    {reach === 'reauthenticate' && reachable && <Button primary testID="computer.reauthenticate" disabled={busy} loading={busy}
      onPress={() => void accountCommand('logout').catch(report)}>{t('Entrar novamente')}</Button>}
    {reach === 'authorize' && reachable && <Button primary testID="computer.authorize-remote" disabled={busy}
      onPress={() => void accountCommand('connect').catch(report)}>{t('Ativar acesso pela internet')}</Button>}
    {reach === 'retry' && <Button testID="computer.remote-recover" disabled={busy} onPress={refresh}>{t('Verificar conexão')}</Button>}
  </Section>;
}

/** The paired computer and its state, for a page header. Opens Processing. */
export function ComputerChip() {
  const { account } = useClarify();
  const c = usePalette();
  const large = useLargeText();
  const computer = account?.computer;
  if (account?.mode !== 'computer') return null;
  const ready = computer?.paired && computer.status === 'ready';
  const name = computer?.paired ? computer.computerName || t('Meu computador') : t('Conecte seu computador');
  return <PressableScale testID="home.computer" accessibilityRole="button" accessibilityLabel={`${name}. ${t(computerStatus(computer?.paired ? computer.status : undefined))}`}
    onPress={() => router.push('/processing')} style={{ flexDirection: 'row', alignItems: 'center', gap: 6,
      paddingHorizontal: space.sm, paddingVertical: space.xxs, minHeight: 32, borderRadius: large ? radius.card : radius.round, backgroundColor: c.accentSoft }}>
    <View style={{ width: 7, height: 7, borderRadius: radius.round, backgroundColor: ready ? c.success : computer?.paired ? c.muted : c.warning }} />
    <Text maxFontSizeMultiplier={titleMaxScale} style={[type.label, { color: c.text, flexShrink: 1 }]}>{name}</Text>
  </PressableScale>;
}
