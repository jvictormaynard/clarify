// Runs the pt-BR autocorrect benchmark against the shipped TypingAssistant.
// Usage: node scripts/benchmark-autocorrect.cjs [--out <directory>] [--split dev|test]
//   [--language pt|en] [--config system,lexicon] [--settings key=value,...]
// --language sets the process language, as a keyboard language would.
// The harness runs as a plain process in an iPhone Simulator, so UITextChecker
// uses the simulator's dictionaries. Outputs go to a new temporary directory.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { lockSimulator } = require('./simulator-lock.cjs');
const { score, markdown, readJsonl } = require('../benchmarks/autocorrect/score.cjs');
const { VERSION, build: buildItems } = require('../benchmarks/autocorrect/generate.cjs');

// The keyboard's bundled lists, in the order FrequencyLists.languages uses.
const LISTS = { pt_BR: 'pt_br_50k.txt', en: 'en_50k.txt' };
const LANGUAGES = { pt: { apple: 'pt-BR', lists: ['pt_BR', 'en'] }, en: { apple: 'en-US', lists: ['en', 'pt_BR'] } };
const CONFIGS = { system: [], lexicon: ['--ranker', 'lexicon'] };

function option(name, fallback) {
  const index = process.argv.indexOf(name);
  return index === -1 ? fallback : process.argv[index + 1];
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'], maxBuffer: 64 * 1024 * 1024, ...options });
  if (result.status !== 0) throw new Error(`${command} ${args[0]} failed (${result.status ?? result.error?.message}).`);
  return result.stdout;
}

// Messages as a user types them, with the typo items of each message applied.
function typingMessages() {
  const { items, messages } = buildItems();
  return messages.map(message => {
    let text = message.text;
    const typos = items.filter(item => item.set === 'typo' && item.id.startsWith(`${message.id}-`))
      .sort((a, b) => b.context.length - a.context.length);
    for (const typo of typos) text = typo.context + typo.typed + text.slice(typo.context.length + typo.intended.length);
    return text;
  }).join('\n') + '\n';
}

