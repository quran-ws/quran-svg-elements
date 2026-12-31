#!/usr/bin/env python3
"""Separate the text of a word from the signs written with it, in one bundle archive (v5.0.0).

    python3 scripts/split_signs.py v4.tar.gz --text mushaf.json --pages 176 --out DIR

--text is the quran-text file of the same mushaf. The words and the signs come from it, and every
word is first compared with the `qpc` text of the archive: a difference stops the run.

Index: a word has word_key, line, box, text, text_standard, search, and signs when it has any. A
sign has kind, side and sign, in the order they are read. text_standard is the old rasm_uthmani
without its signs, for copying and for screen readers.
Pages: data-rasm-uthmani and data-w are removed and data-text is added. data-at counts from the start of the
text. The drawing of a sign has data-sign, its place in signs, in place of data-at. A drawing that
stands outside its word also has data-sign-word, the word key, or the keys of all the words that
one sajdah line covers. No path changes.
"""
import argparse, bisect, collections, json, re, sys, tarfile
from pathlib import Path

PATH = re.compile(r"<path\b[^>]*>")
TAG = re.compile(r"<g\b[^>]*>|</g>|<path\b[^>]*>")
ATTR = re.compile(r' ([\w:-]+)="([^"]*)"')
KIND = {"hizb": "division", "sajdah_line": "sajdah_line", "sajdah_mark": "sajdah"}


