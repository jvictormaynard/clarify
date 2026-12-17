const fs = require('node:fs');
const { score } = require('../score.cjs');

const [, , manifest, log] = process.argv;
const items = JSON.parse(fs.readFileSync(manifest, 'utf8'));
const language = items[0].id.startsWith('e') ? 'en-US' : 'pt-BR';
const lines = fs.readFileSync(log, 'utf8').split(/\r?\n/);
const pairs = lines.filter(line => line.includes('BENCH_PAIR '))
  .map(line => JSON.parse(line.slice(line.indexOf('BENCH_PAIR ') + 'BENCH_PAIR '.length)));
if (!lines.some(line => line.includes('** TEST SUCCEEDED **')) ||
    pairs.length !== items.length || !pairs[0]?.ios ||
    pairs.some((pair, index) => pair.id !== items[index].id || pair.mode !== language ||
      pair.locale !== language.slice(0, 2) || pair.ios !== pairs[0].ios ||
      ![pair.apple, pair.clarify].every(word => typeof word === 'string' && word.trim()))) {
  throw new Error('Expected one successful run with every item in order, on one iOS version and language.');
}

console.log(language, 'iOS', pairs[0].ios, items.length, 'paired words');
const fraction = ({ count, total }) => `${count}/${total} (${(100 * count / total).toFixed(1)}%)`;
for (const keyboard of ['apple', 'clarify']) {
  const predictions = pairs.map(pair => ({ id: pair.id, output: pair[keyboard].normalize('NFC') }));
  const { typo, clean } = score(items, predictions);
  console.log(keyboard, 'fixed', fraction(typo.fixed), 'wrong', fraction(typo.wrong),
    'missed', fraction(typo.missed), 'correct words changed', fraction(clean.changed));
}
