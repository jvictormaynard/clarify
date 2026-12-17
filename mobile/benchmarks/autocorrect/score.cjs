// Scores autocorrect predictions against the frozen pt-BR items.
// Usage: node benchmarks/autocorrect/score.cjs <items.jsonl> <predictions.jsonl> [--split dev|test] [--json]
// A prediction is {id, output, suggestions, typedIsWord?}. output is the word
// left in the field after the separator; null means the edit did not parse.
const fs = require('node:fs');

const SLIP_RATE = 0.02;

const readJsonl = file => fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line));

// 95% Wilson interval for a proportion.
function wilson(successes, total) {
  if (!total) return [0, 0];
  const z = 1.96, p = successes / total, denominator = 1 + z * z / total;
  const centre = (p + z * z / (2 * total)) / denominator;
  const half = z * Math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator;
  return [Math.max(0, centre - half), Math.min(1, centre + half)];
}

function rate(successes, total) {
  return { count: successes, total, rate: total ? successes / total : 0, interval: wilson(successes, total) };
}

function outcome(item, prediction) {
  if (prediction.output === null || prediction.output === undefined) return 'unparsed';
  if (item.set === 'clean') return prediction.output === item.typed ? 'kept' : 'changed';
  if (prediction.output === item.intended) return 'fixed';
  return prediction.output === item.typed ? 'missed' : 'wrong';
}

function score(allItems, predictions, { split } = {}) {
  const items = split ? allItems.filter(item => item.split === split) : allItems;
  const byId = new Map(predictions.map(prediction => [prediction.id, prediction]));
  const missing = items.filter(item => !byId.has(item.id)).map(item => item.id);
  if (missing.length) throw new Error(`${missing.length} items have no prediction, for example ${missing[0]}.`);
  const rows = items.map(item => ({ item, prediction: byId.get(item.id), outcome: outcome(item, byId.get(item.id)) }));
  const typo = rows.filter(row => row.item.set === 'typo');
  const clean = rows.filter(row => row.item.set === 'clean');
  const count = (list, name) => list.filter(row => row.outcome === name).length;
  const suggested = list => list.filter(row => row.outcome === 'fixed' || row.prediction.suggestions?.includes(row.item.intended)).length;
  const typoSummary = list => ({
    fixed: rate(count(list, 'fixed'), list.length), wrong: rate(count(list, 'wrong'), list.length),
    missed: rate(count(list, 'missed'), list.length), offered: rate(suggested(list), list.length),
  });
  const groups = (list, key) => Object.fromEntries([...new Set(list.map(row => row.item[key]))].sort()
    .map(value => [value, list.filter(row => row.item[key] === value)]));
  const fixed = count(typo, 'fixed') / typo.length, wrong = count(typo, 'wrong') / typo.length;
  const falseRate = count(clean, 'changed') / clean.length;
  return {
    items: rows.length,
    unparsed: count(rows, 'unparsed'),
    typo: typoSummary(typo),
    typoByKind: Object.fromEntries(Object.entries(groups(typo, 'kind')).map(([kind, list]) => [kind, typoSummary(list)])),
    typoByTag: Object.fromEntries(Object.entries(groups(typo, 'tag')).map(([tag, list]) => [tag, typoSummary(list)])),
    // A real-word slip turns into another valid word. Word-level checks cannot see it.
    realWordSlips: typo.filter(row => row.prediction.typedIsWord).length,
    // Which dictionaries accept a missed typo. Any accepting language blocks a fix.
    missedValidIn: Object.fromEntries(Object.entries(typo.filter(row => row.outcome === 'missed').reduce((counts, row) => {
      const key = row.prediction.validIn?.length ? row.prediction.validIn.join('+') : 'none';
      counts[key] = (counts[key] ?? 0) + 1; return counts;
    }, {})).sort((a, b) => b[1] - a[1])),
    clean: { changed: rate(count(clean, 'changed'), clean.length) },
    cleanByTag: Object.fromEntries(Object.entries(groups(clean, 'tag')).map(([tag, list]) => [tag, rate(count(list, 'changed'), list.length)])),
    // Net words made right per 1,000 typed words when 1 word in 50 has a slip.
    // A fix counts +1. A wrong fix or a changed correct word counts -1.
    netPer1000: 1000 * (SLIP_RATE * (fixed - wrong) - (1 - SLIP_RATE) * falseRate),
    examples: {
      changed: clean.filter(row => row.outcome === 'changed').map(row => `${row.item.typed} → ${row.prediction.output}`),
      wrong: typo.filter(row => row.outcome === 'wrong').map(row => `${row.item.typed} → ${row.prediction.output} (${row.item.intended})`),
      missed: typo.filter(row => row.outcome === 'missed').map(row => `${row.item.typed} (${row.item.intended})`),
    },
  };
}

const percent = value => `${(100 * value).toFixed(1)}%`;
const cell = entry => `${percent(entry.rate)} [${percent(entry.interval[0])}–${percent(entry.interval[1])}] (${entry.count}/${entry.total})`;

function markdown(summary) {
  const lines = [
    `Net words made right per 1,000 typed words (1 slip in 50): **${summary.netPer1000.toFixed(1)}**`, '',
    '| Typo set | Fixed | Wrong fix | Missed | Offered in bar |', '| --- | --- | --- | --- | --- |',
    `| all | ${cell(summary.typo.fixed)} | ${cell(summary.typo.wrong)} | ${cell(summary.typo.missed)} | ${cell(summary.typo.offered)} |`,
    ...[...Object.entries(summary.typoByKind), ...Object.entries(summary.typoByTag).map(([tag, entry]) => [`tag: ${tag}`, entry])]
      .map(([kind, entry]) => `| ${kind} | ${cell(entry.fixed)} | ${cell(entry.wrong)} | ${cell(entry.missed)} | ${cell(entry.offered)} |`),
    '', `Real-word slips (the typo is itself a valid word): ${summary.realWordSlips}. Unparsed outputs: ${summary.unparsed}.`,
    `Missed typos by the dictionaries that accept them: ${Object.entries(summary.missedValidIn).map(([key, value]) => `${key} ${value}`).join(', ')}.`, '',
    '| Clean set | Correct words changed |', '| --- | --- |',
    `| all | ${cell(summary.clean.changed)} |`,
    ...Object.entries(summary.cleanByTag).map(([tag, entry]) => `| ${tag} | ${cell(entry)} |`),
  ];
  for (const [name, list] of Object.entries(summary.examples)) {
    if (list.length) lines.push('', `${name} (${list.length}): ${list.slice(0, 40).join(', ')}${list.length > 40 ? ', …' : ''}`);
  }
  return lines.join('\n');
}

module.exports = { score, markdown, readJsonl };
if (require.main === module) {
  const argv = process.argv.slice(2);
  const split = argv.includes('--split') ? argv[argv.indexOf('--split') + 1] : undefined;
  const [itemsPath, predictionsPath] = argv.filter((argument, index) => !argument.startsWith('--') && argv[index - 1] !== '--split');
  if (!itemsPath || !predictionsPath) { console.error('Usage: score.cjs <items.jsonl> <predictions.jsonl> [--split dev|test] [--json]'); process.exit(2); }
  const summary = score(readJsonl(itemsPath), readJsonl(predictionsPath), { split });
  console.log(process.argv.includes('--json') ? JSON.stringify(summary, null, 2) : markdown(summary));
}
