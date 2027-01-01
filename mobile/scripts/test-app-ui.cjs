// Run the actual containing-app UI against an isolated local account service.
// The signed project and production endpoint are never modified.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const { spawn, spawnSync } = require('node:child_process');
const readline = require('node:readline');
const { lockSimulator } = require('./simulator-lock.cjs');
const { matchesIOSRuntime } = require('./simulator-runtime.cjs');

function appUIProfiles(env = process.env) {
  const compactOnly = env.CLARIFY_APP_UI_COMPACT_ONLY === 'true';
  const selected = env.CLARIFY_APP_UI_PROFILE ?? (compactOnly ? 'compact' : 'all');
  if (!['all', 'regular', 'compact'].includes(selected) || (compactOnly && selected !== 'compact')) {
    throw new Error('Select all, regular, or compact app UI profiles without conflicting selectors.');
  }
  return selected === 'all' ? ['regular', 'compact'] : [selected];
}

// A successful xcodebuild with a stale selector can execute zero tests.
function requirePassedTest(lines, method) {
  const name = `ClarifyAppFlowTests.AppFlowUITests ${method}`;
  const events = lines.map(line => line.match(/^Test Case '-\[([^\]]+)\]' (started|passed|failed)\b/));
  if (events.length !== 2 || events.some(event => !event || event[1] !== name)
      || events[0][2] !== 'started' || events[1][2] !== 'passed') {
    throw new Error(`Expected exactly one passing App UI test: ${method}. Observed: ${lines.join('\n')}`);
  }
}

const nativeMethods = ['testInitialNativeRestoration', 'testNativeAcknowledgementPreservesNewerText', 'testDeclarativeTextAndStyleUpdates', 'testStaleStateSelectionAndExplicitClear'];
function requirePassedNativeTests(lines) {
  const names = nativeMethods.map(method => `ClarifyTextInputTests ${method}`);
  const events = lines.map(line => line.match(/^Test Case '-\[([^\]]+)\]' (started|passed|failed)\b/));
  if (events.length !== names.length * 2 || events.some(event => !event || !names.includes(event[1]) || event[2] === 'failed')
      || names.some(name => events.filter(event => event[1] === name && event[2] === 'started').length !== 1
        || events.filter(event => event[1] === name && event[2] === 'passed').length !== 1)) {
    throw new Error(`Expected every native text state regression to pass exactly once. Observed: ${lines.join('\n')}`);
  }
}

function compilationCache(env = process.env) {
  const value = env.CLARIFY_IOS_COMPILATION_CACHE;
  if (!value) return undefined;
  if (!path.isAbsolute(value)) throw new Error('CLARIFY_IOS_COMPILATION_CACHE must be an absolute path.');
  return path.resolve(value);
}

function bootSimulator(simulator) {
  // The build needs the simulator only as a destination, so both can run together.
  return new Promise((resolve, reject) => {
    const child = spawn('xcrun', ['simctl', 'bootstatus', simulator, '-b'], { stdio: 'inherit' });
    child.once('error', reject);
    child.once('close', code => code === 0 ? resolve() : reject(new Error(`Simulator boot failed (${code}).`)));
  });
}

async function runXcode(args, method) {
  const lines = [];
  await new Promise((resolve, reject) => {
    const child = spawn('xcodebuild', args, { stdio: ['ignore', 'pipe', 'pipe'], env: { ...process.env, RCT_NO_LAUNCH_PACKAGER: '1', EXPO_NO_TELEMETRY: '1' } });
    for (const [stream, destination] of [[child.stdout, process.stdout], [child.stderr, process.stderr]]) {
      stream.pipe(destination, { end: false });
      readline.createInterface({ input: stream }).on('line', line => {
        if (line.startsWith("Test Case '")) lines.push(line);
      });
    }
    child.once('error', reject);
    child.once('close', code => code === 0 ? resolve() : reject(new Error(`App UI xcodebuild failed (${code}).`)));
  });
  if (method === 'native') requirePassedNativeTests(lines);
  else if (method) requirePassedTest(lines, method);
}

