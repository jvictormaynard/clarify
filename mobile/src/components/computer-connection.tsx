import { useState } from 'react';
import { ActivityIndicator, Alert, Text, View } from 'react-native';
import { Button, Card, TextButton, ui, usePalette } from './ui';
import { t } from '../i18n';
import { report, useClarify } from '../state/clarify';
import { computerStatus } from '../processing';
import { AccountSignIn } from './account-sign-in';
import type { AccountSnapshot } from '../../modules/clarify-core';

export function ProcessingChoice() {
  const { account, accountBusy, computerCommand } = useClarify();
  const c = usePalette();
  const busy = accountBusy || !!account?.busy;
  return <View style={{ gap: 10 }}>
    <Text style={[ui.small, { color: c.muted }]}>{t('setup_phone_hint')}</Text>
    <Button testID="processing.computer" disabled={busy} onPress={() => void computerCommand('computer').catch(report)}>{t('Meu computador')}</Button>
  </View>;
}

export function ComputerConnectionCard() {
  const { account, accountBusy, computerCommand, accountCommand } = useClarify();
  const c = usePalette();
  const [managing, setManaging] = useState(false);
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
  return <View style={{ gap: 16 }}>
    <Card>
      <Text accessibilityRole="header" style={[ui.section, { color: c.text }]}>{paired ? computer.computerName || t('Meu computador') : t('Conectar computador')}</Text>
      {paired ? <>
        <Text testID="computer.status" accessibilityLiveRegion="polite" style={[ui.body, { color: c.text }]}>{t(computerStatus(computer.status))}</Text>
        {computer.status === 'offline' && <Text style={[ui.small, { color: c.muted }]}>{t('Abra o Clarify no computador e mantenha-o ligado.')}</Text>}
        <Button testID="computer.refresh" primary={computer.status === 'offline'} loading={!!computer.busy && computer.remoteStatus !== 'registering'} disabled={busy} onPress={refresh}>{t('Verificar conexão')}</Button>
        <TextButton testID="computer.manage" disabled={busy} expanded={managing} onPress={() => setManaging(!managing)}>{t(managing ? 'Ocultar opções' : 'Gerenciar conexão')}</TextButton>
        {managing && <>
          <Button testID="computer.scan" disabled={busy} onPress={scan}>{t('Conectar outro computador')}</Button>
          <TextButton testID="computer.disconnect" disabled={busy} onPress={disconnect}>{t('Desconectar computador')}</TextButton>
        </>}
      </> : <>
        <Text style={[ui.body, { color: c.text }]}>{t('No PC, abra Conectar celular e gere um QR.')}</Text>
        <Text style={[ui.small, { color: c.muted }]}>{t('Na primeira conexão, use a mesma rede Wi-Fi.')}</Text>
        <Button primary testID="computer.scan" disabled={busy} onPress={scan}>{t('Ler QR do computador')}</Button>
      </>}
    </Card>
    {paired && account && <RemoteAccess account={account} busy={busy} accountCommand={accountCommand}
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
  return <Card>
    <Text accessibilityRole="header" style={[ui.section, { color: c.text }]}>{t('Fora do Wi-Fi')}</Text>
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
  </Card>;
}

export function ComputerLibraryNotice() {
  const c = usePalette();
  return <Card><Text style={[ui.body, { color: c.text }]}>{t('Use o dicionário e os snippets configurados no computador.')}</Text>
    <Text style={[ui.small, { color: c.muted }]}>{t('Esta conexão não envia o dicionário, os snippets ou o histórico do iPhone para uma conta Clarify.')}</Text></Card>;
}