function main() {
  if (process.platform !== 'darwin') throw new Error('The autocorrect benchmark requires macOS and an iPhone Simulator.');
  const root = path.resolve(__dirname, '..');
  const split = option('--split');
  const language = LANGUAGES[option('--language', 'pt')];
  if (!language) throw new Error('--language must be pt or en.');
  const configs = option('--config', 'system,lexicon').split(',');
  for (const config of configs) if (!CONFIGS[config]) throw new Error(`Unknown config ${config}.`);
  const settings = option('--settings');
  const out = path.resolve(option('--out', fs.mkdtempSync(path.join(os.tmpdir(), 'clarify-autocorrect-'))));
  const repository = path.relative(path.resolve(root, '..'), out);
  if (!repository.startsWith('..') && !path.isAbsolute(repository)) throw new Error('Write benchmark outputs outside the repository.');
  lockSimulator();
  fs.mkdirSync(out, { recursive: true });
  const items = path.join(root, `benchmarks/autocorrect/items.pt-BR.${VERSION}.jsonl`);
  const typing = path.join(out, 'typing.txt');
  fs.writeFileSync(typing, typingMessages());

  const build = path.join(out, 'build');
  fs.mkdirSync(build, { recursive: true });
  const sources = ['benchmarks/autocorrect/BenchmarkField.swift', 'native/keyboard/TypingAssistant.swift', 'modules/clarify-core/ios/TypingCorrection.swift',
    'modules/clarify-core/ios/Localization.swift', 'modules/clarify-core/ios/LexiconRanker.swift'];
  for (const source of sources) fs.copyFileSync(path.join(root, source), path.join(build, path.basename(source)));
  fs.copyFileSync(path.join(root, 'benchmarks/autocorrect/Harness.swift'), path.join(build, 'main.swift'));
  const sdk = run('xcrun', ['--sdk', 'iphonesimulator', '--show-sdk-path']).trim();
  const arch = process.arch === 'arm64' ? 'arm64' : 'x86_64';
  const binary = path.join(build, 'Harness');
  run('xcrun', ['--sdk', 'iphonesimulator', 'swiftc', '-O', '-target', `${arch}-apple-ios17.0-simulator`, '-sdk', sdk,
    ...['main.swift', ...sources.map(source => path.basename(source))], '-o', binary], { cwd: build });

  const devices = JSON.parse(run('xcrun', ['simctl', 'list', 'devices', 'available', '--json'])).devices;
  const runtimes = Object.entries(devices).filter(([runtime]) => !process.env.CLARIFY_IOS_RUNTIME
    || runtime.startsWith(`com.apple.CoreSimulator.SimRuntime.${process.env.CLARIFY_IOS_RUNTIME}`));
  const requested = process.env.CLARIFY_IOS_UDID;
  const device = runtimes.flatMap(([, list]) => list).find(entry =>
    entry.name.startsWith('iPhone') && (!requested || entry.udid === requested));
  if (!device) throw new Error('No matching iPhone simulator is available.');
  spawnSync('xcrun', ['simctl', 'boot', device.udid], { stdio: 'ignore' });
  run('xcrun', ['simctl', 'bootstatus', device.udid, '-b']);
  const listArgs = language.lists.flatMap(list => ['--list', `${list}=${path.join(root, 'third-party/FrequencyWords', LISTS[list])}`]);

  listArgs.push('--predictions', path.join(root, 'third-party/FrequencyWords'), '--context', path.join(root, 'third-party/FrequencyWords/PortugueseContext.tsv'));

  // NSArgumentDomain sets the process language without changing the simulator.
  const harness = (mode, input, output, config) => {
    const args = [...CONFIGS[config], ...(config === 'system' ? [] : [...listArgs, ...(settings ? ['--settings', settings] : [])])];
    const text = run('xcrun', ['simctl', 'spawn', device.udid, binary, '-AppleLanguages', `(${language.apple})`, mode, input, output, ...args],
      { stdio: ['ignore', 'pipe', 'pipe'] });
    return JSON.parse(text.trim().split('\n').pop());
  };

  const predictionItems = option('--prediction-items');
  const results = {};
  let report = `# Autocorrect benchmark ${VERSION}${split ? ` (${split} split)` : ''}, keyboard language ${language.apple}\n\nDevice: ${device.name}\n`;
  for (const config of configs) {
    const predictions = path.join(out, `${config}.predictions.jsonl`);
    const timings = path.join(out, `${config}.typing.json`);
    if (predictionItems) {
      harness('items', path.resolve(predictionItems), path.join(out, `${config}.suggestions.jsonl`), config);
    }
    const meta = harness('items', items, predictions, config);
    const typingMeta = harness('typing', typing, timings, config);
    const summary = score(readJsonl(items), readJsonl(predictions), { split });
    results[config] = { meta, typingMeta, timings: JSON.parse(fs.readFileSync(timings, 'utf8')), summary };
    const t = results[config].timings;
    report += `\n## ${config}\n\n${JSON.stringify(meta)}\n\n${markdown(summary)}\n\n### Typing speed\n\n` +
      `Load ${typingMeta.loadMilliseconds.toFixed(1)} ms, footprint ${typingMeta.footprintBaseMiB.toFixed(1)} → ` +
      `${typingMeta.footprintLoadedMiB.toFixed(1)} → ${typingMeta.footprintAfterMiB.toFixed(1)} MiB.\n\n` +
      '| Path | Median | p95 | p99 | Max |\n| --- | --- | --- | --- | --- |\n' +
      [['keystroke (insert + bar)', t.keystroke], ...Object.entries(t.insert).map(([kind, value]) => [`insert ${kind}`, value]),
        ...Object.entries(t.suggestions).map(([kind, value]) => [`bar after ${kind}`, value])]
        .map(([name, value]) => `| ${name} | ${value.median.toFixed(3)} ms | ${value.p95.toFixed(3)} ms | ${value.p99.toFixed(3)} ms | ${value.max.toFixed(2)} ms |`).join('\n') +
      `\n\nFirst keystrokes (cold): ${t.firstKeystrokes.map(value => value.toFixed(2)).join(', ')} ms. ` +
      `Over 8.3 ms: ${(100 * t.over8ms).toFixed(2)}%. Over 16.7 ms: ${(100 * t.over16ms).toFixed(2)}%.\n`;
  }
  fs.writeFileSync(path.join(out, 'summary.json'), `${JSON.stringify(results, null, 2)}\n`);
  fs.writeFileSync(path.join(out, 'report.md'), report);
  console.log(report);
  console.log(`Outputs: ${out}`);
}

try { main(); } catch (error) { console.error(error.message); process.exitCode = 1; }
