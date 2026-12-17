// Builds the frozen pt-BR autocorrect items from sentences.pt-BR.txt.
// Usage: node benchmarks/autocorrect/generate.cjs [--check]
// The output is deterministic. --check fails if the committed items differ.
const fs = require('node:fs');
const path = require('node:path');

const VERSION = 'v3';
const SEED = 20261215;
const here = path.dirname(module.filename);
const SOURCES = [['s', 'sentences.pt-BR.txt', 'pt'], ['e', 'sentences.en.txt', 'en']];
const itemsPath = path.join(here, `items.pt-BR.${VERSION}.jsonl`);

// Words that a correct keyboard must keep. Matched without case.
const TAGS = {
  slang: ['tô', 'vc', 'blz', 'vlw', 'tmj', 'kkkk', 'pq', 'tbm', 'hj', 'ctz', 'td', 'pfv', 'sdds', 'mds', 'rs', 'agr', 'oq', 'msg', 'bora'],
  loanword: ['deploy', 'call', 'feedback', 'app', 'login', 'home', 'office', 'ok', 'print', 'link', 'post', 'streaming', 'online', 'design', 'show', 'site', 'pdf', 'email', 'emails', 'shopping'],
  name: ['nubank', 'ifood', 'uber', 'thaís', 'joão', 'ana', 'brasília', 'fortaleza', 'gilberto', 'gil', 'júlia', 'flamengo', 'google', 'maps',
    'whatsapp', 'florianópolis', 'mariana', 'instagram', 'nordeste', 'natal'],
};
// English messages: words to keep, then everything else is `english`.
const TAGS_EN = {
  'english-slang': ['lol', 'idk', 'btw', 'thx', 'omg', 'u', 'ur', 'pls', 'tbh', 'lmk', 'brb'],
  'english-name': ['sarah', 'boston', 'michael', 'emma', 'amazon', 'netflix', 'google', 'doc', 'daniel', 'chicago', 'lakers', 'seattle', 'pixar'],
};
const tagMap = tags => new Map(Object.entries(tags).flatMap(([tag, words]) => words.map(word => [word, tag])));
const tagOf = tagMap(TAGS), tagOfEnglish = tagMap(TAGS_EN);

// The iOS QWERTY letter rows and their horizontal offsets in key widths.
const ROWS = [['qwertyuiop', 0], ['asdfghjkl', 0.5], ['zxcvbnm', 1.5]];
const centres = new Map(ROWS.flatMap(([keys, offset], row) => [...keys].map((key, column) => [key, [column + offset, row]])));
const NEIGHBOURS = new Map([...centres].map(([key, [x, y]]) => [key, [...centres]
  .filter(([other, [ox, oy]]) => other !== key && Math.hypot(ox - x, oy - y) < 1.25).map(([other]) => other)]));

