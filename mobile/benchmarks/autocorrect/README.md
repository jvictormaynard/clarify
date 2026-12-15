# Autocorrect benchmark (pt-BR and English)

This benchmark measures the keyboard's automatic correction, and how long each
keystroke takes. It runs the shipped `TypingAssistant` in an iPhone Simulator
process. It does not use a real profile, keyboard or document.

```bash
cd mobile
node scripts/benchmark-autocorrect.cjs --split test --language pt
node scripts/benchmark-autocorrect.cjs --split test --language en
node benchmarks/autocorrect/generate.cjs --check   # the frozen items match the generator
```

The runner writes predictions, typing timings, `summary.json` and `report.md` to
a new temporary directory and prints its path. Use `--out <directory>` to choose
a directory outside the repository.

## Configurations

- `system`: the path for Spanish, and for any language before the lists load.
  `UITextChecker` gives candidates in `pt_BR`, `en_US` and `es_ES`, and a word
  valid in any of them is kept.
- `lexicon`: the shipped ranker for Portuguese and English,
  [`LexiconRanker.swift`](../../modules/clarify-core/ios/LexiconRanker.swift).
  The harness installs it with `TypingAssistant.useLexicons`, as the keyboard
  does.

`--language pt` sets the process language to pt-BR and uses the lists in the
order `pt_BR`, `en`. `--language en` uses en-US and the order `en`, `pt_BR`.
This is the order `FrequencyLists.languages(for:)` gives the keyboard.

The lists are the keyboard's bundled FrequencyWords files in
[`third-party/FrequencyWords`](../../third-party/FrequencyWords/NOTICE.md)
(OpenSubtitles 2018, CC BY-SA 4.0).

The ranker scores each candidate as log10 frequency minus an error cost. It
reaches candidates through one edit of the word without accents, so one lookup
covers an accent error and a key error together. It replaces a word only when the
best candidate has a lead of 1.0 (10 times more probable) over the typed word.
Words of 3 letters or fewer need a lead of 2.0. A closer candidate goes to the bar
only. A word that no list holds but the primary system dictionary accepts keeps a
higher score. The recent words can make the second list primary.

`--settings key=value,...` changes ranker settings for one run. The defaults were
chosen on the dev split of v2 only.

## Items

[`sentences.pt-BR.txt`](sentences.pt-BR.txt) holds 215 informal messages and
[`sentences.en.txt`](sentences.en.txt) holds 120 English messages, written for
this benchmark. No message comes from a real conversation or a public corpus.
[`generate.cjs`](generate.cjs) turns them into `items.pt-BR.v3.jsonl` with a
fixed seed:

- **clean**: every word of two or more letters, typed correctly. These items
  measure how often the keyboard changes a correct word. Portuguese tags: `word`,
  `slang` (`vc`, `blz`), `loanword` (`deploy`, `call`) and `name`. English tags:
  `english`, `english-slang` (`lol`, `idk`) and `english-name`.
- **typo**: up to two errors for each message. One is `accent` (`nao` for
  `não`). The other is a physical error on the iOS QWERTY layout: `neighbour`,
  `transpose`, `omit`, `double` or `insert`. Physical errors never change the
  first letter.

Odd messages are the `dev` split, used to tune a corrector. Even messages are
the `test` split, used only to report a result. Each item has the earlier text
of its message as context. The harness types the word into a new field and then
the separator that follows it in the message. v3 adds 90 English messages to v2.
The Portuguese items did not change.

Do not edit the items by hand. To change the set, change the sentences or the
generator, increase `VERSION` and write the new results next to the old ones.

## Metrics

- **Fixed**, **wrong fix** and **missed** for typo items. **Offered** means the
  intended word was fixed automatically or shown as a suggestion.
- **Correct words changed** for clean items.
- **Net per 1,000**: words made right for each 1,000 typed words when 1 word in
  50 has a slip. A fix counts +1. A wrong fix or a changed correct word counts -1.
  The best possible value is 20. A few changed words move this value a lot.
- **Typing speed**: the harness types every message with its typos, key by key.
  Each keystroke calls `insert` and then `suggestions`, as
  `KeyboardViewController` does on the main thread. The report gives the
  percentiles and the share of keystrokes over one frame at 120 Hz (8.3 ms) and
  at 60 Hz (16.7 ms). It also gives the list load time and the memory footprint.
- Rates have 95% Wilson intervals. With about 20 to 30 items for each physical
  error type in a split, only large differences are reliable.

`score.cjs` scores any predictions file with the same `id`, `output` and
`suggestions` fields. A new model can use it without the simulator harness.

## Results (v3 test split, 2026-12-15)

iPhone Simulator, iOS 27.2, on an Apple silicon Mac. The test split has 232
typos (172 Portuguese, 60 English) and 1,220 correct words.

| Metric | pt system | pt lexicon | en system | en lexicon |
| --- | --- | --- | --- | --- |
| Typos fixed | 69.8% | 82.8% | 64.2% | 76.7% |
| Accent typos fixed | 38.5% | 75.4% | 35.4% | 73.8% |
| English typos fixed | 78.3% | 91.7% | 83.3% | 91.7% |
| Wrong fixes | 3.9% | 3.0% | 9.1% | 3.9% |
| Intended word offered | 72.4% | 98.7% | 69.4% | 97.4% |
| Correct words changed | 3 | 2 | 11 | 0 |
| Net per 1,000 | 10.8 | 14.3 | 2.2 | 14.6 |
| Keystroke p99 | 20.1 ms | 0.75 ms | 25.5 ms | 0.72 ms |
| Slowest keystroke | 50.2 ms | 3.7 ms | 96.5 ms | 7.0 ms |
| Keystrokes over 8.3 ms | 9.6% | 0% | 15.7% | 0% |
| List load, once | none | 105–189 ms | none | 116–118 ms |
| Memory footprint after load | 6.3 MiB | 15.0 MiB | 6.2 MiB | 15.4 MiB |

The system path is slow when a word or a word prefix is not valid. Then each
keystroke asks `UITextChecker` for guesses in three languages on the main thread.
The ranker does about 500 hash lookups instead. Absolute times change with the
load on the Mac, but the ratio stays the same.

The system results also change between simulator sessions. On the same
Portuguese test items, an earlier session changed 11 correct words (`voo → ovo`,
`ideia → idéia`) and gave a net of 0.6. The ranker results are the same in every
run.

In v1, 65 of the 118 missed typos of the system path were rejected by `pt_BR`
but accepted by `en_US` or `es_ES` (`voce`, `esta`, `ate`). A heuristic that let
the recognised context language alone decide validity did not help: fixes went
up, but more correct words changed (`então → entro`).

## Known limits

- The simulator runs on the Mac CPU. An older iPhone can be two to three times
  slower. Confirm the timings and the `UITextChecker` results on a device. The
  simulator logs `Lexicon creation for pt_BR failed`.
- The ranker still misses ambiguous pairs that need context (`esta`/`está`,
  `sai`/`saí`, `avo`/`avó`) and real-word slips (`Viu` for `Vou`). A context
  model is the next step for them.
- Short words with a missing letter cause most wrong fixes (`hje → he`,
  `mnada → nada`).
- The second language becomes primary only after two of its words. With the
  Portuguese keyboard, English slang at the start of a message can change
  (`idk → ido`, `pls → pôs`).
- The writer of the messages also chose the slang, loanwords and names, so the
  clean sets have a bias. The errors are synthetic, and the sets are small: 0 of
  1,220 changed words still allows a true rate up to 0.3%.
- An item checks one word with a fresh assistant. Undo, a rejected correction
  and the double-space shortcut are out of scope.