def dump(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def quran_text(path):
    """word key -> (text, signs)"""
    t = json.loads(Path(path).read_text(encoding="utf-8"))
    signs = collections.defaultdict(list)
    for p, i in t["marks"]:
        signs[p].append({k: t["mark_types"][i][k] for k in ("kind", "side", "sign")})
    ayahs, surahs, out = t["ayah_starts"], t["surah_starts"], {}
    for p, word in enumerate(t["words"]):
        s, a = bisect.bisect(surahs, p), bisect.bisect(ayahs, p)
        first = bisect.bisect_left(ayahs, surahs[s - 1])
        out[f"{s}:{a - first}:{p - ayahs[a - 1] + 1}"] = (
            word, sorted(signs[p], key=lambda g: g["side"] != "before"))
    return out


def attrs(tag):
    return dict(ATTR.findall(tag))


def shift(at, by):
    """data-at is one offset, or several with spaces between them."""
    return " ".join(str(int(n) - by) for n in at.split())


def sign_at(key, words, at, prefix):
    """The place in signs of the character at this offset of the old text, or None for the text."""
    text, signs = words[key]
    if at < prefix:
        return 0
    at -= prefix + len(text)
    if at < 0:
        return None
    for i, g in enumerate(signs):
        if g["side"] == "after":
            if at < len(g["sign"]):
                return i
            at -= len(g["sign"])
    sys.exit(f"{key}: offset past the end of the text")


def index_page(old, words):
    page = json.loads(old)
    for i, w in enumerate(page["words"]):
        text, signs = words[w["word_key"]]
        before = "".join(g["sign"] + "\u00a0" for g in signs if g["side"] == "before")
        after = "".join(g["sign"] for g in signs if g["side"] == "after")
        if w["qpc"] not in (text + after, before + text + after):
            sys.exit(f"{w['word_key']}: {w['qpc']!r} is not the text of quran-text")
        standard = w["rasm_uthmani"].removeprefix("\u06de\u00a0")
        tail = after.replace("\u06e4", "")  # that text never had the line over the sajdah words
        if not standard.endswith(tail):
            sys.exit(f"{w['word_key']}: the signs of {standard!r} are not those of quran-text")
        standard = standard[:len(standard) - len(tail)]
        new = {"word_key": w["word_key"], "line": w["line"], "box": w["box"], "text": text,
               "text_standard": standard, "search": w["search"]}
        if signs:
            new["signs"] = signs
        page["words"][i] = new
    return dump(page) + old[len(old.rstrip()):]


def sign_links(svg, prefix, words):
    """d of each sign drawing of a letter page -> (word key, place in signs)"""
    out, stack = {}, []
    for m in TAG.finditer(svg):
        if m[0] == "</g>":
            stack.pop()
        elif m[0].startswith("<g"):
            stack.append(attrs(m[0]).get("data-word-key") or (stack[-1] if stack else None))
        else:
            a = attrs(m[0])
            if stack and stack[-1] and "data-at" in a and "data-mark" in a:
                found = {sign_at(stack[-1], words, int(n), prefix[stack[-1]]) for n in a["data-at"].split()}
                if len(found) != 1:
                    sys.exit(f"{stack[-1]}: one path draws a sign and a letter")
                i = found.pop()
                if i is not None:
                    out[a["d"]] = (stack[-1], i)
    return out


def svg_page(svg, prefix, words, links):
    """links is sign_links of the letter page of the same print: the word page has no data-at."""
    keys = re.findall(r'<g class="word" data-word-key="([^"]+)"', svg)
    drawn, out, stack, pos = set(), [], [], 0
    for m in TAG.finditer(svg):
        tag, new = m[0], m[0]
        if tag == "</g>":
            stack.pop()
        elif tag.startswith("<g"):
            a = attrs(tag)
            stack.append(a.get("data-word-key") or (stack[-1] if stack else None))
            if "data-word-key" in a:
                new = re.sub(r' data-w="[^"]*"', "", tag)
                new = re.sub(r' data-rasm-uthmani="[^"]*"', lambda _: f' data-text="{words[stack[-1]][0]}"', new)
            elif "data-at" in a:
                new = tag.replace(f' data-at="{a["data-at"]}"', f' data-at="{shift(a["data-at"], prefix[stack[-1]])}"')
        else:
            a, key = attrs(tag), stack[-1] if stack else None
            extra = None
            if key and a["d"] in links:
                if links[a["d"]][0] != key:
                    sys.exit(f"{key}: a sign of {links[a['d']][0]} is drawn in it")
                extra = f' data-sign="{links[a["d"]][1]}"'
                drawn.add(links[a["d"]])
            elif key and "data-at" in a:
                new = tag.replace(f' data-at="{a["data-at"]}"', f' data-at="{shift(a["data-at"], prefix[key])}"')
            elif not key and a.get("data-mark") in KIND:
                kind = KIND[a["data-mark"]]
                of = [(k, i) for k in keys for i, g in enumerate(words[k][1]) if g["kind"] == kind]
                if kind == "division":
                    of = [x for x in of if x[0].rpartition(":")[0] == a["data-ayah-key"]]
                if not of or len({i for _, i in of}) != 1 or (kind != "sajdah_line" and len(of) != 1):
                    sys.exit(f"{a['data-mark']}: cannot tell its word: {of}")
                extra = f' data-sign="{of[0][1]}" data-sign-word="{" ".join(k for k, _ in of)}"'
                drawn.update(of)
            if extra:
                new = re.sub(r' data-at="[^"]*"', "", tag).replace("<path", "<path" + extra, 1)
        out += [svg[pos:m.start()], new]
        pos = m.end()
    want = {(k, i) for k in keys for i in range(len(words[k][1]))}
    if drawn != want:
        sys.exit(f"signs with no drawing, or the reverse: {sorted(want ^ drawn)[:5]}")
    return "".join(out) + svg[pos:]


def read(path):
    with tarfile.open(path) as t:
        return {m.name.partition("/")[2]: t.extractfile(m).read().decode() for m in t
                if re.search(r"/(pages|by-page)/\d+\.", m.name)}


def convert(files, letters, words, page):
    """(index, svg) of one page"""
    name = f"index/by-page/{page:03}.json"
    prefix = {w["word_key"]: 2 if w["qpc"].startswith("\u06de") else 0
              for w in json.loads(letters[name])["words"]}
    svg = f"pages/{page:03}.svg"
    return index_page(files[name], words), svg_page(files[svg], prefix, words, sign_links(letters[svg], prefix, words))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archive", help="the archive of one level")
    ap.add_argument("--letters", help="the letters archive of the same mushaf, when ARCHIVE is the words one")
    ap.add_argument("--text", required=True)
    ap.add_argument("--pages", type=int, nargs="*", help="only these pages")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    words, files = quran_text(args.text), read(args.archive)
    letters = read(args.letters) if args.letters else files
    pages = args.pages or range(1, 1 + sum(n.startswith("pages/") for n in files))
    for page in pages:
        index, svg = convert(files, letters, words, page)
        if args.out:
            for name, text in ((f"index/by-page/{page:03}.json", index), (f"pages/{page:03}.svg", svg)):
                path = args.out / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
    print(f"{args.archive}: {len(pages)} pages converted")


if __name__ == "__main__":
    main()