function random(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const isLetters = text => /^\p{L}+$/u.test(text);
const base = character => character.normalize('NFD').replace(/\p{M}/gu, '');
const hasDiacritic = word => base(word) !== word;
const matchCase = (source, character) => source === source.toUpperCase() && source !== source.toLowerCase() ? character.toUpperCase() : character;

function tokens(sentence) {
  const result = [];
  for (const match of sentence.matchAll(/\S+/gu)) {
    const raw = match[0];
    const trailing = raw.match(/[.,!?;:]+$/u)?.[0] ?? '';
    const word = raw.slice(0, raw.length - trailing.length);
    result.push({ word, start: match.index, separator: trailing ? trailing[0] : ' ' });
  }
  return result;
}

// Physical typing slips. Index 0 stays intact, so capitals keep their meaning.
const PHYSICAL = {
  neighbour(word, pick) {
    const options = [...word].map((character, index) => [character, index])
      .filter(([character, index]) => index > 0 && NEIGHBOURS.has(base(character).toLowerCase()));
    if (!options.length) return null;
    const [character, index] = pick(options);
    const replacement = matchCase(character, pick(NEIGHBOURS.get(base(character).toLowerCase())));
    return [...word.slice(0, index)].join('') + replacement + word.slice(index + 1);
  },
  transpose(word, pick) {
    const characters = [...word];
    const options = characters.map((_, index) => index).filter(index => index > 0 && index < characters.length - 1 && characters[index] !== characters[index + 1]);
    if (!options.length) return null;
    const index = pick(options);
    [characters[index], characters[index + 1]] = [characters[index + 1], characters[index]];
    return characters.join('');
  },
  omit(word, pick) {
    const characters = [...word];
    if (characters.length < 4) return null;
    characters.splice(pick(characters.map((_, index) => index).slice(1)), 1);
    return characters.join('');
  },
  double(word, pick) {
    const characters = [...word];
    const index = pick(characters.map((_, position) => position).slice(1));
    characters.splice(index, 0, characters[index]);
    return characters.join('');
  },
  insert(word, pick) {
    const characters = [...word];
    const options = characters.map((character, index) => [character, index]).filter(([character, index]) => index > 0 && NEIGHBOURS.has(base(character).toLowerCase()));
    if (!options.length) return null;
    const [character, index] = pick(options);
    characters.splice(index + (pick([0, 1])), 0, pick(NEIGHBOURS.get(base(character).toLowerCase())));
    return characters.join('');
  },
};

function messages() {
  return SOURCES.flatMap(([prefix, file, language]) => fs.readFileSync(path.join(here, file), 'utf8').split('\n')
    .map(line => line.trim()).filter(line => line && !line.startsWith('#'))
    // Odd messages tune a corrector. Even messages report its result.
    .map((text, index) => ({ id: `${prefix}${String(index + 1).padStart(3, '0')}`, text, language, split: index % 2 === 0 ? 'dev' : 'test' })));
}

function build() {
  const next = random(SEED);
  const pick = list => list[Math.floor(next() * list.length)];
  const sentences = messages();
  const items = [];
  sentences.forEach(({ id: sid, text: sentence, language, split }) => {
    const words = tokens(sentence).map((token, index) => ({ ...token, index,
      tag: language === 'en' ? tagOfEnglish.get(token.word.toLowerCase()) ?? 'english' : tagOf.get(token.word.toLowerCase()) ?? 'word' }))
      .filter(token => isLetters(token.word) && [...token.word].length >= 2);
    const item = (token, set, typed, kind) => ({
      id: `${sid}-w${String(token.index + 1).padStart(2, '0')}-${set === 'clean' ? 'clean' : kind}`,
      set, split, tag: token.tag, kind, context: sentence.slice(0, token.start), typed, intended: token.word, separator: token.separator,
    });
    for (const token of words) items.push(item(token, 'clean', token.word, null));
    const targets = words.filter(token => ['word', 'english'].includes(token.tag) && [...token.word].length >= 3);
    const used = new Set();
    const accented = targets.filter(token => hasDiacritic(token.word));
    if (accented.length) {
      const token = pick(accented); used.add(token.index);
      items.push(item(token, 'typo', [...token.word].map(base).join(''), 'accent'));
    }
    const physical = targets.filter(token => !used.has(token.index));
    if (physical.length) {
      const token = pick(physical);
      const kinds = Object.keys(PHYSICAL);
      for (let attempt = 0; attempt < 8; attempt += 1) {
        const kind = pick(kinds);
        const typed = PHYSICAL[kind](token.word, pick);
        if (typed && typed !== token.word) { items.push(item(token, 'typo', typed, kind)); break; }
      }
    }
  });
  return { sentences: sentences.length, items, messages: sentences };
}

function main() {
  const { sentences, items } = build();
  const text = items.map(entry => JSON.stringify(entry)).join('\n') + '\n';
  if (process.argv.includes('--check')) {
    const current = fs.existsSync(itemsPath) ? fs.readFileSync(itemsPath, 'utf8') : '';
    if (current !== text) { console.error(`${path.basename(itemsPath)} is not the generator output. Run generate.cjs.`); return 1; }
  } else {
    fs.writeFileSync(`${itemsPath}.tmp`, text);
    fs.renameSync(`${itemsPath}.tmp`, itemsPath);
  }
  const count = (key, value) => items.filter(entry => entry[key] === value).length;
  const kinds = Object.fromEntries(['accent', ...Object.keys(PHYSICAL)].map(kind => [kind, count('kind', kind)]));
  console.log(JSON.stringify({ version: VERSION, sentences, clean: count('set', 'clean'), typo: count('set', 'typo'), kinds }));
  return 0;
}

module.exports = { build, messages, NEIGHBOURS, VERSION };
if (require.main === module) process.exitCode = main();
