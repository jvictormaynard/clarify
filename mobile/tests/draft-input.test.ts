// @ts-nocheck -- Inert JSX checks draft and command ownership; native typing stays in XCTest.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { test } from 'node:test';
import ts from 'typescript';
import * as guide from '../src/quick-start.ts';
import * as activation from '../src/state/activation.ts';
import * as processing from '../src/processing.ts';

function fixture(file, modules = {}, globals = {}) {
  const source = fs.readFileSync(new URL(`../src/components/${file}.tsx`, import.meta.url), 'utf8');
  const code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
  } }).outputText;
  const slots = [], refs = [], effects = [];
  let stateIndex = 0, refIndex = 0, effectIndex = 0;
  const jsx = (type, props) => ({ type, props: props ?? {} });
  const exports = {};
  vm.runInNewContext(code, { AbortController, fetch: async () => ({ ok: false }), ...globals, exports, require(name) {
    if (name in modules) return modules[name];
    if (name === 'react/jsx-runtime') return { jsx, jsxs: jsx, Fragment: 'Fragment' };
    if (name === 'react') return {
      useState(initial) {
        const i = stateIndex++;
        if (!(i in slots)) slots[i] = typeof initial === 'function' ? initial() : initial;
        return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value; }];
      },
      useRef(initial) { return refs[refIndex++] ??= { current: initial }; },
      useEffect(effect, [dependency]) {
        const i = effectIndex++;
        if (effects[i]?.dependency === dependency) return;
        effects[i]?.cleanup?.();
        effects[i] = { dependency, cleanup: effect() };
      },
    };
    if (name === 'react-native') return { TextInput: 'TextInput', Text: 'Text', View: 'View' };
    if (name === '../i18n') return { t: text => text };
    if (name === '../state/activation') return activation;
    if (name === './ui') return { Button: 'Button', TextButton: 'TextButton', StepContent: 'StepContent', Title: 'Title', ui: {}, space: { xxs: 4, xs: 8, sm: 12 }, usePalette: () => ({}) };
    if (name === 'expo-symbols') return { SymbolView: 'SymbolView' };
    if (name === './onboarding-ui') return { OnboardingTitle: 'Title', OnboardingHeader: 'Header', KeyboardSetupIllustration: 'Illustration', PrivacyNote: 'PrivacyNote', onboardingStyles: {} };
    if (name === './draft-text-input') return { DraftTextInput: 'DraftTextInput' };
    if (name === './account-endpoint-recovery') return { AccountEndpointRecovery: 'AccountEndpointRecovery' };
    throw new Error(`Unexpected fixture dependency: ${name}`);
  } });
  return (name, props) => { stateIndex = 0; refIndex = 0; effectIndex = 0; return exports[name](props); };
}

function find(tree, id) {
  if (Array.isArray(tree)) return tree.map(node => find(node, id)).find(Boolean);
  if (!tree || typeof tree !== 'object') return undefined;
  return tree.props?.testID === id ? tree : find(tree.props?.children, id);
}

// This adapter models TextInput's documented defaultValue/clear contract.
// It does not simulate UIKit event delivery or prove the native regression fixed.
function nativeField() {
  let mounted = false, props;
  const field = { text: '', focused: true, clears: 0,
    clear() { this.text = ''; this.clears++; },
    type(text) { this.text = text; props.onChangeText?.(text); },
  };
  return { field, render(element) {
    props = element.props;
    if (!mounted) { field.text = props.defaultValue ?? ''; mounted = true; }
    if (typeof props.value === 'string') field.text = props.value;
    if (props.ref) props.ref.current = field;
    return props;
  } };
}

test('a complete native burst survives delayed draft and snapshot renders', () => {
  const render = fixture('draft-text-input'), native = nativeField(), changes = [];
  const props = { initialValue: 'saved', testID: 'input', keyboardType: 'email-address', onChangeText: value => changes.push(value) };
  native.render(render('DraftTextInput', props));
  assert.equal(native.field.text, 'saved');
  native.field.type('clarify-e2e@example.test');
  const updated = native.render(render('DraftTextInput', { ...props, initialValue: 'cl', editable: false }));
  assert.equal(native.field.text, 'clarify-e2e@example.test');
  assert.deepEqual(changes, ['clarify-e2e@example.test']);
  assert.equal(native.field.focused, true);
  assert.equal(updated.testID, 'input');
  assert.equal(updated.keyboardType, 'email-address');
  assert.equal(updated.editable, false);
});

