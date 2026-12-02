import { useState } from 'react';
import { ActivityIndicator, Alert, Text, View } from 'react-native';
import { router } from 'expo-router';
import { ActionRow, Button, Card, Group, IconTile, PressableScale, Section, StatusPill, Steps, radius, space, type, ui, usePalette } from './ui';
import { t } from '../i18n';
import { report, useClarify } from '../state/clarify';
import { computerStatus } from '../processing';
import { AccountSignIn } from './account-sign-in';
import type { AccountSnapshot } from '../../modules/clarify-core';

// Hosted accounts can still switch to computer processing. Computer mode needs no choice.
export function ProcessingChoice() {
  const { account, accountBusy, computerCommand } = useClarify();
  const busy = accountBusy || !!account?.busy;
  if (account?.mode === 'computer') return null;
  return <Button testID="processing.computer" disabled={busy} onPress={() => void computerCommand('computer').catch(report)}>{t('Meu computador')}</Button>;
}

// iPhone and computer, linked: the picture that explains pairing before any text.
function PairingPicture({ paired }: { paired: boolean }) {
  const c = usePalette();
  return <View accessible={false} style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: space.sm, paddingVertical: space.lg }}>
    <IconTile icon="iphone" size={64} tint={c.text} />
    <View style={{ flexDirection: 'row', gap: 5 }}>{[0, 1, 2, 3, 4].map(dot => <View key={dot}
      style={{ width: 5, height: 5, borderRadius: radius.round, backgroundColor: paired ? c.success : c.line }} />)}</View>
    <IconTile icon="desktopcomputer" size={64} tint={c.text} />
  </View>;
}

/** Pairing before a computer is connected: one picture, three steps, one action. */
export function ComputerPairing() {
  const { account, accountBusy, computerCommand } = useClarify();
  const c = usePalette();
  const busy = accountBusy || !!account?.computer?.busy;
  return <View style={{ gap: space.lg }}>
    <PairingPicture paired={false} />
    <Steps items={[t('Abra o Clarify no computador.'), t('No PC, abra Conectar celular e gere um QR.'), t('Leia o QR com este iPhone.')]} />
    <Button primary testID="computer.scan" disabled={busy} onPress={() => void computerCommand('scan').catch(report)}>{t('Ler QR do computador')}</Button>
    <View style={{ gap: space.xs, paddingHorizontal: space.xxs }}>
      <Text style={[ui.small, { color: c.muted }]}>{t('Na primeira conexão, use a mesma rede Wi-Fi.')}</Text>
      <Text style={[ui.small, { color: c.muted }]}>{t('O áudio e o texto são processados no seu computador. Nenhuma conta é necessária no Wi-Fi.')}</Text>
    </View>
  </View>;
}

