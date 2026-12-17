"""Generate bounded next-word tables from the two pinned Tatoeba exports."""

import bz2
from collections import Counter, defaultdict
import hashlib
from pathlib import Path
import re
import sys
import textwrap

from train_context import DATA, EXCLUDED, EXPORT, plain

ENGLISH = "e6e5569bfd078aed816ad7670333e4241b59373014a39783a347d232e7b4d7f3"
BLOCK = set(
    "tom mary john boston maria joão bob fuck fucking shit kill die killed sex dead murder "
    "matar morrer morto sexo merda porra caralho foda idiota stupid idiot suicide suicídio".split()
)


def train(source, language):
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != (EXPORT if language == "pt" else ENGLISH):
        raise ValueError("Check attribution and holdout before changing the export")
    dictionary = "pt_br" if language == "pt" else "en"
    words = {
        row.split()[0]
        for row in (DATA / f"{dictionary}_50k.txt").read_text().splitlines()
    }
    authors, seen = set(), set()
    counts = defaultdict(Counter)
    with bz2.open(source, "rt", encoding="utf-8") as lines:
        for line in lines:
            fields = line.rstrip().split("\t")
            sentence = fields[2]
            key = plain(" ".join(re.findall(r"[^\W\d_]+", sentence.lower())))
            digest = hashlib.sha256(key.encode()).hexdigest()
            if digest == EXCLUDED or int(digest[:8], 16) % 10 == 0 or digest in seen:
                continue
            seen.add(digest)
            if language == "en" and len(fields) > 3 and fields[3] not in ("", "\\N"):
                authors.add(fields[3])
            for clause in re.split(r"[^\w ]+", sentence):
                tokens = clause.lower().split()
                for pos, word in enumerate(tokens[1:], 1):
                    if word not in words or not word.isalpha() or word in BLOCK:
                        continue
                    for size in range(1, min(pos, 2) + 1):
                        context = " ".join(tokens[pos - size : pos])
                        counts[context][word] += 1
    rows = []
    for size in (1, 2):
        ranked = Counter(
            {k: sum(v.values()) for k, v in counts.items() if len(k.split()) == size}
        )
        for context, _ in ranked.most_common(6000):
            # The keyboard displays three predictions. English spelling can
            # also use less frequent continuations to rank nearby candidates.
            limit = 32 if language == "en" else 3
            options = [w for w, n in counts[context].most_common(limit) if n >= 3]
            if options:
                rows.append(context + "\t" + " ".join(options) + "\n")
    (DATA / f"NextWords-{language}.tsv").write_text("".join(sorted(rows)))
    if authors:
        print(textwrap.fill(", ".join(sorted(authors)), width=96))


if __name__ == "__main__":
    train(Path(sys.argv[1]), sys.argv[2])
