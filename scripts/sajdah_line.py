#!/usr/bin/env python3
"""The words under each sajdah line are those of the print.

tools/bundles/<mushaf>.sajdah_line.tsv has one row for each of those words: the page and the word key.
They were read from the print of that mushaf, and quran-text holds the record (sources/signs/<mushaf>.csv).

    python3 scripts/sajdah_line.py <bundle.tar.gz> [...]    compare bundles with the record of their mushaf

`name_words()` names the words of the record that a bundle leaves out. `problems()` compares the `signs`
of the index and the `data-sign-word` of the drawn lines with the record.
"""
import json, re, sys, tarfile
from collections import Counter
from pathlib import Path

BUNDLES = Path(__file__).resolve().parents[1] / "tools" / "bundles"
LINE = re.compile(r'<path\b[^>]* data-mark="sajdah_line"[^>]*>')
WORDS = re.compile(r'(?<= data-sign-word=")[^"]*')
NUMBER = re.compile(r' data-sign="(\d+)"')
SIGN = {"kind": "sajdah_line", "side": "after", "sign": "\u06e4"}


def read(path):
    """[(page, word key)]"""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    if lines[0] != "page\tword_key":
        sys.exit(f"{path}: not a list of words")
    return [(f"{int(page):03}", key) for page, key in (line.split("\t") for line in lines[1:])]


def order(key):
    return [int(n) for n in key.split(":")]


def name_words(files, record):
    """Add the words of the record that the bundle does not name. Returns how many.

    The word gets the sign in the index, and the line of its ayah gets its key. No drawing changes.
    """
    added = 0
    for page, key in record:
        name, index = f"pages/{page}.svg", f"index/by-page/{page}.json"
        text, svg = files[index].decode(), files[name].decode()
        data = json.loads(text)
        word = next((w for w in data["words"] if w["word_key"] == key), None)
        if word is None:
            sys.exit(f"{key} is not on page {page}")
        if SIGN in word.get("signs", ()):
            continue
        ayah = key.rpartition(":")[0] + ":"
        lines = [t for t in LINE.findall(svg) if any(k.startswith(ayah) for k in WORDS.search(t)[0].split())]
        if "signs" in word or len(lines) != 1 or NUMBER.search(lines[0])[1] != "0":
            sys.exit(f"{key}: cannot tell its sajdah line")
        word["signs"] = [dict(SIGN)]
        keys = sorted([*WORDS.search(lines[0])[0].split(), key], key=order)
        files[name] = svg.replace(lines[0], WORDS.sub(" ".join(keys), lines[0], count=1)).encode()
        files[index] = (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                        + text[len(text.rstrip()):]).encode()
        added += 1
    return added


def problems(files, record):
    """What differs from the record, in the index and on the pages."""
    named, drawn, out = [], [], []
    for name in sorted(n for n in files if n.startswith("pages/")):
        page = name[6:9]
        words = {w["word_key"]: w for w in json.loads(files[f"index/by-page/{page}.json"])["words"]}
        named += [(page, k) for k, w in words.items() for s in w.get("signs", ()) if s["kind"] == "sajdah_line"]
        for tag in LINE.findall(files[name].decode()):
            number, keys = int(NUMBER.search(tag)[1]), WORDS.search(tag)[0].split()
            drawn += [(page, k) for k in keys]
            if keys != sorted(keys, key=order):
                out.append(f"page {page}: the words of the line are not in reading order")
            for key in keys:
                signs = words.get(key, {}).get("signs", [])
                if number >= len(signs) or signs[number] != SIGN:
                    out.append(f"{key}: sign {number} is not the sajdah line")
    for what, have in (("the index", named), ("the page", drawn)):
        have, want = Counter(have), Counter(record)
        out += [f"{key}, page {page}: in the print, not in {what}" for page, key in want - have]
        out += [f"{key}, page {page}: in {what}, not in the print" for page, key in have - want]
    return out


def main():
    bad = 0
    for path in sys.argv[1:]:
        with tarfile.open(path) as tar:
            files = {m.name.partition("/")[2]: tar.extractfile(m).read() for m in tar if m.isfile()}
        record = read(BUNDLES / f"{json.loads(files['VERSION.json'])['edition']}.sajdah_line.tsv")
        found = problems(files, record)
        bad += len(found)
        print(f"{path}: {len(record)} words under a sajdah line in the print, {len(found)} differences")
        for line in found[:20]:
            print(f"  {line}")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
