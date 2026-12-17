"""Generate 500 English cases from the held-out export and short chat prompts."""

import bz2
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import re
import sys

from train_context import plain
from train_predictions import ENGLISH

# Short conversational contexts absent from formal sentence collections.
INFORMAL = {
    "wanna": "Do you|I really|We|They|You|I just|Does he|Would you|I still|Do they",
    "gonna": "We are|Is she|They are|He was|You are|Are we|I was|This is|It is|Are you",
    "gotta": "I|You|We|They|You really|I just|We still|I still|You just|We just",
    "kinda": "I|It feels|You look|She was|We are|That sounds|They were|I feel|He was|This is",
    "lemme": "Hey|Just|Please|Okay|Wait|Now|First|Sure|Well|So",
    "dunno": "I|We|They|I really|I still|I honestly|I just|We still|We really|I truly",
    "sorta": "I|You|They|We|It was|It seems|He looks|She was|That sounds|I feel",
    "outta": "Get|I am|We are|They ran|Stay|He got|Get me|Take it|She ran|Keep",
    "yeah": "Oh|Well|So|I guess|But|And|Um|He said|She said|I said",
    "okay": "Is it|Are you|Sounds|That is|We are|It was|Looks|I feel|That seems|She is",
}

KEYS = {
    c: (i + offset, row)
    for row, (letters, offset) in enumerate(
        [("qwertyuiop", 0), ("asdfghjkl", 0.5), ("zxcvbnm", 1.5)]
    )
    for i, c in enumerate(letters)
}


def cases(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() != ENGLISH:
        raise ValueError("Use the pinned English export")
    rng = random.Random(445)
    rows = []
    counts = Counter()

    def add(context, word, kind):
        typed = word
        if kind != "clean":
            positions = [
                i
                for i in range(len(word) - 1)
                if (word[i] == word[i + 1]) == (kind == "double")
            ]
            if not positions:
                return
            i = rng.choice(positions)
            if kind == "swap":
                typed = word[:i] + word[i : i + 2][::-1] + word[i + 2 :]
            elif kind == "omit":
                typed = word[:i] + word[i + 1 :]
            else:
                x, y = KEYS[word[i]]
                near = [
                    c
                    for c, (a, b) in KEYS.items()
                    if 0 < (x - a) ** 2 + (y - b) ** 2 <= 1.25
                ]
                size = 2 if kind == "double" else 1
                typed = word[:i] + rng.choice(near) * size + word[i + size :]
        counts[kind] += 1
        rows.append(
            dict(
                id=f"eng{len(rows):03}",
                context=context,
                typed=typed,
                intended=word,
                separator=" ",
                kind=kind,
                set="clean" if word == typed else "typo",
            )
        )

    for word, prefixes in INFORMAL.items():
        for prefix, kind in zip(
            prefixes.split("|"),
            ["clean"] * 3
            + ["neighbor"] * 3
            + ["swap", "omit"]
            + ["double" if re.search(r"(.)\1", word) else "neighbor"] * 2,
            strict=True,
        ):
            add(prefix + " ", word, kind)
    assert len(rows) == 100
    goals = counts + Counter(double=100, neighbor=100, swap=50, omit=50, clean=100)
    seen = set(INFORMAL)
    with bz2.open(source, "rt", encoding="utf-8") as lines:
        for line in lines:
            sentence = line.split("\t")[2]
            key = plain(" ".join(re.findall(r"[^\W\d_]+", sentence.lower())))
            digest = hashlib.sha256(key.encode()).hexdigest()
            if int(digest[:8], 16) % 10 or int(digest[8:10], 16) > 40:
                continue
            words = sentence.split()
            for pos, word in enumerate(words[1:9], 1):
                if word in seen or not re.fullmatch("[a-z]{4,9}", word):
                    continue
                context = " ".join(words[:pos]) + " "
                if not re.fullmatch("[A-Za-z ]+ ", context):
                    continue
                pending = list((goals - counts).keys())
                if re.search(r"(.)\1", word) and "double" in pending:
                    kind = "double"
                else:
                    other = [k for k in pending if k != "double"]
                    if not other:
                        continue
                    kind = rng.choice(other)
                add(context, word, kind)
                seen.add(word)
                break
            if counts == goals:
                break
    assert len(rows) == 500
    # Do not reuse a completed input from the older keyboard benchmark.
    old = Path(__file__).with_name("items.pt-BR.v3.jsonl")
    previous = {
        (r["context"], r["typed"])
        for r in map(json.loads, old.read_text().splitlines())
    }
    replacements = iter(
        ["We missed the ferry", "My kettle is whistling", "Please bring muffins"]
    )
    for row in rows:
        if (row["context"], row["typed"]) in previous:
            assert row["set"] == "clean"
            prefix, word = next(replacements).rsplit(" ", 1)
            row.update(context=prefix + " ", intended=word, typed=word)
        row["tag"] = "informal" if row["intended"] in INFORMAL else "general"
    inputs = {(row["context"], row["typed"]) for row in rows}
    assert len(inputs) == len(rows) and inputs.isdisjoint(previous)
    rng.shuffle(rows)
    yield from rows


if __name__ == "__main__":
    for case in cases(Path(sys.argv[1])):
        print(json.dumps(case))
