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
a directory outside the repository. Set `CLARIFY_IOS_UDID` to the simulator
identifier to repeat a benchmark on the same device.

For a paired accuracy test with the Apple keyboard, see the
[physical iPhone instructions](iphone/README.md).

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

The ranker starts with log10 frequency minus an error cost. It normally
finds candidates through one edit of the word without accents, so one lookup
covers an accent error and a key error together. It replaces a word only when the
best candidate leads the typed word by at least 1.0 point. Words of 3 letters or
fewer need a lead of 1.5. A closer candidate goes to the bar only. A word that no
list holds but the primary system dictionary accepts keeps a higher score. The
taps can change these numbers, see [where the finger landed](#where-the-finger-landed).

The iPhone language sets the primary list. Two clear words of the other language
make the other list primary. The keyboard also remembers the language of the last
text, so the next text starts with the right list. The first word of a text does not
always show its language, so the second word decides for both. After an English text,
`sao duas` becomes `são duas`. After a Portuguese one, `im going` becomes `I'm going`.

If no near candidate is good enough and no dictionary has the word, the ranker
tries two more explanations:

- Two words without the Space between them, also with `c`, `v`, `b` or `n` in its
  place: `naose` and `quembsabe`. The next-word table shows if the pair is usual.
  The two words can have wrong letters near the border of a key too.
- Two slips in a word of 4 letters or more, such as `cemittero`.

The lists also hold common errors as words, such as `untill` and `quizer`. A rare
listed word changes if a near word is at least 100 times as frequent and no
dictionary has the typed word. The British dictionary protects `colour` on the
American keyboard. `LexiconRanker.joined` holds errors that are far from the right
word, such as `porisso` and `mecher`.

Some unknown words stay as typed. An accent needs a long press, so a word with a
typed accent changes only for one slip: `reunão` changes, but `cansadão` does not.
Portuguese forms verbs from nouns and English words, so `maratonando` and `commitei`
stay too.

Many people type Portuguese without accents, and the subtitle list counts those
words too (`voce`, `familia`). So a missing accent alone needs less evidence in a
Portuguese sentence. It is enough if the accented form is 1.6 times as frequent. A
verb after its subject stays as typed, as in `a empresa fabrica`. If two accented
forms are about as likely, as in `avó` and `avô`, they go to the bar only.

## Where the finger landed

A finger that lands near a border can press the wrong key. The likely next letter
moves the border before the key types (`LexiconRanker.nextLetters`). It comes from the
words with the same start and from the words before the tap. In held-out text, the
word at place n of a next-word row comes next in about 16% / n of all cases.

For each tap, the key grid also tells the assistant which other letters the finger can
have meant, or if it can be a space (`KeyGridView.doubts`). Each one has a cost: the
log10 odds against it, from the distance to its key. Costs of 3.8 and more are left
out, so a tap in the middle of a key has no other letters.

The ranker uses this cost in place of its fixed cost for a near key. It also tries
several such taps in one word, with a total cost of up to 6. If the taps explain a
candidate, it needs a lead of only 0.5 over an unknown word and 0.7 over a listed one.
A usual next word adds 2 points. So `ame` becomes `and` if the finger landed near N
and D. The same letters stay if the finger landed in the middle of A, M and E.

A letter alone can become `a`, `e`, `o` or `I`. The letters `p`, `q`, `d`, `s`, `k` and
`u` can be whole words in a chat, so they need more evidence. After `não`, `p` is
probably `para` and needs even more. The ranker also finds a finger that hit Shift in
place of A or Z: `it wS` becomes `it was`.

A finger can also miss a low letter and hit Space. If the letter makes one word that is
more probable than the two words, the next space joins them: `me sagem` becomes
`mensagem`. The same rule removes a Space that a thumb hits inside a word. `obri gado`
becomes `obrigado`, but `por que` and `the rapist` stay. The ranker compares the two
words in both languages before it joins them.

The items of this benchmark have no taps. So we typed 24,000 held-out sentences with
simulated fingers that miss the middle of a key by 9 points across and 10 points down
(standard deviation). The first number is the ranker without the taps:

| Text | Slips repaired | Wrong words at the end | Right words changed, in 1,000 |
| --- | --- | --- | --- |
| Portuguese, Tatoeba | 60.7% → 89.2% | 0.99% → 0.31% | 0.25 → 0.37 |
| Portuguese, OpenSubtitles | 56.4% → 85.6% | 1.20% → 0.52% | 1.23 → 1.57 |
| English, Tatoeba | 59.4% → 86.9% | 0.98% → 0.39% | 0.46 → 0.88 |
| English, OpenSubtitles | 59.2% → 84.9% | 1.19% → 0.54% | 1.23 → 1.44 |

Two more tests used 16,000 held-out sentences each and a miss of 10 and 11 points. They
also count wrong and missing spaces. With 5 extra Spaces inside words for each 1,000
letters, the rule for these Spaces lowers the wrong words from 41–46 to 16–23 in 1,000.
In texts whose language is not the language of the last text, the rule for the first two
words lowers them from 24–33 to 14–19 in 1,000.

The tool for these tests is not in the repository.

## Two words that differ only in a mark

Both words are common in 24 Portuguese pairs such as `e` and `é`, and in 10 English
pairs such as `its` and `it's`. The words around them decide. `AccentModel` reads up
to eight words before the word, and the next word. `AccentWeights-pt.tsv` and
`AccentWeights-en.tsv` hold the weights. At the Space, the next word is not known,
and the mark needs odds of 10 to 1. When the next word is complete, 2.5 to 1 is
enough in Portuguese and 4 to 1 in English. The keyboard can also remove the mark
again. So `a casa e` becomes `a casa é` before `bonita`, `ainda esta` stays before
`semana`, and `it's` becomes `its` before `own`.

The weights come from the first part of the Brazilian Portuguese and the English
subtitles in OpenSubtitles 2018. The trainer holds out one eighth of the lines by
hash. To reproduce a table, get the first 240,000,000 bytes of the corpus file named
in [`train_accents.py`](train_accents.py), then run
`python3 benchmarks/autocorrect/train_accents.py <pt|en> <file> --check` from `mobile`.

We also typed 24,000 held-out English sentences without their apostrophes. The ranker
restored 91.2% of them in Tatoeba and 89.8% in OpenSubtitles.

## Other rules

For an unknown English word, the ranker checks up to 32 likely continuations
of the previous word and the previous two words. A match adds 2 or 2.5 points.
The ranker reduces this bonus if the candidate needs a more costly edit than
the leading spelling. The prediction bar still uses the first three options.
Short conversational cues can also favor informal words such as `wanna`.

When both taps on a repeated letter hit the same adjacent key, the ranker
checks just the neighbors of that key. For example, `I wamma` becomes
`I wanna` at the space. If only one tap arrived, as in `I wama`, the ranker
requires a matching informal phrase and an exact match outside the pair.
Both checks skip words in either list and words the primary dictionary accepts.

When Portuguese is primary, the ranker also checks the words before a
lowercase, unaccented word. A matching rule can promote an accent variant
from the Portuguese list above the frequency threshold. For example,
`minha avo` gives `minha avó` and `meu avo` gives `meu avô`. The rules can
also keep the original spelling, as in `muita manha`. They stop at punctuation
and line breaks. They use no saved text or network requests.

After a determiner or `de`, the ranker can choose a form with an internal
accent, such as `um depósito`. This rule requires at least four letters,
1,000 occurrences of the accented form and a lead of 0.7 on the log10 scale
(about five times the count of the plain form). It skips likely object
pronouns in phrases such as `ela a critica`. Separate rules use short plural
subjects for `têm` and `vêm`, and first-person cues for `caí` and `incluí`.
The accented form must exist in the Portuguese list.

If these rules do not decide, the ranker looks up the previous two words
and the typed form in `PortugueseContext.tsv`. It then tries one previous
word. The table cannot change the base letters. Only grammar rules can
promote `esta` or `as`. The table can select `país` after a singular
determiner. The keyboard indexes the table with the frequency lists on
a background queue. If the file is missing, the lists still work.

The table uses [Portuguese sentences from Tatoeba](https://tatoeba.org/en/downloads).
The trainer removes duplicates and one sentence shared with the keyboard
comparison. It holds out about 10% of the remaining sentences by hash.
A variant must account for at least 97% of the observations in a context.
The minimum count is 12 for words of up to three letters and 5 for longer words.
To reproduce the table, run `python3 benchmarks/autocorrect/train_context.py /path/to/por_sentences.tsv.bz2`
from `mobile`. The script checks the exact export hash and compares the
generated bytes with the bundled file. The public export changes over time.
The [source notice](../../third-party/FrequencyWords/NOTICE.md) lists contributors.

Before each automatic change, `TypingCorrection` checks that the new word is near
the typed word. It permits two slips in a word of 4 letters or more, and one in a
shorter word. Accents and apostrophes are not slips, so `licap` can become `lição`,
and `ots` can become `it's`. If the taps explain the new word, this check does not
apply. The usual checks for protected words and rejected edits still apply.

The ranker also uses closed word tables, because the subtitle lists hold every
word in small letters and split words at the apostrophe:

- `EnglishContraction` writes `don't` for `dont`. In an English text it also writes
  `wife's` for `wifes`, but only for nouns whose plural has other letters. A name
  gets its apostrophe if the form with S is about 50 times less frequent:
  `marys` becomes `Mary's`, but `americans` becomes `Americans`. A slip next to a typed
  apostrophe is repaired too: `don'y` becomes `don't`.
- `FrequencyLexicon.chatWords` keeps abbreviations such as `hj`, `mto` and `idk`.
  They never replace another word, but `obrigadao` becomes `obrigadão`.
- `ProperNames` writes the capitals of common names, places, days and brands. A name
  that is also an ordinary word, such as `rosa` or `mark`, is not in the table. The
  last word of a longer name changes the words before it: `sao paulo` becomes
  `São Paulo`. After `uma` or `meu`, `boa vista` and `porto seguro` stay as typed.
- `RudeWords` are never offered. They stay as typed.

`--settings key=value,...` changes ranker settings for one run. The dev split of v2
gave the first defaults. The values for accents, short words, missed Spaces, two
slips and errors in the lists come from sentences of Tatoeba and OpenSubtitles that
this benchmark does not use.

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

## Results (v3 test split, 2026-12-25)

iPhone Simulator, iOS 27.2, on an Apple silicon Mac. The test split has 232
typos (172 Portuguese, 60 English) and 1,220 correct words.

| Metric | pt system | pt lexicon | en system | en lexicon |
| --- | --- | --- | --- | --- |
| Typos fixed | 69.8% | 91.4% | 64.7% | 88.4% |
| Accent typos fixed | 38.5% | 100% | 35.4% | 96.9% |
| English typos fixed | 78.3% | 93.3% | 83.3% | 93.3% |
| Wrong fixes | 3.9% | 3.9% | 9.1% | 4.7% |
| Intended word offered | 72.4% | 97.4% | 69.8% | 95.7% |
| Correct words changed | 3 | 0 | 3 | 0 |
| Net per 1,000 | 10.8 | 17.5 | 8.7 | 16.7 |
| Keystroke p99 | 24.0 ms | 1.1 ms | 31.7 ms | 1.3 ms |
| Slowest keystroke | 95.4 ms | 3.7 ms | 77.0 ms | 3.4 ms |
| Keystrokes over 8.3 ms | 14.5% | 0% | 18.5% | 0% |
| List load, once | none | 133 ms | none | 135 ms |
| Memory footprint after load | 4.2 MiB | 15.1 MiB | 4.2 MiB | 15.0 MiB |

Other jobs ran on the Mac during these runs, so the times are high. On 2026-12-15
the ranker fixed 82.8% and 76.7%, with a net of 14.3 and 14.6. It offered 98.7% and
97.4% of the intended words, because the bar did not show longer words then.

We also typed 60,000 held-out Portuguese sentences without their accents, 20,000
from Tatoeba and 40,000 from OpenSubtitles. The ranker restored 94.4% and 92.8% of
the accents. The version of 2026-12-15 restored 69.5% and 66.5%. In the same
sentences with accents, the ranker changed 1.3 and 5.0 of 1,000 words. The earlier
version changed 0.3 and 2.2. Many of these changes repair typing errors in the
sources, but not all. If the last text was in English, the ranker restored 94.0% and
91.9% of the accents.
The tool for this test is not in the repository.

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
- The accent rules and the 34 pairs cover a limited set of words. Without a clear
  match, the ranker uses the usual scores. It can miss an implied subject
  (`Desci do trem e saí`) or a real-word slip (`Viu` for `Vou`).
- A finger near a border can make another common word, such as `on` for `in`. The
  taps change it only if the other word is much more frequent, or usual after the
  words before it.
- A rare word that no list and no dictionary has can become a similar word or two
  words: `sencientes` becomes `se cientes`. The bar shows the typed word, and a tap
  restores it.
- Short words with a missing letter cause most wrong fixes (`hje → he`,
  `mnada → nada`).
- After a text in Portuguese, the first word of an English message can change at its
  Space. The second word then repairs it, and the bar shows the typed word.
- After the first two words, the next word can change only the accent or the apostrophe
  of the word before it, or join the two words. The Apple keyboard can also change other
  letters of an earlier word.
- The writer of the messages also chose the slang, loanwords and names, so the
  clean sets have a bias. The errors are synthetic, and the sets are small: 0 of
  1,220 changed words still allows a true rate up to 0.3%.
- An item checks one word with a fresh assistant. Undo, a rejected correction, a
  change by the next word and the double-space shortcut are out of scope.

## Word completion and next-word suggestions

Use the Portuguese sentence export and the English detailed export linked in
[the data notice](../../third-party/FrequencyWords/NOTICE.md). Keep both
compressed files outside the checkout. The training script checks their hashes,
writes the two tables and prints the English contributor list for the notice.
Then `extend_predictions.py` adds words from the two subtitle files that
[`train_accents.py`](train_accents.py) names. The bar shows only the first three words
of a row. The correction uses all of them, and the row `.` for the start of a sentence.

```bash
cd mobile
out=$(mktemp -d)
python3.12 benchmarks/autocorrect/train_predictions.py "$PT_EXPORT" pt
python3.12 benchmarks/autocorrect/train_predictions.py "$EN_EXPORT" en > "$out/authors.txt"
python3.12 benchmarks/autocorrect/extend_predictions.py pt "$PT_SUBTITLES"
python3.12 benchmarks/autocorrect/extend_predictions.py en "$EN_SUBTITLES"
for lang in pt en; do
  source_file=$PT_EXPORT
  if [ "$lang" = en ]; then source_file=$EN_EXPORT; fi
  python3.12 benchmarks/autocorrect/evaluate_predictions.py "$source_file" > "$out/$lang.jsonl"
  node scripts/benchmark-autocorrect.cjs --config lexicon --language "$lang" --split test \
    --prediction-items "$out/$lang.jsonl" --out "$out/$lang"
  python3.12 benchmarks/autocorrect/evaluate_predictions.py "$out/$lang.jsonl" "$out/$lang/lexicon.suggestions.jsonl"
done
```

The evaluation uses the held-out hash partition. Each language contributes
2,000 next-word contexts and 1,000 three-letter prefixes from that partition.
The prefix targets have at least five letters. The samples can share sentences.
The score counts exact matches across all cases, including empty rows. The
keyboard offers up to three predictions after a space and two alternatives
while typing. The benchmark excludes the typed word in either position and
uses no personal history.
