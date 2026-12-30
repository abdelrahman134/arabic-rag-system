"""Write the list of common Arabic words (backend/app/understanding/common_ar.txt).

The words are the whole-word entries of the tokenizer of the embedding model, which has one entry
for a word only when that word is frequent in general text, and the words that the example
questions use in three or more groups outside a ship name. Nobody picked them by hand. They say
one thing: that the word is ordinary language, so sounding like a ship name proves nothing.

    PYTHONPATH=backend:. python scripts/common_arabic_words.py models/embedding/bge-m3/tokenizer.json
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from app.understanding.examples import load
from app.understanding.slots import extract

from eval.ssb.synthetic.build_examples import fixture_index

OUT = Path(__file__).parents[1] / "backend/app/understanding/common_ar.txt"


def main() -> None:
    vocab = json.loads(Path(sys.argv[1]).read_text("utf-8"))["model"]["vocab"]
    whole = {t[1:] for t, _ in vocab if re.fullmatch("\u2581[\u0621-\u064a]{2,}", t)}
    groups: dict[str, set[str]] = defaultdict(set)
    names: set[str] = set()
    index = fixture_index()
    for e in load():
        linked = index.link(extract(e.question))
        names |= {w for m in linked.mentions for w in m.text.split()}
        for w in re.findall("[\u0621-\u0652]+", linked.masked):
            groups[w].add(e.group)
    whole |= {w for w, g in groups.items() if len(g) >= 3 and w not in names}
    OUT.write_text("\n".join(sorted(whole)) + "\n", "utf-8")
    print(len(whole), "words")


if __name__ == "__main__":
    main()
