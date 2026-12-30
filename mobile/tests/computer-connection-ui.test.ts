// @ts-nocheck -- Inert JSX fixture exercises the shipped UI and command boundary.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
const source = fs.readFileSync(new URL('../src/components/computer-connection.tsx', import.meta.url), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: {
  module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
} }).outputText;

function fixture(remoteStatus, { paired = true, signedIn = true, status = 'ready', busy = false, computerBusy = busy, connecting = false, failure, endpoint = 'https://fixture.invalid', onboardingRequired = false } = {}) {
  const commands = [];
  const announced = [], reported = [];
  const alerts = [];
  const account = { signedIn, endpoint, busy: false, mode: 'computer', computer: {
    paired, computerName: 'Fixture PC', status, remoteStatus, ready: status === 'ready', busy: computerBusy,
  } };
  const jsx = (type, props) => ({ type, props: props ?? {} });
  const states = [];
  let hook = 0;
  const exports = {};
  const sandbox = { exports, module: { exports }, require(name) {
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx, Fragment: 'Fragment' };
    if (name === 'react') return { useState: initial => {
      const index = hook++;
      if (!(index in states)) states[index] = initial;
      return [states[index], value => { states[index] = value; }];
    } };
    if (name === './account-card') return { AccountCard: 'AccountCard' };
    if (name === 'react-native') return { Text: 'Text', View: 'View', ActivityIndicator: 'ActivityIndicator',
      AccessibilityInfo: { announceForAccessibility: text => announced.push(text) },
      Alert: { alert: (...args) => alerts.push(args) } };
    if (name === './ui') return { Button: 'Button', TextButton: 'TextButton', Card: 'Card', ActionRow: 'ActionRow', Group: 'Group',
      IconButton: 'IconButton', IconTile: 'IconTile', NativeSheet: 'NativeSheet', Notice: 'Notice', PressableScale: 'PressableScale', Section: 'Section', StatusPill: 'StatusPill', Steps: 'Steps',
      radius: { round: 999 }, space: { xxs: 4, xs: 8, sm: 12, md: 16, lg: 20, xl: 24 }, type: { title: {}, label: {} },
      ui: { section: {}, body: { fontSize: 16 }, small: { fontSize: 13 } }, usePalette: () => ({ text: '#fff', muted: '#aaa' }) };
    if (name === 'expo-router') return { router: { push(path) { commands.push(['push', path]); } } };
    if (name === './connection-line') return { ConnectionLine: 'ConnectionLine' };
    if (name === '../i18n') return { t: text => text };
    if (name === '../state/clarify') return { useClarify: () => ({ account, accountBusy: busy, connecting, onboardingRequired,
      accountCommand: async (...args) => { commands.push(['account', ...args]); },
      computerCommand: async (...args) => { commands.push(['computer', ...args]); if (failure) throw failure; return account; },
    }), report(error) { reported.push(error); } };
    if (name === '../errors') return { errorMessage: error => error.message };
    if (name === '../processing') return { computerStatus: value => value };
    throw new Error(`Unexpected import: ${name}`);
  } };
  vm.runInNewContext(code, sandbox);
  const nodes = [];
  function walk(node) {
    if (Array.isArray(node)) node.forEach(walk);
    else if (node && typeof node === 'object') {
      if (typeof node.type === 'function') { walk(node.type(node.props)); return; }
      nodes.push(node); walk(node.props?.children);
    }
  }
  const render = () => { hook = 0; nodes.length = 0; walk(exports.ComputerConnectionCard()); };
  render();
  return { nodes, account, render, commands, alerts, announced, reported, find: id => nodes.find(n => n.props?.testID === id) };
}

test('pairing keeps permissions and privacy in help without opening the scanner or sign-in', () => {
  const f = fixture('unavailable', { paired: false, signedIn: false });
  const text = key => f.nodes.some(n => n.props?.children === key);
  assert.equal(text('setup_mobile_privacy'), false);
  assert.ok(text('setup_pairing_wifi'));
  f.find('computer.pairHelp').props.onPress();
  f.render();
  assert.ok(text('setup_mobile_privacy'));
  assert.ok(text('setup_pairing_help'));
  assert.equal(f.nodes.some(n => n.type === 'AccountCard'), false);
  f.nodes.find(n => n.type === 'NativeSheet').props.onClose();
  f.render();
  assert.equal(text('setup_mobile_privacy'), false);
  assert.ok(f.find('computer.scan').props.primary);
  assert.deepEqual(f.commands, []);
});