test('new mounts seed a selected draft and explicit clear keeps the same field', () => {
  const inputRef = { current: null }, native = nativeField(), render = fixture('draft-text-input');
  native.render(render('DraftTextInput', { initialValue: 'selected entry', inputRef }));
  assert.equal(native.field.text, 'selected entry');
  inputRef.current.clear();
  native.render(render('DraftTextInput', { initialValue: 'delayed old entry', inputRef }));
  assert.equal(native.field.text, '');
  assert.equal(native.field.clears, 1);
  assert.equal(native.field.focused, true);
  const reopened = nativeField(), remount = fixture('draft-text-input');
  reopened.render(remount('DraftTextInput', { initialValue: 'another selected entry' }));
  assert.equal(reopened.field.text, 'another selected entry');
});

test('code confirmation submits the complete draft once and clears native and JS state', () => {
  const calls = [], native = nativeField();
  const render = fixture('account-sign-in', { '../state/clarify': { report: error => { throw error; } } });
  const props = { account: { pending: 'login', email: 'clarify-e2e@example.test' }, busy: false,
    command: async (...args) => { calls.push(args); } };
  const tree = () => render('AccountSignIn', props);
  find(tree(), 'account.code').props.inputRef.current = native.field;
  find(tree(), 'account.code').props.onChangeText('123456');
  find(tree(), 'account.verifyCode').props.onPress();
  assert.deepEqual(calls, [['confirm', '123456']]);
  assert.equal(native.field.clears, 1);
  assert.equal(find(tree(), 'account.verifyCode').props.disabled, true);
  find(tree(), 'account.code').props.onChangeText('654321');
  find(tree(), 'account.verifyCode').props.onPress();
  assert.deepEqual(calls, [['confirm', '123456'], ['confirm', '654321']]);
  assert.equal(native.field.clears, 2);
});

test('email draft survives account snapshots and returning from code entry', () => {
  const calls = [];
  const render = fixture('account-sign-in', { '../state/clarify': { report: error => { throw error; } } });
  const props = { account: { pending: '', email: 'saved@example.test', endpoint: 'https://fixture.invalid' }, busy: false,
    command: async (...args) => { calls.push(args); } };
  const tree = () => render('AccountSignIn', props);
  find(tree(), 'account.email').props.onChangeText('complete@example.test');
  props.account = { ...props.account };
  find(tree(), 'account.requestCode').props.onPress();
  assert.deepEqual(calls, [['login', 'complete@example.test']]);
  props.account = { ...props.account, pending: 'login' }; tree();
  props.account = { ...props.account, pending: '' };
  assert.equal(find(tree(), 'account.email').props.initialValue, 'complete@example.test');
});

test('going back discards a partial code before the next request', () => {
  const calls = [];
  const render = fixture('account-sign-in', { '../state/clarify': { report: error => { throw error; } } });
  const props = { account: { pending: 'login', email: 'first@example.test', endpoint: 'https://fixture.invalid' }, busy: false,
    command: async (...args) => { calls.push(args); } };
  const tree = () => render('AccountSignIn', props);
  find(tree(), 'account.code').props.onChangeText('1234');
  find(tree(), 'account.backToEmail').props.onPress();
  props.account.pending = '';
  find(tree(), 'account.email').props.onChangeText('next@example.test');
  find(tree(), 'account.requestCode').props.onPress();
  props.account.pending = 'login';
  assert.equal(find(tree(), 'account.code').props.initialValue, '');
  assert.equal(find(tree(), 'account.verifyCode').props.disabled, true);
  find(tree(), 'account.verifyCode').props.onPress();
  assert.deepEqual(calls, [['logout', ''], ['login', 'next@example.test']]);
});

function firstRun() {
  const calls = [], errors = [];
  const computer = { paired: false, ready: false, status: 'unpaired' };
  const context = {
    state: { sessionActive: false }, account: { mode: 'computer', computer, signedIn: false },
    computerCommand: async action => calls.push(action),
    activate: async () => calls.push('activate'),
    dismissOnboarding: async () => calls.push('dismiss'),
    completeOnboarding: async () => calls.push('complete'),
  };
  const render = fixture('../app/onboarding', {
    'react-native-safe-area-context': { SafeAreaView: 'SafeAreaView' },
    '../components/ui': { usePalette: () => ({}), ui: {}, space: {}, Button: 'Button', TextButton: 'TextButton' },
    '../components/onboarding-ui': { onboardingStyles: {} },
    '../components/onboarding-demo': {}, '../components/quick-start-guide': {}, '../components/computer-connection': {},
    '../processing': processing,
    '../state/clarify': { useClarify: () => context, isBusy: () => false, report: error => errors.push(error) },
  });
  const field = id => find(render('default'), id);
  field('onboarding.continue').props.onPress();
  return { calls, computer, context, errors, field };
}

