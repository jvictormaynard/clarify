"""Add the subtitles to the next-word tables of train_predictions.py.

The prediction bar shows the first three words of a row, and these stay. The
correction uses all of them, so a Portuguese row gets more words, up to 32. In both
tables the row "." has the usual first words of a sentence.

Usage: python3 extend_predictions.py <pt|en> <source part> [--check]
The source part is the file that train_accents.py uses.
"""

from collections import Counter, defaultdict
import re
import sys

from train_accents import checked, held_out, lines
from train_context import DATA
from train_predictions import BLOCK

SHOWN, MOST = 3, 32


def count(texts, contexts, words):
    """The words after each context, and the first words of the sentences."""
    following, first = defaultdict(Counter), Counter()
    for text in texts:
        for sentence in re.split(r"(?<=[.!?]) +", text):
            if match := re.match(r"[^\W\d_]+", sentence):
                first[match.group().lower()] += 1
        for clause in re.split(r"[^\w ]+", text):
            tokens = clause.lower().split()
            for at, word in enumerate(tokens[1:], 1):
                for context in (tokens[at - 1], " ".join(tokens[max(0, at - 2) : at])):
                    if context in contexts and word in words:
                        following[context][word] += 1
    return following, first


def extended(row, counts):
    """The row, and then the other words that came at least three times."""
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    others = [w for w, n in ranked if n >= 3 and w not in row and w not in BLOCK]
    return (row + others)[:MOST]


if __name__ == "__main__":
    language, source = sys.argv[1:3]
    path = DATA / f"NextWords-{language}.tsv"
    dictionary = DATA / f"{'pt_br' if language == 'pt' else 'en'}_50k.txt"
    listed = {row.split()[0] for row in dictionary.read_text("utf-8").splitlines()}
    words = {word for word in listed if word.isalpha()}
    table = path.read_text("utf-8")
    rows = {k: v.split(" ") for k, v in (r.split("\t") for r in table.splitlines())}
    rows.pop(".", None)
    texts = (t for t in lines(checked(language, source)) if not held_out(t))
    following, first = count(texts, rows if language == "pt" else {}, words)
    if language == "pt":
        rows = {k: extended(row[:SHOWN], following[k]) for k, row in rows.items()}
    rows["."] = extended([], {word: n for word, n in first.items() if word in words})
    text = "".join(sorted(f"{k}\t{' '.join(row)}\n" for k, row in rows.items()))
    if "--check" not in sys.argv:
        path.write_text(text, "utf-8")
    elif text != table:
        raise SystemExit("Generated rows differ from the bundled table.")
    print(f"{len(rows)} rows.")
