#!/usr/bin/env python3
"""Prove that an archive with the text and the signs separated holds what the one before it held.

    python3 scripts/verify_split.py old.tar.gz new.tar.gz --text mushaf.json

It shares no code with split_signs.py. It checks that:
- every page has the same tags in the same order, and no attribute differs but the ones of the
  text and the signs: no path changes;
- the text of every word is that of quran-text, and with its signs it is the old text;
- data-at points at the same character as before;
- data-sign is right in every word that data-sign-word names, and each sign has one drawing.
"""
import argparse, collections, json, re, sys, tarfile

TAG = re.compile(r"<[^>]+>")
ATTR = re.compile(r' ([\w:-]+)="([^"]*)"')
WORD = {"word_key", "line", "box", "text", "text_standard", "search"}
DRAWN = {"hizb": "division", "sajdah_mark": "sajdah", "sajdah_line": "sajdah_line"}  # any other mark is waqf
VERSION = re.compile(r"(?<=-words:)v[0-9.]+[0-9]|(?<=-letters:)v[0-9.]+[0-9]")


def read(path):
    with tarfile.open(path) as t:
        return {m.name.partition("/")[2]: t.extractfile(m).read().decode() for m in t
                if re.search(r"/((pages|by-page)/\d+\.|index/words\.json)", m.name)}


def check_word(old, new):
    signs = new.get("signs", [])
    before = "".join(s["sign"] + "\u00a0" for s in signs if s["side"] == "before")
    after = "".join(s["sign"] for s in signs if s["side"] == "after")
    if set(new) - {"signs"} != WORD or any(new[k] != old[k] for k in ("line", "box", "search")):
        yield "fields"
    if "signs" in new and not signs:
        yield "empty signs"
    if old["qpc"] not in (before + new["text"] + after, new["text"] + after):
        yield "text"
    if old["rasm_uthmani"] not in [b + new["text_standard"] + a for b in (before, "")
                                   for a in (after, after.replace("\u06e4", ""))]:
        yield "text_standard"


def check_signs(tag, word, words):
    """data-sign of one drawing, in its own word or in every word of data-sign-word."""
    a = dict(ATTR.findall(tag))
    kind, i = DRAWN.get(a["data-mark"], "waqf"), int(a["data-sign"])
    for key in a.get("data-sign-word", word or "").split() or [None]:
        signs = words.get(key, {}).get("signs", [])
        yield key, i, i < len(signs) and signs[i]["kind"] == kind


def check_page(old, new, before, after, bad, count):
    """old and new are the svg, before and after the word records by key."""
    x, y = TAG.findall(old), TAG.findall(new)
    if len(x) != len(y) or TAG.split(VERSION.sub("", old)) != TAG.split(VERSION.sub("", new)):
        bad.append("the tags differ")
        return
    word, open_groups, drawn = None, [], collections.Counter()
    for p, q in zip(x, y):
        a, b = dict(ATTR.findall(p)), dict(ATTR.findall(q))
        if p == "</g>":
            open_groups.pop()
        elif p.startswith("<g"):
            open_groups.append(a.get("data-word-key") or (open_groups[-1] if open_groups else None))
        word = open_groups[-1] if open_groups else None
        is_word = "data-word-key" in a
        gone = {"data-w", "data-rasm-uthmani", "data-at"} | ({"data-text"} if is_word else set())
        if ({k: v for k, v in a.items() if k not in gone}
                != {k: v for k, v in b.items() if k not in gone | {"data-sign", "data-sign-word"}}):
            bad.append(f"{word}: an attribute differs")
        if {"data-w", "data-rasm-uthmani"} & set(b) or is_word and b["data-text"] != after[word]["text"]:
            bad.append(f"{word}: the word group")
        if "data-sign" in b:
            for key, i, ok in check_signs(q, word, after):
                drawn[key, i] += 1
                if not ok:
                    bad.append(f"{key}: data-sign {i} is not the sign drawn")
                elif "data-at" in a and any(before[key]["qpc"][int(n)] != after[key]["signs"][i]["sign"]
                                            for n in a["data-at"].split()):
                    bad.append(f"{key}: data-sign {i} is another character")
            if "data-at" in b:
                bad.append(f"{word}: a sign has data-at")
        elif "data-at" in a:
            count["offsets"] += 1
            if ([before[word]["qpc"][int(n)] for n in a["data-at"].split()]
                    != [after[word]["text"][int(n)] for n in b.get("data-at", "").split()]):
                bad.append(f"{word}: data-at points at another character")
    if drawn != {(k, i): 1 for k, w in after.items() for i in range(len(w.get("signs", [])))}:
        bad.append("a sign has no drawing, or more than one")
    count["signs"] += len(drawn)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--text", required=True)
    ap.add_argument("--corrections", help="the list of texts that the old archive has wrong (tools/bundles/)")
    args = ap.parse_args()
    old, new, bad, texts, count = read(args.old), read(args.new), [], {}, collections.Counter()
    fixed = {}
    if args.corrections:
        with open(args.corrections, encoding="utf-8") as f:
            fixed = {r[0]: r[2:] for r in (line.rstrip("\n").split("\t") for line in f) if r[1] == "qpc"}
    if set(old) != set(new):
        sys.exit("the archives do not hold the same pages")
    for name in sorted(n for n in old if n.startswith("pages/")):
        index = f"index/by-page/{name[6:-4]}.json"
        a, b = json.loads(old[index]), json.loads(new[index])
        before, after = ({w["word_key"]: w for w in d.pop("words")} for d in (a, b))
        a.pop("schema_version"), b.pop("schema_version")
        for key in fixed.keys() & before.keys():
            now, wanted = fixed.pop(key)
            if before[key]["qpc"] != now:
                bad.append(f"{key}: the old text is not the one of the correction")
            before[key]["qpc"] = wanted
        if a != b or list(before) != list(after):
            bad.append(f"{index}: the page record differs")
            continue
        found = [f"{k}: {what}" for k in after for what in check_word(before[k], after[k])]
        check_page(old[name], new[name], before, after, found, count)
        bad += [f"{name} {f}" for f in found]
        texts.update((k, w["text"]) for k, w in after.items())
    with open(args.text, encoding="utf-8") as f:
        if list(texts.values()) != json.load(f)["words"]:
            bad.append("the text is not that of quran-text")
    if fixed:
        bad.append(f"corrections of words that are not there: {sorted(fixed)[:5]}")
    a, b = json.loads(old["index/words.json"]), json.loads(new["index/words.json"])
    a, b = ([dict(zip(d["fields"], r)) for r in d["rows"]] for d in (a, b))
    if [{"word_key": r["word_key"], "page": r["page"], "line": r["line"], "text": texts[r["word_key"]],
         "search": r["search"]} for r in a] != b:
        bad.append("index/words.json")
    print(f"{args.new}: {len(texts)} words, {count['signs']} signs, {count['offsets']} offsets, {len(bad)} problems")
    if bad:
        sys.exit("\n".join(bad[:20]))


if __name__ == "__main__":
    main()