test('first run waits for dictation readiness and offers a direct path without keyboard setup', async () => {
  const { calls, computer, field } = firstRun();
  assert.deepEqual(calls, [], 'welcome does not reset the existing computer or activate the microphone');
  Object.assign(computer, { paired: true, ready: true, status: 'offline' });
  assert.equal(field('onboarding.dictate'), undefined);
  Object.assign(computer, { status: 'ready', ready: false });
  assert.equal(field('onboarding.dictate'), undefined, 'text actions alone cannot enable dictation');
  computer.ready = true;
  assert.ok(field('onboarding.keyboardSetup'));
  field('onboarding.dictate').props.onPress();
  await new Promise(setImmediate);
  assert.deepEqual(calls, ['activate', 'dismiss'], 'no recording or keyboard practice confirmation');
});

test('microphone denial keeps the first run open for retry or dismissal', async () => {
  const { calls, computer, context, errors, field } = firstRun();
  Object.assign(computer, { paired: true, ready: true, status: 'ready' });
  context.activate = async () => { throw new Error('computer offline'); };
  field('onboarding.dictate').props.onPress();
  await new Promise(setImmediate);
  assert.equal(field('onboarding.microphoneSettings'), undefined);
  context.activate = async () => { throw new activation.MicrophonePermissionDeniedError('denied'); };
  field('onboarding.dictate').props.onPress();
  await new Promise(setImmediate);
  assert.equal(errors.length, 2);
  assert.deepEqual(calls, []);
  assert.ok(field('onboarding.microphoneSettings'));
  field('onboarding.skip').props.onBack();
  await new Promise(setImmediate);
  assert.deepEqual(calls, ['dismiss']);
});

test('sign-in shows only providers advertised by the current account server', async () => {
  const requests = [], calls = [];
  const render = fixture('account-sign-in', { '../state/clarify': { report: error => { throw error; } } }, {
    URL, AbortController,
    fetch: (url, options) => new Promise(resolve => { requests.push({ url, options, resolve }); }),
  });
  const props = { account: { pending: '', email: '', endpoint: 'https://account.example.test' }, busy: false,
    command: async (...args) => { calls.push(args); } };
  const tree = () => render('AccountSignIn', props);
  const respond = async (request, ids) => {
    const providers = ids.map(id => ({ id, flows: [id === 'microsoft' ? 'provider_token' : 'provider_redirect'] }));
    request.resolve({ ok: true, json: async () => ({ data: { socialaccount: { providers } } }) });
    await new Promise(setImmediate);
  };
  assert.equal(find(tree(), 'account.social.google'), undefined);
  assert.ok(find(tree(), 'account.email'));
  assert.equal(requests[0].url, 'https://account.example.test/_allauth/app/v1/config');
  await respond(requests[0], ['google', 'microsoft', 'unknown']);
  assert.equal(find(tree(), 'account.social.microsoft'), undefined);
  assert.equal(find(tree(), 'account.social.github'), undefined);
  find(tree(), 'account.social.google').props.onPress();
  assert.deepEqual(calls, [['social', 'google']]);
  await new Promise(setImmediate);

  props.account = { ...props.account, endpoint: 'https://other.example.test' };
  assert.equal(find(tree(), 'account.social.google'), undefined);
  assert.equal(requests[0].options.signal.aborted, true);
  props.account = { ...props.account, endpoint: 'https://third.example.test' };
  tree();
  await respond(requests[1], ['github']);
  assert.equal(find(tree(), 'account.social.github'), undefined);
  await respond(requests[2], ['github']);
  assert.ok(find(tree(), 'account.social.github'));

  props.account = { ...props.account, endpoint: 'https://offline.example.test' };
  assert.equal(find(tree(), 'account.social.github'), undefined);
  requests[3].resolve({ ok: false });
  await new Promise(setImmediate);
  find(tree(), 'account.email').props.onChangeText('user@example.test');
  find(tree(), 'account.requestCode').props.onPress();
  assert.deepEqual(calls.at(-1), ['login', 'user@example.test']);
});

