import { t } from "../i18n";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { Alert, AppState } from 'react-native';
import Core, { type Snapshot, type AccountSnapshot } from '../../modules/clarify-core';
import { activateMicrophone } from './activation';
import { errorMessage } from '../errors';
import { connectionCheckDelay } from '../processing';
import { motion } from '../components/design-system';

const idle: Snapshot = { sessionActive: false, heartbeat: 0, phase: 'idle', configured: false };
export const isBusy = (state: Snapshot) => ['recording', 'locked', 'transcribing', 'rewriting'].includes(state.phase);
export function report(error: unknown) {
  Alert.alert('Clarify', t(errorMessage(error)));
}

function useClarifyState() {
  const [state, setState] = useState(idle);
  const [account, setAccount] = useState<AccountSnapshot>();
  const [accountBusy, setAccountBusy] = useState(false);
  const [onboardingRequired, setOnboardingRequired] = useState<boolean | null>(null);
  const [setupError, setSetupError] = useState(false);
  const mounted = useRef(true);
  const accountRequest = useRef(0);
  const setupRequest = useRef(0);
  const presentation = useRef<Promise<void> | null>(null);
  const markOnboardingPresented = useCallback(() => {
    if (!presentation.current) {
      presentation.current = Core.markOnboardingPresented().catch(error => {
        presentation.current = null;
        throw error;
      });
    }
    return presentation.current;
  }, []);
  const refreshOnboarding = useCallback(async () => {
    const request = ++setupRequest.current;
    try {
      const required = await Core.onboardingRequired();
      if (mounted.current && request === setupRequest.current) { setOnboardingRequired(required); setSetupError(false); }
    } catch { if (mounted.current && request === setupRequest.current) setSetupError(true); }
  }, []);
  const dismissOnboarding = useCallback(async () => {
    await markOnboardingPresented();
    ++setupRequest.current;
    if (mounted.current) setOnboardingRequired(false);
  }, [markOnboardingPresented]);
  const completeOnboarding = useCallback(async () => {
    const request = ++setupRequest.current;
    await Core.completeOnboarding();
    if (mounted.current && request === setupRequest.current) setOnboardingRequired(false);
  }, []);
  // Presentation is read once per app launch. Account changes do not restart it.
  useEffect(() => {
    let active = true;
    const request = ++setupRequest.current;
    void Core.onboardingRequired().then(required => {
      if (active && request === setupRequest.current) { setOnboardingRequired(required); setSetupError(false); }
    }).catch(() => { if (active && request === setupRequest.current) setSetupError(true); });
    return () => { active = false; };
  }, []);
  const refreshAccount = useCallback(async () => {
    const request = ++accountRequest.current;
    const value = await Core.getAccount();
    if (mounted.current && request === accountRequest.current) setAccount(value);
    return value;
  }, []);
  const accountCommand = useCallback(async (action: string, value = '') => {
    // The original social command owns busy state until native cleanup ends.
    if (action === 'cancel-social') { await Core.accountCommand(action, value); return; }
    const request = ++accountRequest.current;
    setAccountBusy(true);
    try {
      const next = await Core.accountCommand(action, value);
      if (mounted.current && request === accountRequest.current) setAccount(next);
    }
    finally { setAccountBusy(false); await refreshAccount(); }
  }, [refreshAccount]);
  // A check that the user started, and the app's own check. See `connecting`.
  const [manualCheck, setManualCheck] = useState(false);
  const [automaticCheck, setAutomaticCheck] = useState(false);
  const checkEnd = useRef<ReturnType<typeof setTimeout>>(undefined);
  const automaticChecks = useRef<{ start: () => void; restart: (account: AccountSnapshot) => void }>(undefined);
  const checkConnection = useCallback(() => automaticChecks.current?.start(), []);
  const computerCommand = useCallback(async (action: 'computer' | 'hosted' | 'scan' | 'refresh' | 'refresh-internet' | 'disconnect') => {
    const request = ++accountRequest.current;
    const started = Date.now();
    setAccountBusy(true);
    if (action === 'refresh') { clearTimeout(checkEnd.current); setManualCheck(true); }
    try {
      const next = await Core.computerCommand(action);
      if (mounted.current && request === accountRequest.current) setAccount(next);
      return next;
    } finally {
      setAccountBusy(false);
      // A check on the local network ends in milliseconds. Show one full pass of
      // the light, so that the tap has a visible answer and the label does not flash.
      if (action === 'refresh') checkEnd.current = setTimeout(() => { if (mounted.current) setManualCheck(false); },
        Math.max(0, motion.sweep - (Date.now() - started)));
      const latest = await refreshAccount();
      if (action === 'refresh') automaticChecks.current?.restart(latest);
      const snapshot = await Core.getSnapshot();
      if (mounted.current) setState(snapshot);
    }
  }, [refreshAccount]);
  // Connect when the app opens or becomes active, and keep looking for an offline
  // computer while it stays open. Server refresh has its own one-minute gate.
  useEffect(() => {
    let live = true;
    let pending = false;
    let offlineChecks = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const schedule = (latest?: AccountSnapshot) => {
      if (!live) return;
      const offline = latest?.computer?.paired === true && latest.computer.status === 'offline';
      offlineChecks = offline ? offlineChecks + 1 : 0;
      clearTimeout(timer);
      timer = setTimeout(() => void sync(), connectionCheckDelay(offlineChecks));
    };
    const sync = async () => {
      if (pending || AppState.currentState !== 'active') return;
      clearTimeout(timer);
      pending = true;
      setAutomaticCheck(true);
      const request = ++accountRequest.current;
      let next: AccountSnapshot | undefined;
      try {
        next = await Core.accountCommand('auto', '');
        // A local read during the check is newer than this request, but it can
        // hold the state from before the result. Read the state again.
        if (live && request === accountRequest.current) setAccount(next);
        else if (live) await refreshAccount();
      }
      catch { /* Keep cached data during temporary offline periods. */ }
      finally {
        pending = false;
        if (live) setAutomaticCheck(false);
        schedule(next);
      }
    };
    const start = () => { offlineChecks = 0; void sync(); };
    automaticChecks.current = { start, restart: latest => { offlineChecks = 0; schedule(latest); } };
    start();
    const listener = AppState.addEventListener('change', value => { if (value === 'active') start(); });
    return () => { live = false; automaticChecks.current = undefined; clearTimeout(timer); listener.remove(); };
  }, [refreshAccount]);
  const [activating, setActivating] = useState(false);
  const [keyboardEntry, setKeyboardEntry] = useState(false);
  const [keyboardToken, setKeyboardToken] = useState<string | undefined>();
  const request = useRef<Promise<void> | null>(null);
  const refresh = useCallback(async () => {
    const next = await Core.getSnapshot();
    if (mounted.current) setState(next);
    return next;
  }, []);
  const activate = useCallback((token?: string) => {
    if (request.current) return request.current;
    setActivating(true);
    request.current = activateMicrophone(Core, token).then((next) => {
      if (mounted.current) setState(next);
    }).catch(async (error: unknown) => {
      // Show the native failure in the page and keyboard as well as the alert.
      await refresh().catch(() => undefined);
      throw error;
    }).finally(() => {
      request.current = null;
      if (mounted.current) setActivating(false);
    });
    return request.current;
  }, [refresh]);
  useEffect(() => {
    let active = true;
    const request = ++accountRequest.current;
    void Core.getAccount().then(value => { if (active && request === accountRequest.current) setAccount(value); }).catch(report);
    return () => { active = false; };
  }, [state.libraryRevision, state.configured]);
  useEffect(() => {
    mounted.current = true;
    let pending = false;
    let reported = false;
    const poll = async () => {
      if (pending || AppState.currentState !== 'active') return;
      pending = true;
      try { await refresh(); reported = false; }
      catch (error) { if (!reported && mounted.current) { reported = true; report(error); } }
      finally { pending = false; }
    };
    void poll();
    const timer = setInterval(() => void poll(), 250);
    const listener = AppState.addEventListener('change', (value) => {
      if (value === 'active') void poll();
      if (value === 'background') { setKeyboardEntry(false); setKeyboardToken(undefined); }
    });
    return () => { mounted.current = false; clearInterval(timer); listener.remove(); };
  }, [refresh]);
  // Routine checks of a connected computer stay silent.
  const connecting = manualCheck || (automaticCheck && account?.computer?.paired === true && account.computer.status === 'offline');
  return { state, refresh, connecting, checkConnection, activate, activating, keyboardEntry, setKeyboardEntry, keyboardToken, setKeyboardToken,
    account, accountBusy, refreshAccount, accountCommand, computerCommand,
    onboardingRequired, setupError, refreshOnboarding, markOnboardingPresented, dismissOnboarding, completeOnboarding };
}
const Context = createContext<ReturnType<typeof useClarifyState> | null>(null);
export function ClarifyProvider({ children }: { children: ReactNode }) {
  return <Context value={useClarifyState()}>{children}</Context>;
}
export function useClarify() {
  const value = useContext(Context);
  if (!value) throw new Error('ClarifyProvider ausente.');
  return value;
}
