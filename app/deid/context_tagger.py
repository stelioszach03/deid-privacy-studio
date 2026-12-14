"""Small structured perceptron for candidate spans, using shapes and bounded context.

There is intentionally no general word vocabulary. Features use shape, spacing,
an explicit list of non-identifying cue words, and existing NER tags.
"""

from functools import lru_cache
import json
from pathlib import Path
import re

LABELS = ("ADDRESS", "PHONE_INTL", "PERSON", "ORG", "GPE", "DATE")
STATES = ("O",) + tuple(prefix + label for label in LABELS for prefix in ("B-", "I-"))
TOKEN = re.compile(r"[^\W\d_]+|\d+|[^\s]", re.UNICODE)
CUES = frozenset(
    """
    street road lane boulevard avenue drive zip postal address apt suite unit apartment po box floor city country house
    contact phone mobile fax telephone call number tel email date name full first last born birth dob age doctor mr mrs
    ms sir dr prof dear hello hi regards signed employee patient hospital company inc ltd llc group school bank office
    in at from to by of on is was are be a an and for the as my your our his her their with that has will i he she
    lives live resides moved located here send reach deliver delivery home work business
    january february march april may june july august september october november december
""".split()
)
FILE = Path(__file__).with_name("context_weights.json")


def shape(token):
    if token.isdigit():
        return (
            "year"
            if len(token) == 4 and token.isascii() and 1900 <= int(token) <= 2099
            else "d" + str(min(10, len(token)))
        )
    if token.isalpha():
        return (
            "title"
            if token.istitle()
            else "upper"
            if token.isupper()
            else "lower"
            if token.islower()
            else "mixed"
        ) + ("1" if len(token) == 1 else "")
    return token if token in ".,+-:;#/()@_'" else "other"


def features(text, entities):
    tokens = list(TOKEN.finditer(text))
    ner = {}
    for e in entities:
        for i in range(e.start, e.end):
            ner[i] = str(e.label)
    shapes = []
    cues = []
    labels = []
    for token in tokens:
        word = token[0].casefold()
        shapes.append(shape(token[0]))
        cues.append(word if word in CUES else "")
        labels.append(ner.get(token.start(), "-"))
    padded = ["^", "^", *shapes, "$", "$"]
    result = []
    for i, token in enumerate(tokens):
        z, a, b, c, d = padded[i : i + 5]
        sep = text[tokens[i - 1].end() if i else 0 : token.start()]
        gap = "newline" if "\n" in sep else "space" if sep else "adjacent"
        keys = [
            "bias",
            f"shape:{b}",
            f"prev:{a}",
            f"next:{c}",
            f"ner:{labels[i]}",
            f"pre:{a}/{b}",
            f"post:{b}/{c}",
            f"triple:{a}/{b}/{c}",
            f"far:{z}/{d}",
            f"gap:{gap}/{b}",
            f"both:{labels[i]}/{b}",
        ]
        for j in range(max(i - 3, 0), min(i + 2, len(tokens))):
            if cues[j]:
                keys.append(f"cue:{j - i}/{cues[j]}")
            if j != i and labels[j] != "-":
                keys.append(f"neighbor:{j - i}/{labels[j]}")
        result.append(keys)
    return tokens, result


def viterbi(inputs, weights, transitions):
    """Best legal BIO path. The outside state wins exact ties."""
    import numpy as np

    if not inputs:
        return []
    n = len(STATES)
    local = np.zeros((len(inputs), n), dtype=np.float64)
    for i, keys in enumerate(inputs):
        for key in keys:
            if key in weights:
                local[i] += weights[key]
    trans = np.array(transitions, dtype=np.float64, copy=True)
    for i in range(2, n, 2):
        trans[: i - 1, i] = trans[i + 1 :, i] = -np.inf
    score = local[0].copy()
    score[2::2] = -np.inf
    back = []
    for row in local[1:]:
        grid = score[:, None] + trans
        back.append(grid.argmax(axis=0))
        score = grid.max(axis=0) + row
    path = [int(score.argmax())]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    return path[::-1]


@lru_cache(maxsize=1)
def model():
    import numpy as np

    data = json.loads(FILE.read_bytes())
    if data["states"] != list(STATES):
        raise ValueError("Unexpected BIO state layout")
    return {k: np.asarray(v, dtype=float) for k, v in data["weights"].items()}, data["transitions"]


def suggestions(text, entities):
    # Keep the general library's long-document path separate. The public
    # adapter applies a hard 6,000-codepoint ceiling before detection.
    if not text.strip() or len(text) > 6000:
        return []
    tokens, x = features(text, entities)
    path = viterbi(x, *model())
    spans = []
    i = 0
    while i < len(tokens):
        tag = path[i]
        if not tag:
            i += 1
            continue
        j = i + 1
        while j < len(tokens) and path[j] == tag + 1:
            j += 1
        start, end = tokens[i].start(), tokens[j - 1].end()
        label, value = STATES[tag][2:], text[start:end]
        if label == "PHONE_INTL":
            keep = 7 <= sum(c.isdigit() for c in value) <= 15 and not any(c.isalpha() for c in value)
        elif label == "ADDRESS":
            keep = any(c.isdigit() for c in value) and len(value) <= 180
        elif label == "DATE":
            keep = bool(re.search(r"\b(?:19|20)\d\d\b", value))
        else:
            keep = sum(c.isalpha() for c in value) >= 2 and len(value) <= 90
        if keep:
            spans.append((start, end, label))
        i = j
    return spans