export function ComputerConnectionCard() {
  const { account, accountBusy, computerCommand, accountCommand } = useClarify();
  const c = usePalette();
  const [refreshing, setRefreshing] = useState(false);
  const computer = account?.computer;
  const busy = accountBusy || !!computer?.busy;
  const paired = computer?.paired === true;
  const refresh = () => computerCommand('refresh').catch(report);
  const refreshInternet = () => {
    setRefreshing(true);
    return computerCommand('refresh-internet').catch(report).finally(() => setRefreshing(false));
  };
  const scan = () => void computerCommand('scan').catch(report);
  const disconnect = () => Alert.alert(t('Desconectar computador?'),
    t('Para conectar novamente, será preciso ler outro QR.'), [
      { text: t('Cancelar'), style: 'cancel' },
      { text: t('Desconectar'), style: 'destructive', onPress: () => void computerCommand('disconnect').catch(report) },
    ]);
  if (!paired) return <ComputerPairing />;
  const tone = computer.status === 'ready' ? 'ok' : computer.status === 'offline' ? 'idle' : computer.status === 'revoked' ? 'danger' : 'warning';
  const pill = computer.status === 'ready' ? 'Disponível' : computer.status === 'offline' ? 'Indisponível' : 'Pendente';
  return <View style={{ gap: space.xl }}>
    <Card style={{ alignItems: 'center', gap: space.xs, paddingTop: space.xs, paddingBottom: space.xl }}>
      <PairingPicture paired={computer.status === 'ready'} />
      <Text accessibilityRole="header" style={[type.title, { color: c.text, textAlign: 'center' }]}>{computer.computerName || t('Meu computador')}</Text>
      <StatusPill tone={tone} label={t(pill)} align="center" testID={computer.status === 'ready' ? 'computer.status' : undefined} />
      {computer.status !== 'ready' && <Text testID="computer.status" accessibilityLiveRegion="polite" style={[ui.body, { color: c.muted, textAlign: 'center', marginTop: space.xs }]}>
        {t(computer.status === 'offline' ? 'Abra o Clarify no computador e mantenha-o ligado.' : computerStatus(computer.status))}</Text>}
      {computer.status === 'offline' && <View style={{ alignSelf: 'stretch', marginTop: space.sm }}>
        <Button primary testID="computer.refresh" loading={!!computer.busy && computer.remoteStatus !== 'registering'} disabled={busy} onPress={refresh}>{t('Verificar conexão')}</Button>
      </View>}
    </Card>
    <Group>
      {computer.status !== 'offline' && <ActionRow testID="computer.refresh" title={t('Verificar conexão')} loading={!!computer.busy && computer.remoteStatus !== 'registering'} disabled={busy} onPress={refresh} />}
      <ActionRow testID="computer.replace" title={t('Conectar outro computador')} disabled={busy} onPress={scan} />
    </Group>
    <Group>
      <ActionRow testID="computer.disconnect" title={t('Desconectar computador')} destructive disabled={busy} onPress={disconnect} />
    </Group>
    {account && <RemoteAccess account={account} busy={busy} accountCommand={accountCommand}
      refresh={refresh} refreshInternet={refreshInternet} refreshing={refreshing} scan={scan} />}
  </View>;
}

