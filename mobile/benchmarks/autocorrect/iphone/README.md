# Compare Apple autocorrect with Clarify on an iPhone

Use a dedicated test iPhone with a temporary profile. The Apple keyboard can
learn from the test words. Keep personal profiles and documents out of the run.
Do not reset a personal keyboard dictionary.

## Prepare the phone

1. Connect the unlocked test iPhone to Xcode. Use iOS 17 or later, Developer
   Mode and a development team that can sign both the host and the test runner.
   Note the device identifier in Xcode and the team ID.
2. On the test phone, enable Auto-Correction. Install the Apple US English
   and Brazilian Portuguese keyboards with the standard QWERTY layout.
   Disconnect any hardware keyboard. The host blocks keyboard extensions
   and requests the selected language. The test checks it after each word.
3. Record the model, iOS version, keyboard settings and run order. Use the same
   phone for both languages. Keep a separate temporary profile for a scored
   run if you need to exclude learning from earlier trials.

## Run the test

From this directory, use Ruby with the xcodeproj gem, Node and Xcode. Each
command below generates a separate temporary project. Start with one language.

```sh
ruby prepare.rb en-US smoke
ruby prepare.rb pt-BR smoke
```

Open the printed project in Xcode. Select the development team for both targets
and check that Xcode can provision them. Quit Xcode after it saves the project.
Run the command below with the path and identifiers for that project and phone.

```sh
bash run.sh "/path/to/Comparison.xcodeproj" "DEVICE_ID" "TEAM_ID"
```

Watch the first four words. Check that the Apple keyboard appears and the
test taps each key and the space bar. If Apple makes no corrections, verify
Auto-Correction with a familiar typo in the test host before you use the scores.
A successful test alone cannot confirm the system setting.

Replace `smoke` with `sample` for 20 typos and 20 correct words per language.
Use `all` for all eligible words. Choose the size before comparing results.
The smaller runs overlap the larger runs. Do not combine their counts.

To test English typing, use Python 3.12 and the same English Tatoeba export
as the [prediction model](../README.md). The generator verifies the file hash.

```sh
python3.12 ../english_typing.py /path/to/eng_sentences_detailed.tsv.bz2 | ruby prepare.rb en-US typing
```

This set has 370 typing errors and 130 correct words. It includes 100 short
informal prompts. The other cases use the held-out partition and three new
prompts to avoid duplicate inputs from v3. The test deliberately includes
112 errors where both taps on a repeated letter hit the same nearby key.
Report those separately. The overall rate depends on this mix of errors.
Keep the original `I wamma` example outside the score.

The runner prints the log path and scores one complete run. Keep the log
and its adjacent items.json together outside the repository. To score it again,
run `node score-run.cjs /path/to/items.json /path/to/run.log`. If a key,
language, text prefix or separator check fails, inspect the log and repeat the
run after you correct the setup. The runner does not change Settings.

## Check the setup in Simulator

Generate a smoke project as above. Use a test simulator with the matching
Apple keyboard. Open Apple's Device Hub on the Mac and select the simulator.
On Xcode 27, starting a simulator from an automation tool alone can leave
the keyboard below the screen. Use the simulator identifier in the command
below. This run does not require a signing team.

```sh
bash run.sh "/path/to/Comparison.xcodeproj" "SIMULATOR_ID" --simulator
```

If the test reports an offscreen keyboard, check the text field in Simulator.
Disconnect the hardware keyboard and show the software keyboard before you
repeat the test. The accessibility tree can list hidden keys and report
visible keys as unavailable. On Simulator the test checks that each key
fits inside the app window and taps its center. It checks the typed word
before tapping space. Keep simulator scores separate from physical iPhone
scores.

## Interpret the results

The [v3 test set](../README.md#items) supplies synthetic words and the text
before each word. Only lowercase ASCII words followed by a space qualify.
This avoids shift, accent menus and punctuation keyboards. The full selection
has 107 typos and 466 correct words in Portuguese and 40 typos and 351 correct
words in English. Compare only results from the same selection.

The test starts the host once per batch of up to 40 words. For each word it
creates a fresh field, sets the context and taps the Apple keys. It checks the
text before space and reads it again after space. The field
requests autocorrection with automatic capitalization and inline prediction off.
Clarify runs its shipped TypingAssistant on the same phone with the same context,
word and space. It uses both bundled lists with the selected language first.
The [scorer](../score.cjs) counts fixes, wrong replacements, misses and changes
to correct words. The run measures automatic word replacement. It cannot
measure suggestion quality, human tap errors, typing speed or the installed
Clarify extension. Apple can retain learned words across host launches.

## Contextual accents, 2026-12-16

We ran the same 964 items twice on the iPhone 18 Pro simulator with iOS 27.2,
first in US English and then in Brazilian Portuguese. Both runs used the Apple
keyboard with Auto-Correction on. The Apple totals were the same in both runs.

| Measure | Clarify before | Clarify with context | Apple |
| --- | ---: | ---: | ---: |
| Missing accents fixed in Portuguese | 26/38 | 36/38 | 38/38 |
| All Portuguese typos fixed | 80/107 | 90/107 | 83/107 |
| English typos fixed | 37/40 | 37/40 | 34/40 |
| Wrong replacements of typos | 5/147 | 5/147 | 14/147 |
| Correct words changed | 0/817 | 0/817 | 4/817 |

The accent cases are part of the Portuguese total. We reviewed the earlier
errors when designing the rules. These results measure the change on known
examples. Use new sentences to estimate accuracy on other text.