test('first connection keeps QR primary and does not load an account form until requested', () => {
  const f = fixture('unavailable', { paired: false, status: 'unpaired', signedIn: false });
  assert.ok(f.find('computer.scan')?.props.primary);
  assert.equal(f.find('computer.sign-in'), undefined);
  assert.equal(f.find('computer.authorize-remote'), undefined);
  assert.equal(f.find('computer.remote-status'), undefined);
  assert.equal(f.nodes.some(n => n.type === 'AccountCard'), false);
  f.find('computer.pairSignIn').props.onPress();
  f.render();
  assert.ok(f.nodes.some(n => n.type === 'AccountCard'));
  f.account.signedIn = true;
  f.render();
  assert.equal(f.nodes.some(n => n.type === 'AccountCard'), false);
  assert.ok(f.find('computer.scan').props.primary);
  f.find('computer.pairAccount').props.onPress();
  f.render();
  assert.ok(f.nodes.some(n => n.type === 'AccountCard'), 'can correct the account before scanning');
  assert.deepEqual(f.commands, [], 'signing in does not start the camera or grant pairing');
  const local = fixture('unavailable', { paired: false, signedIn: false, endpoint: '' });
  assert.equal(local.find('computer.pairSignIn'), undefined);
  assert.equal(local.find('computer.scan').props.disabled, false);
});

test('paired while offline can sign in before onboarding releases the Account route', () => {
  const f = fixture('webrtc_account_required', { signedIn: false, status: 'offline', onboardingRequired: true });
  f.find('computer.pairSignIn').props.onPress();
  f.render();
  assert.ok(f.nodes.some(n => n.type === 'AccountCard'));
  assert.deepEqual(f.commands, []);
});

test('a failed internet check is not a promise of access on every network', async () => {
  const f = fixture('webrtc_failed', { status: 'offline' });
  assert.notEqual(f.find('computer.reach').props.children, 'Funciona em qualquer rede.');
  assert.equal(f.nodes.filter(n => n.props?.testID === 'computer.refresh').length, 1);
  await f.find('computer.refresh').props.onPress();
  assert.deepEqual(f.commands, [['computer', 'refresh']]);
});

test('a computer with text actions alone tells the user how to enable dictation', () => {
  const f = fixture('registered');
  f.account.computer.ready = false;
  f.render();
  assert.ok(f.find('computer.dictationSetup'));
  assert.ok(f.find('computer.refresh'));
  assert.equal(f.find('computer.scan'), undefined);
});

test('one connection: a working internet path shows no setup section and no Wi-Fi mode', () => {
  for (const remote of ['connected', 'registered', 'webrtc_ready']) {
    const f = fixture(remote);
    assert.equal(f.find('computer.reach').props.children, 'Funciona em qualquer rede.');
    assert.equal(f.find('computer.remote-status'), undefined);
    assert.equal(f.find('computer.remote-recover'), undefined);
    assert.equal(f.find('computer.authorize-remote'), undefined);
    assert.equal(f.find('computer.scan'), undefined);
    assert.equal(f.find('computer.sign-in'), undefined);
  }
});

test('without the account the phone works on Wi-Fi and offers sign-in as the one next step', async () => {
  const signedOut = fixture('webrtc_account_required', { signedIn: false });
  assert.equal(signedOut.find('computer.reach').props.children, 'Funciona só na mesma rede Wi-Fi.');
  assert.match(signedOut.find('computer.remote-status').props.children, /mesma conta Clarify do computador/);
  await signedOut.find('computer.sign-in').props.onPress();
  assert.deepEqual(signedOut.commands, [['push', '/account']]);
  // The computer has no internet key yet: sign in there; the iPhone receives it.
  const computerSignedOut = fixture('webrtc_pairing_required');
  assert.match(computerSignedOut.find('computer.remote-status').props.children, /No computador, entre/);
  assert.equal(computerSignedOut.find('computer.scan'), undefined);
  assert.equal(computerSignedOut.find('computer.sign-in'), undefined);
  const bothSignedOut = fixture('webrtc_pairing_required', { signedIn: false });
  assert.ok(bothSignedOut.find('computer.sign-in')?.props.primary);
  assert.match(bothSignedOut.find('computer.remote-status').props.children, /aqui e no computador/);
});