test('only a denied microphone request in this guide step offers Settings', async () => {
  const state = { sessionActive: false, message: 'previous error' }, errors = [];
  let failure = new Error('microphone busy');
  let opened = 0;
  const render = fixture('quick-start-guide', {
    '../quick-start': guide,
    '../state/clarify': { isBusy: () => false, report: error => errors.push(error),
      useClarify: () => ({ state, activate: async () => { throw failure; } }) },
    'react-native': { Text: 'Text', View: 'View', Keyboard: { dismiss() {} }, Linking: { openSettings: async () => { opened++; } } },
  });
  const field = id => find(render('QuickStartGuide', { onFinish() {} }), id);
  field('onboarding.continue').props.onPress();
  assert.equal(field('onboarding.microphoneSettings'), undefined);
  assert.doesNotMatch(JSON.stringify(render('QuickStartGuide', { onFinish() {} })), /Microfone desativado/);
  state.message = '';
  field('onboarding.activateMicrophone').props.onPress();
  await new Promise(setImmediate);
  assert.equal(errors.length, 1);
  assert.equal(field('onboarding.microphoneSettings'), undefined);
  failure = new activation.MicrophonePermissionDeniedError('denied');
  field('onboarding.activateMicrophone').props.onPress();
  await new Promise(setImmediate);
  assert.equal(errors.length, 2);
  assert.equal(opened, 0);
  field('onboarding.microphoneSettings').props.onPress();
  assert.equal(opened, 1);
  field('onboarding.back').props.onBack();
  field('onboarding.continue').props.onPress();
  assert.equal(field('onboarding.microphoneSettings'), undefined);
  state.sessionActive = true;
  assert.equal(field('onboarding.microphoneSettings'), undefined);
  assert.ok(field('onboarding.continue'));
});

function practiceFixture(onFinish) {
  const errors = [], native = nativeField();
  const render = fixture('quick-start-guide', {
    '../quick-start': guide,
    '../state/clarify': { isBusy: () => false, report: error => errors.push(error), useClarify: () => ({ state: { sessionActive: true } }) },
    'react-native': { Text: 'Text', View: 'View', Keyboard: { dismiss() {} } },
  });
  const tree = () => render('QuickStartGuide', { onFinish });
  find(tree(), 'onboarding.continue').props.onPress();
  find(tree(), 'onboarding.continue').props.onPress();
  find(tree(), 'onboarding.practiceInput').props.inputRef.current = native.field;
  find(tree(), 'onboarding.practiceInput').props.onChangeText('complete practice');
  native.field.text = 'complete practice';
  return { tree, native, errors };
}

test('practice keeps the instruction out of the dictated sentence', () => {
  const { tree } = practiceFixture(() => {});
  const input = find(tree(), 'onboarding.practiceInput');
  input.props.onChangeText('');
  assert.equal(find(tree(), 'onboarding.practiceInput').props.placeholder, 'Sexta às 14h funciona para você?');
  assert.equal(find(tree(), 'onboarding.continue').props.disabled, true);
});

test('failed guide completion retains the draft and back clears it deliberately', async () => {
  const f = practiceFixture(async () => { throw new Error('fixture completion failure'); });
  find(f.tree(), 'onboarding.continue').props.onPress();
  await new Promise(setImmediate);
  assert.equal(f.errors.length, 1);
  assert.equal(f.native.field.text, 'complete practice');
  assert.equal(f.native.field.clears, 0);
  assert.equal(find(f.tree(), 'onboarding.continue').props.disabled, false);
  find(f.tree(), 'onboarding.back').props.onBack();
  assert.equal(f.native.field.clears, 1);
  find(f.tree(), 'onboarding.continue').props.onPress();
  assert.equal(find(f.tree(), 'onboarding.practiceInput').props.initialValue, '');
});

test('successful guide completion clears only after the completion callback resolves', async () => {
  let complete;
  const f = practiceFixture(() => new Promise(resolve => { complete = resolve; }));
  find(f.tree(), 'onboarding.continue').props.onPress();
  assert.equal(f.native.field.clears, 0);
  assert.equal(find(f.tree(), 'onboarding.continue').props.loading, true);
  complete(); await new Promise(setImmediate);
  assert.equal(f.native.field.clears, 1);
  assert.equal(find(f.tree(), 'onboarding.practiceInput').props.initialValue, '');
});
