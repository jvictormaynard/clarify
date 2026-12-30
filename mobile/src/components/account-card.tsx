import { t } from "../i18n";
import { useState, type ReactNode } from 'react';
import { Alert, Text, View } from 'react-native';
import { ActionRow, Button, Card, Group, Notice, radius, space, type, ui, usePalette } from './ui';
import { isBusy, report, useClarify } from '../state/clarify';
import { AccountSignIn } from './account-sign-in';
import { AccountEndpointRecovery } from './account-endpoint-recovery';

export function AccountCard({ children }: { children?: ReactNode }) {
  const c = usePalette();
  const { state, account, accountBusy, accountCommand } = useClarify();
  const busy = isBusy(state) || accountBusy || account?.busy;
  const [action, setAction] = useState('');
  const command = (action: string, value = '') => { setAction(action); void accountCommand(action, value).catch(report).finally(() => setAction('')); };
  if (!account) return null;
  const error = account.error && <Notice tone="danger">{t(account.error)}</Notice>;
  if (!account.signedIn) return <Card style={{ gap: space.md }}>
      {!account.pending && <View style={{ gap: space.xxs }}>
        {account.mode !== 'computer' && <Text accessibilityRole="header" style={[type.headline, { color: c.text }]}>{t("Conta Clarify")}</Text>}
        <Text style={[ui.body, { color: c.muted }]}>{t(account.mode === 'computer' ? 'setup_pairing_account' : 'Entre ou crie sua conta Clarify.')}</Text>
      </View>}
      {error}
      <AccountSignIn account={account} busy={!!busy} command={accountCommand} />
    </Card>;
  const initial = Array.from(account.email.trim())[0]?.toLocaleUpperCase() ?? '';
  return <View style={{ gap: space.xl }}>
    {account.endpointRecovery && <Card><AccountEndpointRecovery account={account} busy={!!busy} command={accountCommand} /></Card>}
    <View style={{ alignItems: 'center', gap: space.sm, paddingTop: space.xs }}>
      <View accessible={false} style={{ width: 72, height: 72, borderRadius: radius.round, backgroundColor: c.accentSoft, alignItems: 'center', justifyContent: 'center' }}>
        <Text style={[type.largeTitle, { color: c.text, fontWeight: '600' }]}>{initial}</Text>
      </View>
      <View style={{ alignItems: 'center', gap: 2 }}>
        <Text style={[type.label, { color: c.muted }]}>{t("Conta Clarify")}</Text>
        <Text selectable style={[type.title, { color: c.text, textAlign: 'center' }]}>{account.email}</Text>
        <Text style={[ui.small, { color: c.muted, textAlign: 'center' }]}>{t(account.mode === 'computer' ? 'setup_pairing_signed_in' : 'Dicionário compartilhado entre seus dispositivos.')}</Text>
      </View>
      {error}
    </View>
    {account.dictionaryConflict && <Card>
        <Notice tone="warning">{t("Escolha somente para as palavras ou snippets alterados nos dois dispositivos. As outras alterações serão combinadas.")}</Notice>
        <Button loading={action === 'sync-local'} disabled={busy} onPress={() => command('sync-local')}>{t("Manter as versões deste iPhone")}</Button>
        <Button loading={action === 'sync-remote'} disabled={busy} onPress={() => command('sync-remote')}>{t("Usar as versões da conta")}</Button>
    </Card>}
    {children}
    <Group>
      <ActionRow testID="account.logout" title={t("Sair da conta")} loading={action === 'logout'} disabled={!!busy} onPress={() => command('logout')} />
    </Group>
    <Group>
      <ActionRow testID="account.delete" title={t("Excluir conta")} destructive loading={action === 'delete'} disabled={!!busy} onPress={() => Alert.alert(t("Excluir conta Clarify?"), t("Excluir a conta remove o dicionário, os snippets e o histórico compartilhados e o acesso ao serviço. Esta ação não pode ser desfeita. Os registros locais serão mantidos."), [{ text: t("Cancelar"), style: 'cancel' }, { text: t("Excluir conta"), style: 'destructive', onPress: () => command('delete') }])} />
    </Group>
  </View>;
}