test('older computers keep their explicit recovery actions', async () => {
  const renew = fixture('account_required');
  assert.ok(renew.find('computer.reauthenticate')?.props.primary);
  await renew.find('computer.reauthenticate').props.onPress();
  assert.deepEqual(renew.commands, [['account', 'logout']]);
  assert.equal(fixture('account_required', { status: 'offline' }).find('computer.reauthenticate'), undefined);
  const authorize = fixture('authorization_required');
  assert.ok(authorize.find('computer.authorize-remote')?.props.primary);
  assert.equal(fixture('authorization_required', { status: 'offline' }).find('computer.authorize-remote'), undefined);
  const uncertain = fixture('failed');
  await uncertain.find('computer.remote-recover').props.onPress();
  assert.deepEqual(uncertain.commands, [['computer', 'refresh']]);
  const pending = fixture('registering', { busy: true });
  assert.equal(pending.find('computer.remote-status'), undefined);
  assert.equal(pending.find('computer.reach').props.children, 'Ativando o acesso em qualquer rede…');
  const old = fixture('webrtc_unconfigured', { signedIn: false });
  assert.match(old.find('computer.remote-status').props.children, /Atualize o Clarify/);
  assert.equal(old.find('computer.sign-in'), undefined);
});

test('disconnect is its own destructive row and requires a separate confirmation', async () => {
  const f = fixture('registered');
  assert.ok(f.find('computer.replace'));
  assert.equal(f.find('computer.disconnect').props.destructive, true);
  f.find('computer.disconnect').props.onPress();
  assert.deepEqual(f.commands, []);
  const choices = f.alerts[0][2];
  assert.equal(choices[0].style, 'cancel');
  assert.equal(choices[0].onPress, undefined);
  assert.equal(choices[1].style, 'destructive');
  await choices[1].onPress();
  assert.deepEqual(f.commands, [['computer', 'disconnect']]);
});

test('a paired offline computer keeps read-only recovery and explicit connection management', async () => {
  const f = fixture('registered', { status: 'offline' });
  assert.equal(f.find('computer.replace').props.disabled, false);
  assert.equal(f.find('computer.disconnect').props.disabled, false);
  assert.equal(f.find('computer.authorize-remote'), undefined);
  await f.find('computer.refresh').props.onPress();
  assert.deepEqual(f.commands, [['computer', 'refresh']]);
});

test('a check shows its result in the card and never opens an alert', async () => {
  for (const [status, failure] of [['offline', new Error('unreachable')], ['ready', undefined]]) {
    const f = fixture('registered', { status, failure });
    await f.find('computer.refresh').props.onPress();
    assert.deepEqual(f.commands, [['computer', 'refresh']]);
    assert.deepEqual([f.alerts, f.reported], [[], []]);
    assert.deepEqual(f.announced, [failure ? 'unreachable' : status], 'VoiceOver reads the result that the card shows');
  }
});

test('the card shows that it is connecting, and its text has one size', () => {
  const f = fixture('registered', { status: 'offline', connecting: true });
  const line = f.nodes.find(n => n.type === 'ConnectionLine').props;
  assert.deepEqual([line.connecting, line.connected], [true, false]);
  assert.equal(f.nodes.find(n => n.type === 'StatusPill').props.label, 'Conectando…');
  assert.equal(f.find('computer.refresh').props.loading, true);
  const size = id => Object.assign({}, ...f.find(id).props.style).fontSize;
  assert.equal(size('computer.reach'), size('computer.status'));
  const idle = fixture('registered').nodes.find(n => n.type === 'ConnectionLine').props;
  assert.deepEqual([idle.connecting, idle.connected], [false, true]);
});

test("the app's own check does not lock the other connection actions", () => {
  const automatic = fixture('webrtc_pairing_required', { status: 'offline', signedIn: false, connecting: true, computerBusy: true });
  for (const id of ['computer.replace', 'computer.disconnect', 'computer.sign-in']) assert.equal(automatic.find(id).props.disabled, false, id);
  assert.equal(fixture('registered', { computerBusy: true }).find('computer.replace').props.disabled, true);
});
