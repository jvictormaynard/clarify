import { useRef, useState } from 'react';
import { router } from 'expo-router';
import { ActivityIndicator, Switch, Text, View } from 'react-native';
import Core from '../../modules/clarify-core';
import { t } from '../i18n';
import { isBusy, report, useClarify } from '../state/clarify';
import { Card, IconTile, space, type, ui, useLargeText, usePalette } from './ui';

export function MicrophoneSwitch({ compact = false, bare = false }: { compact?: boolean; bare?: boolean } = {}) {
  const c = usePalette();
  const large = useLargeText();
  const { state, account, accountBusy, activate, activating, refresh } = useClarify();
  const pending = useRef(false);
  const [requested, setRequested] = useState<boolean | null>(null);
  const changing = requested !== null || activating;
  const blocked = changing || accountBusy || !!account?.busy || (!state.sessionActive && isBusy(state));
  async function change(enabled: boolean) {
    if (pending.current || blocked || enabled === state.sessionActive) return;
    if (enabled && !state.configured) { router.navigate('/settings'); return; }
    pending.current = true; setRequested(enabled);
    try {
      if (enabled) await activate();
      else { await Core.deactivate(); await refresh(); }
    } catch (error) { report(error); }
    finally { pending.current = false; setRequested(null); }
  }
  const enabled = requested ?? state.sessionActive;
  const toggle = <Switch accessibilityLabel={t("Ativar Clarify")} accessibilityState={{ busy: changing }} value={enabled}
        disabled={blocked} onValueChange={value => void change(value)}
        style={{ alignSelf: 'center' }} />;
  if (compact) return toggle;
  const copy = <View style={{ flex: large ? undefined : 1, minWidth: 0, gap: 2 }}>
        <Text style={[type.headline, { color: c.text }]}>{(enabled ? t('Microfone ativo') : t('Ativar Clarify'))}</Text>
        <Text accessibilityLiveRegion="polite" style={[ui.small, { color: c.muted }]}>{enabled ? t('O Clarify está ativo para receber ditados do teclado.') : t('Ative o Clarify antes de usar o microfone do teclado.')}</Text>
      </View>;
  // At accessibility sizes the text takes the full width and the switch moves under it.
  const row = large
    ? <View style={{ gap: space.sm, alignItems: 'flex-start' }}>
      {copy}
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>{toggle}{changing && <ActivityIndicator size="small" color={c.accent} />}</View>
    </View>
    : <View style={{ minHeight: 56, flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
      <IconTile icon={enabled ? 'mic.fill' : 'mic.slash'} size={40} tint={enabled ? c.background : c.muted} background={enabled ? c.text : c.accentSoft} />
      {copy}
      {changing && <ActivityIndicator size="small" color={c.accent} />}
      {toggle}
    </View>;
  return bare ? row : <Card style={{ paddingVertical: space.sm }}>{row}</Card>;
}
