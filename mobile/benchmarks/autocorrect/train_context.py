"""Rebuild the Portuguese accent lookup table from the pinned Tatoeba export."""

import bz2
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
from pathlib import Path
import re
import sys
import unicodedata

DATA = Path(__file__).resolve().parents[2] / "third-party" / "FrequencyWords"
EXPORT = "19bb5ae862ccdbd1fd66120792b6c9d63caa691f95555390a88cb9ef02417aba"
# One normalized sentence in this snapshot overlaps the paired keyboard test.
EXCLUDED = "61066107d51b9f2029b83eed35f9293ac05b91380073524fcc1f3b2485ba6a03"


@lru_cache(maxsize=65536)
def plain(word):
    return "".join(
        c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c)
    )


def train(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() != EXPORT:
        raise ValueError(
            "Unexpected export. Check attribution and test overlap before changing snapshots."
        )
    words = {
        line.split()[0]
        for line in (DATA / "pt_br_50k.txt").read_text(encoding="utf-8").splitlines()
    }
    bases = {plain(w) for w in words if len(w) >= 2 and w != plain(w)}
    seen = set()
    counts = defaultdict(Counter)
    with bz2.open(source, "rt", encoding="utf-8") as rows:
        for line in rows:
            sentence = line.strip().split("\t", 2)[-1]
            key = plain(" ".join(re.findall(r"[^\W\d_]+", sentence.lower())))
            digest = hashlib.sha256(key.encode()).hexdigest()
            # Hold out the same 10% partition used in the original evaluation.
            if digest == EXCLUDED or digest in seen or int(digest[:8], 16) % 10 == 0:
                continue
            seen.add(digest)
            for clause in re.split(r"[^\w ]+", sentence):
                tokens = clause.split()
                for pos, word in enumerate(tokens[1:], 1):
                    base = plain(word)
                    if (
                        base not in bases
                        or not word.isalpha()
                        or not word.islower()
                        or not base.isascii()
                    ):
                        continue
                    for size in range(1, min(pos, 2) + 1):
                        prefix = " ".join(tokens[pos - size : pos]).lower()
                        counts[prefix + " " + base][word] += 1

    for key, variants in sorted(counts.items()):
        winner, count = variants.most_common(1)[0]
        base = key.split()[-1]
        minimum = 12 if len(base) <= 3 else 5
        if (
            winner in words
            and winner != base
            and count >= minimum
            and count >= 0.97 * sum(variants.values())
        ):
            yield f"{key}\t{winner}\n"


if __name__ == "__main__":
    table = "".join(train(Path(sys.argv[1]))).encode()
    if table != (DATA / "PortugueseContext.tsv").read_bytes():
        raise SystemExit("Generated context table differs from the bundled table.")
    print(f"Verified {len(table.splitlines())} Portuguese context entries.")
