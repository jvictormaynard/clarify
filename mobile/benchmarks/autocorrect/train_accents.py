"""Train the weights that choose between two words such as "e" and "é", or "its" and "it's".

Usage: python3 train_accents.py <pt|en> <the first 240,000,000 bytes of its source> [--check]
"""

from collections import defaultdict
import hashlib
from itertools import chain
from math import exp, log, sqrt
from pathlib import Path
import re
import sys
import zlib

from train_context import DATA, plain

SOURCE = "https://object.pouta.csc.fi/OPUS-OpenSubtitles/v2018/mono/"
# The file, the SHA-256 of its first part and the pairs of words.
LANGUAGES = {
    "pt": (
        "pt_br.txt.gz",
        "f91e8e7c536d2968abaaad0fcfeeba5465b8307b169b65f611dc1e8df48a3cbd",
        "a/à ai/aí as/às bebe/bebê da/dá de/dê e/é esta/está estas/estás faca/faça "
        "facas/faças ira/irá le/lê ma/má marco/março mas/más metro/metrô nos/nós "
        "pais/país por/pôr que/quê seria/séria to/tô vira/virá",
    ),
    "en": (
        "en.txt.gz",
        "aed2d2b25e63e76d9b7f4cec94222fa16742c77d19947c5ab73921dceff5ee92",
        "hell/he'll id/I'd ill/I'll its/it's lets/let's shed/she'd shell/she'll "
        "wed/we'd well/we'll were/we're",
    ),
}
# Many subtitles have the error "it's own", and a chat leaves the comma of "Hell, yeah" out.
FIXES = [
    (re.compile(r"\b([Ii]t)'(s own\b)"), r"\1\2"),
    (re.compile(r"\b([Hh]ell|[Ww]ell), (yeah|yes|no)\b"), r"\1 \2"),
]
LINE = re.compile(r"[A-ZÀ-Ý][A-Za-zÀ-ÿ0-9 ,.!?;:'\-]{9,110}")
MOST = 800_000  # samples for one word
LEAST = 20  # smaller weights change nearly no decision


def checked(language, path):
    """The path, if the file is the right part of the source."""
    file, part, _ = LANGUAGES[language]
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != part:
        raise SystemExit(f"Expected the first 240,000,000 bytes of {SOURCE}{file}")
    return path


def lines(source):
    """Clean lines, each one once. Lines in capitals or with stage marks stay out."""
    stream, rest, seen = zlib.decompressobj(31), b"", set()
    with open(source, "rb") as file:
        while block := file.read(1 << 20):
            *full, rest = (rest + stream.decompress(block)).split(b"\n")
            for raw in full:
                line = raw.decode("utf-8", "ignore").strip().replace("’", "'")
                if (
                    LINE.fullmatch(line)
                    and line.count(" ") >= 2
                    and not line.isupper()
                    and sum(c.isalpha() for c in line) > 0.6 * len(line)
                    and not re.search(r"--| -|- |\.\.", line)
                    and line not in seen
                ):
                    seen.add(line)
                    yield line


def held_out(line):
    return hashlib.md5(line.encode()).digest()[0] % 8 == 1


def fixed(line):
    for error, text in FIXES:
        line = error.sub(text, line)
    return line


def clauses(line):
    """The words of each clause, and the marks before and after it."""
    for match in re.finditer(r"[\w\-' ]+", line):
        words = [w for w in match.group().split() if any(c.isalnum() for c in w)]
        if words:
            yield words, mark(line[: match.start()][-1:]), mark(line[match.end() :][:1])


def mark(character):
    return "," if character in (",", ";", ":") else "?" if character == "?" else "."


def key(word):
    return "0" if word[0].isdigit() else plain(word.lower())


def evidence(words, at, before, after):
    """What the words around show. AccentModel in LexiconRanker.swift does the same."""
    earlier = [key(w) for w in words[max(0, at - 8) : at]]
    last = earlier[-1] if earlier else before
    left = ["<" + last, "<" + (earlier[-2] if len(earlier) > 1 else ".") + " " + last]
    if earlier:
        left += ["<*" + last[-n:] for n in (2, 3) if len(last) > n]
        left += sorted({"~" + w for w in earlier[:-1]})
        left += ["<^"] * words[at - 1][0].isupper()
    if at + 1 == len(words):
        return left, [">" + after]
    following = key(words[at + 1])
    right = [">" + following]
    right += [">*" + following[-n:] for n in (2, 3) if len(following) > n]
    return left, right + [">^"] * words[at + 1][0].isupper()


def samples(texts, pairs):
    back = {**{w: w for w in pairs}, **{a.lower(): w for w, a in pairs.items()}}
    data, names = defaultdict(list), {}
    for words, before, after in chain.from_iterable(map(clauses, texts)):
        for at, token in enumerate(words):
            word = back.get(token.lower())
            if word and len(data[word]) < MOST:
                # The same text once in memory: "names" returns the first copy.
                left, right = (
                    [names.setdefault(name, name) for name in side]
                    for side in evidence(words, at, before, after)
                )
                data[word].append((left, right, token.lower() != word))
    return data


def fit(rows, rate=0.3, rounds=3):
    """Logistic regression with FTRL-Proximal, which leaves weak evidence out."""
    total, square, weight = defaultdict(float), defaultdict(float), {}
    least = rounds * (2 + len(rows) / 100_000)
    for _ in range(rounds):
        for left, right, accent in rows:
            # The keyboard decides before it knows the next word, and again after it.
            for names in (["*", *left, *right], ["*", *left, ">"]):
                score = sum(weight.get(name, 0) for name in names)
                error = (1 / (1 + exp(-max(-30, min(30, score)))) - accent) / 2
                for name in names:
                    old = square[name]
                    square[name] = old + error * error
                    root = sqrt(square[name])
                    step = (root - sqrt(old)) / rate
                    total[name] += error - step * weight.get(name, 0)
                    value, limit = total[name], 0 if name == "*" else least
                    if abs(value) <= limit:
                        weight.pop(name, None)
                    else:
                        value -= limit if value > 0 else -limit
                        weight[name] = -value * rate / (1 + root)
    return weight


def table(data, pairs):
    """One row for each weight: the plain word, the evidence and 100 * log10 of odds."""
    for word, accent in sorted(pairs.items()):
        weights = {
            name: round(100 * value / log(10))
            for name, value in fit(data[word]).items()
        }
        yield f"{word}\t={accent}\t{weights.pop('*')}\n"
        for name, weight in sorted(weights.items()):
            if abs(weight) >= LEAST:
                yield f"{word}\t{name}\t{weight}\n"


if __name__ == "__main__":
    pairs = dict(pair.split("/") for pair in LANGUAGES[sys.argv[1]][2].split())
    source = lines(checked(*sys.argv[1:3]))
    texts = (fixed(line) for line in source if not held_out(line))
    data = samples(texts, pairs)
    text, path = "".join(table(data, pairs)), DATA / f"AccentWeights-{sys.argv[1]}.tsv"
    if "--check" not in sys.argv:
        path.write_text(text, encoding="utf-8")
    elif text != path.read_text(encoding="utf-8"):
        raise SystemExit("Generated weights differ from the bundled table.")
    print(f"{len(text.splitlines())} accent weights.")