function RemoteAccess({ account, busy, accountCommand, refresh, refreshInternet, refreshing, scan }: {
  account: AccountSnapshot; busy: boolean; refreshing: boolean;
  accountCommand: (action: string, value?: string) => Promise<void>; refresh: () => void; refreshInternet: () => void; scan: () => void;
}) {
  const c = usePalette();
  const computer = account.computer!;
  const remote = computer.remoteStatus ?? 'unavailable';
  const canCheckWebRTC = ['webrtc_ready', 'webrtc_failed', 'webrtc_checking', 'connected'].includes(remote);
  const checking = remote === 'webrtc_checking' || (refreshing && canCheckWebRTC);
  const reachable = ['ready', 'not_ready'].includes(computer.status);
  const authorization = ['account_required', 'authorization_required'].includes(remote);
  const renew = remote === 'account_required' && account.signedIn;
  const message = checking ? 'Verificando a conexão pela internet…'
    : remote === 'connected' ? 'Conectado pela internet.'
    : remote === 'webrtc_unconfigured' ? 'Esta versão do Clarify não tem acesso fora do Wi-Fi configurado.'
    : remote === 'webrtc_pairing_required' ? 'Configure o acesso pela internet no computador. Depois, use a mesma rede Wi-Fi e leia um novo QR.'
    : remote === 'webrtc_account_required' ? 'Entre com uma conta gratuita para autorizar a conexão.'
    : remote === 'webrtc_failed' ? 'Não foi possível conectar pela internet. Abra o Clarify no computador e tente novamente.'
    : remote === 'webrtc_ready' ? 'Verifique se o computador está disponível pela internet.'
    : remote === 'registered' ? 'Acesso pela internet configurado.'
    : remote === 'registering' ? 'Ativando acesso pela internet…'
    : ['failed', 'cancelled'].includes(remote) ? 'Não foi possível confirmar a ativação. A conexão local foi mantida.'
    : ['unsupported', 'disabled'].includes(remote) ? 'Atualize o Clarify para usar fora do Wi-Fi.'
    : !reachable ? 'Conecte o iPhone à mesma rede do PC para configurar.'
    : renew ? 'Entre novamente para autorizar esta conexão. O pareamento será mantido.'
    : authorization && !account.signedIn ? 'Entre com uma conta gratuita para autorizar a conexão.'
    : 'Use seus modelos do PC também com os dados móveis.';
  return <Section title={t('Fora do Wi-Fi')}>
    <Text testID="computer.remote-status" accessibilityLiveRegion="polite" style={[ui.body, { color: c.text }]}>{t(message)}</Text>
    {!checking && ['registered', 'connected'].includes(remote) && <Text style={[ui.small, { color: c.muted }]}>{t('O computador precisa continuar ligado, com o Clarify aberto.')}</Text>}
    {((checking && !canCheckWebRTC) || remote === 'registering') && <ActivityIndicator accessibilityLabel={t(message)} color={c.text} />}
    {remote === 'webrtc_pairing_required' && <Button testID="computer.remote-scan" disabled={busy} onPress={scan}>{t('Ler QR do computador')}</Button>}
    {remote === 'webrtc_account_required' && <AccountSignIn account={account} busy={busy} command={accountCommand} />}
    {authorization && reachable && (renew
      ? <Button primary testID="computer.reauthenticate" disabled={busy} loading={busy} onPress={() => void accountCommand('logout').catch(report)}>{t('Entrar novamente')}</Button>
      : !account.signedIn ? <AccountSignIn account={account} busy={busy} command={accountCommand} />
      : <Button primary testID="computer.authorize-remote" disabled={busy || !reachable} onPress={() => void accountCommand('connect').catch(report)}>{t('Ativar acesso pela internet')}</Button>)}
    {canCheckWebRTC && <Button testID="computer.remote-recover" disabled={busy} loading={checking} onPress={refreshInternet}>{t('Verificar conexão pela internet')}</Button>}
    {['failed', 'cancelled', 'unavailable'].includes(remote) && <Button primary={reachable} testID="computer.remote-recover" disabled={busy} onPress={refresh}>{t('Verificar ativação')}</Button>}
  </Section>;
}

export function ComputerLibraryNotice() {
  const c = usePalette();
  return <Card><Text style={[ui.body, { color: c.text }]}>{t('Use o dicionário e os snippets configurados no computador.')}</Text>
    <Text style={[ui.small, { color: c.muted }]}>{t('Esta conexão não envia o dicionário, os snippets ou o histórico do iPhone para uma conta Clarify.')}</Text></Card>;
}

/** The paired computer and its state, for a page header. Opens Processing. */
export function ComputerChip() {
  const { account } = useClarify();
  const c = usePalette();
  const computer = account?.computer;
  if (account?.mode !== 'computer') return null;
  const ready = computer?.paired && computer.status === 'ready';
  const name = computer?.paired ? computer.computerName || t('Meu computador') : t('Conecte seu computador');
  return <PressableScale testID="home.computer" accessibilityRole="button" accessibilityLabel={`${name}. ${t(computerStatus(computer?.paired ? computer.status : undefined))}`}
    onPress={() => router.push('/processing')} style={{ flexDirection: 'row', alignItems: 'center', gap: 6, maxWidth: 220,
      paddingHorizontal: space.sm, minHeight: 32, borderRadius: radius.round, backgroundColor: c.accentSoft }}>
    <View style={{ width: 7, height: 7, borderRadius: radius.round, backgroundColor: ready ? c.success : computer?.paired ? c.muted : c.warning }} />
    <Text numberOfLines={1} style={[type.label, { color: c.text, flexShrink: 1 }]}>{name}</Text>
  </PressableScale>;
}
