"""Generate held-out inputs or score the simulator's tap-only suggestions."""

import bz2
import hashlib
import json
from pathlib import Path
import random
import re
import sys

from train_context import EXPORT, plain
from train_predictions import ENGLISH


def cases(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() not in (EXPORT, ENGLISH):
        raise ValueError("Use the pinned Tatoeba export for this language.")
    seen, pairs = set(), []
    with bz2.open(source, "rt", encoding="utf-8") as lines:
        for line in lines:
            sentence = line.split("\t")[2]
            key = plain(" ".join(re.findall(r"[^\W\d_]+", sentence.lower())))
            digest = hashlib.sha256(key.encode()).hexdigest()
            if int(digest[:8], 16) % 10 or digest in seen:
                continue
            seen.add(digest)
            words = sentence.split()
            if len(words) < 3:
                continue
            pos = 1 + int(digest[8:16], 16) % (len(words) - 1)
            word = words[pos]
            if word.isalpha() and word.islower() and words[pos - 1].isalpha():
                pairs.append((" ".join(words[:pos]) + " ", word))
            if len(pairs) == 10000:
                break
    # The first 5000 pairs were used to tune completion ranking.
    pairs = pairs[5000:]
    random.Random(109).shuffle(pairs)
    longer = [(context, word) for context, word in pairs if len(word) >= 5]
    for kind, samples in [("n", pairs[:2000]), ("c", longer[:1000])]:
        for index, (context, word) in enumerate(samples):
            yield dict(
                id=f"{kind}{index}",
                context=context,
                typed=word[:3] if kind == "c" else "",
                intended=word,
                separator=" ",
            )


def score(items, results):
    rows = list(zip(items, results, strict=True))
    for item, result in rows:
        if item["id"] != result["id"]:
            raise ValueError("The prediction file does not match these inputs.")
    for kind, label in [("n", "next word"), ("c", "completion")]:
        pairs = [
            (x["intended"], y["suggestions"])
            for x, y in rows
            if x["id"].startswith(kind)
        ]
        print(
            label,
            dict(
                total=len(pairs),
                offered=sum(bool(s) for _, s in pairs),
                first=sum(w in s[:1] for w, s in pairs),
                anywhere=sum(w in s for w, s in pairs),
            ),
        )


if __name__ == "__main__":
    if len(sys.argv) == 2:
        for case in cases(Path(sys.argv[1])):
            print(json.dumps(case))
    else:
        with open(sys.argv[1]) as inputs, open(sys.argv[2]) as predictions:
            score(map(json.loads, inputs), map(json.loads, predictions))