async function main() {
  if (process.platform !== 'darwin') throw new Error('App UI acceptance requires macOS and an iPhone simulator.');
  const profiles = appUIProfiles();
  lockSimulator();
  const root = process.cwd();
  const output = path.join(root, 'test-results/app-ui');
  if (fs.existsSync(output) && fs.readdirSync(output).length) throw new Error('App UI output must be empty; preserve the previous run separately.');
  fs.mkdirSync(output, { recursive: true });
  function run(command, args, options = {}) {
    const result = spawnSync(command, args, { stdio: 'inherit', ...options });
    if (result.status !== 0) throw new Error(`${command} failed (${result.status ?? result.error?.message})`);
    return result.stdout;
  }
  const fingerprint = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
  const original = path.join(root, 'ios');
  const preserved = ['Clarify/Info.plist', 'Clarify.xcodeproj/project.pbxproj', 'Pods/Pods.xcodeproj/project.pbxproj', '../modules/clarify-core/ios/ComputerConnection.swift', '../modules/clarify-core/ios/ComputerScanner.swift'].map(name => [name, fingerprint(path.join(original, name))]);
  const cache = compilationCache();
  // Compiled objects contain their source paths. A random name would miss every time.
  const fixture = cache ? path.join(root, '.app-ui-cached') : fs.mkdtempSync(path.join(root, '.app-ui-'));
  if (cache) fs.mkdirSync(fixture); // Fails if another run owns this directory.
  const journalPath = path.join(output, 'requests.jsonl');
  function record(event) {
    const line = JSON.stringify({ at: new Date().toISOString(), ...event });
    fs.appendFileSync(journalPath, `${line}\n`);
    console.log(`APP_UI_HTTP ${line}`);
  }
  const { createAppUIService } = require('../tests/app-ui-service.cjs');
  const service = createAppUIService({ record });
  const { server, requests, unexpected } = service;
  let simulator;
  const results = [];
  const scenarios = [];
  const derivedData = cache ? path.join(path.dirname(cache), 'ClarifyAppUIDerived') : fs.mkdtempSync(path.join(os.tmpdir(), 'clarify-app-ui-derived-'));
  let testRun, buildSeconds;
  let nativeTextInputAcceptance = false;
  let exitCode = 1;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const endpoint = `http://127.0.0.1:${server.address().port}`;
    record({ event: 'listening', endpoint });
    fs.cpSync(original, fixture, { recursive: true, filter: file => !['Pods', 'build'].includes(path.relative(original, file).split(path.sep)[0]) });
    // The copied Pod project resolves generated sources relative to this fixture.
    fs.cpSync(path.join(original, 'build', 'generated'), path.join(fixture, 'build', 'generated'), { recursive: true });
    // The Pod project needs private file references; other installed Pods stay read-only.
    fs.mkdirSync(path.join(fixture, 'Pods'));
    for (const name of fs.readdirSync(path.join(original, 'Pods'))) {
      const source = path.join(original, 'Pods', name), target = path.join(fixture, 'Pods', name);
      if (name === 'Pods.xcodeproj') fs.cpSync(source, target, { recursive: true });
      else fs.symlinkSync(source, target);
    }
    run('python3', ['-c', 'import plistlib,sys; p=sys.argv[1]; d=plistlib.load(open(p,"rb")); d["ClarifyCloudURL"]=sys.argv[2]; d["NSAppTransportSecurity"]={"NSAllowsArbitraryLoads":True}; plistlib.dump(d,open(p,"wb"))', path.join(fixture, 'Clarify/Info.plist'), endpoint]);
    run('ruby', [path.join(root, 'scripts/app-ui-project.rb'), root, fixture, endpoint]);
    const testSource = path.join(fixture, 'ClarifyAppFlowTests.swift');
    fs.writeFileSync(testSource, fs.readFileSync(testSource, 'utf8').replaceAll('__CLARIFY_APP_UI_ENDPOINT__', endpoint));
    const runtimes = JSON.parse(run('xcrun', ['simctl', 'list', 'runtimes', '--json'], { encoding: 'utf8', stdio: 'pipe' })).runtimes;
    const runtime = runtimes.find(item => item.isAvailable && matchesIOSRuntime(item.identifier, process.env.CLARIFY_IOS_RUNTIME));
    const types = JSON.parse(run('xcrun', ['simctl', 'list', 'devicetypes', '--json'], { encoding: 'utf8', stdio: 'pipe' })).devicetypes;
    const regular = types.find(item => item.name === 'iPhone 17 Pro') || types.find(item => item.name.startsWith('iPhone'));
    const compact = types.find(item => item.name === 'iPhone 13 mini') || types.find(item => item.name === 'iPhone SE (3rd generation)');
    if (profiles.includes('compact') && !compact) throw new Error('Compact iPhone simulator is unavailable.');
    for (const scenario of [
      { name: 'AppFlow', profile: 'regular', device: regular, appearance: 'dark', text: 'large', method: 'testFirstPresentationAccountNavigationAndExplicitReplay' },
      { name: 'AppFlow-compact-light', profile: 'compact', device: compact, appearance: 'light', text: 'accessibility-extra-extra-extra-large', method: 'testCompactKeyboardAndActionLayout' },
    ].filter(scenario => profiles.includes(scenario.profile))) {
      const device = scenario.device;
      scenarios.push({ ...scenario, device: device?.name });
      await fetch(endpoint + '/__fixture/control', { method: 'POST', body: JSON.stringify({ catalog: 'ready', revision: 1, release: true, resetLibrary: true }) });
      if (!runtime || !device) throw new Error('Matching iPhone simulator is unavailable.');
      simulator = run('xcrun', ['simctl', 'create', `Clarify App UI ${process.pid}`, device.identifier, runtime.identifier], { encoding: 'utf8', stdio: 'pipe' }).trim();
      const booted = bootSimulator(simulator);
      booted.catch(() => {}); // prepare() reports this failure.
      const prepare = async () => {
        await booted;
        run('xcrun', ['simctl', 'ui', simulator, 'appearance', scenario.appearance]);
        run('xcrun', ['simctl', 'ui', simulator, 'content_size', scenario.text]);
      };
      if (testRun) await prepare();
      const result = path.join(output, scenario.name + '.xcresult');
      results.push({ path: result, name: scenario.name });
      if (!testRun) {
        // Installed simulator apps need base entitlements for the real Keychain.
        // Ad-hoc signing applies to this copied project and needs no certificate.
        const started = Date.now();
        await runXcode(['build-for-testing', '-workspace', path.join(fixture, 'Clarify.xcworkspace'), '-scheme', 'ClarifyAppFlow', '-configuration', 'Release', '-destination', `platform=iOS Simulator,id=${simulator}`, '-derivedDataPath', derivedData, 'CODE_SIGNING_ALLOWED=YES', 'CODE_SIGN_IDENTITY=-', 'CODE_SIGN_INJECT_BASE_ENTITLEMENTS=YES', 'ONLY_ACTIVE_ARCH=YES', 'OTHER_SWIFT_FLAGS=$(inherited) -D CLARIFY_APP_FLOW_TESTING',
          ...(cache ? ['COMPILATION_CACHE_ENABLE_CACHING=YES', 'COMPILATION_CACHE_ENABLE_DIAGNOSTIC_REMARKS=YES', `COMPILATION_CACHE_CAS_PATH=${cache}`] : [])]);
        buildSeconds = (Date.now() - started) / 1000;
        await prepare();
        const products = path.join(derivedData, 'Build/Products');
        const manifests = fs.readdirSync(products).filter(name => name.endsWith('.xctestrun'));
        if (manifests.length !== 1) throw new Error(`Expected one App UI test manifest, found ${manifests.length}.`);
        const manifest = path.join(products, manifests[0]);
        testRun = { path: manifest, sha256: fingerprint(manifest) };
        const nativeResult = path.join(output, 'NativeTextInput.xcresult');
        results.push({ path: nativeResult, name: 'NativeTextInput' });
        await runXcode(['test-without-building', '-xctestrun', testRun.path, '-destination', `platform=iOS Simulator,id=${simulator}`, '-parallel-testing-enabled', 'NO', '-resultBundlePath', nativeResult, '-only-testing:ClarifyTextInputTests'], 'native');
        nativeTextInputAcceptance = true;
      }
      if (fingerprint(testRun.path) !== testRun.sha256) throw new Error('App UI test manifest changed between profiles.');
      const started = Date.now();
      await runXcode(['test-without-building', '-xctestrun', testRun.path, '-destination', `platform=iOS Simulator,id=${simulator}`, '-parallel-testing-enabled', 'NO', '-resultBundlePath', result, `-only-testing:ClarifyAppFlowTests/AppFlowUITests/${scenario.method}`], scenario.method);
      scenarios.at(-1).testSeconds = (Date.now() - started) / 1000;
      const submissions = requests.filter(item => item.route === '/v1/computer/text');
      const expected = scenarios.reduce((count, item) => count + (item.profile === 'regular' ? 2 : 1), 0);
      if (submissions.length !== expected || submissions.some(item => item.status !== 200)
          || new Set(submissions.map(item => item.value.operation_id)).size !== expected) {
        throw new Error('Each explicit action must submit once to the paired computer.');
      }
      run('xcrun', ['simctl', 'shutdown', simulator]);
      run('xcrun', ['simctl', 'delete', simulator]);
      simulator = undefined;
    }
    if (unexpected.length) throw new Error(`Unexpected fixture endpoints: ${JSON.stringify(unexpected)}`);
    if (!requests.some(item => item.route === '/_allauth/app/v1/auth/code/confirm') || !requests.some(item => item.method === 'DELETE')) throw new Error('Account flow did not traverse the real native HTTP client.');
    if (requests.some(item => item.route === '/v1/computer/text' && ['cancel', 'off', 'a\nb\nc'].includes(item.value.text))) throw new Error('Cancelled or deactivated discovery sent a late processing POST.');
    if (requests.some(item => ['/v1/dictionary', '/v1/snippets', '/v1/history/sync'].includes(item.route))) {
      throw new Error('Computer mode accessed account libraries or history.');
    }
    if (requests.filter(item => item.route === '/v1/computer/pair' && item.status === 201).length !== profiles.length) {
      throw new Error('Each isolated simulator must pair through ComputerConnection.');
    }
    exitCode = 0;
  } catch (error) { console.error(error.message); } finally {
    for (const result of results) if (fs.existsSync(result.path)) spawnSync('xcrun', ['xcresulttool', 'export', 'attachments', '--path', result.path, '--output-path', path.join(output, 'captures', result.name)], { stdio: 'inherit' });
    for (const [name, hash] of preserved) if (fingerprint(path.join(original, name)) !== hash) { console.error('Production generated project changed during app UI testing.'); exitCode = 1; }
    fs.writeFileSync(path.join(output, 'summary.json'), JSON.stringify({ exitCode, profiles, nativeTextInputAcceptance, completeAppAcceptance: exitCode === 0 && profiles.length === 2 && nativeTextInputAcceptance, sourceProjectUnchanged: preserved.every(([name, hash]) => fingerprint(path.join(original, name)) === hash), buildSeconds, testRun, requests, unexpected, scenarios }, null, 2));
    service.release();
    await new Promise(resolve => server.close(resolve));
    if (simulator) { spawnSync('xcrun', ['simctl', 'shutdown', simulator]); spawnSync('xcrun', ['simctl', 'delete', simulator]); }
    if (path.dirname(fixture) === root && path.basename(fixture).startsWith('.app-ui-')) fs.rmSync(fixture, { recursive: true, force: true });
    process.exitCode = exitCode;
  }
}

module.exports = { appUIProfiles, requirePassedTest, requirePassedNativeTests, nativeMethods };
if (require.main === module) main().catch(error => { console.error(error.message); process.exitCode = 1; });
