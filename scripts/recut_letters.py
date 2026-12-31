"""Move cuts between joined letters in the letter pages of a bundle (v5.0.1).

A list in tools/bundles/<mushaf>.recut.tsv.gz gives, for each letter whose cut moved: the page,
the word, the letter's index in the word, the SHA-256 (first 16 digits) of the body outlines it
has, and the outlines it gets. Only the `d` of those body paths changes. Where two pieces of one
letter became one, the second path goes. The words, their text, the marks and every other letter
stay byte for byte, and the ink of each word is the same: the ink is divided differently.

The outlines in the list were cut by Quran.ws on the pages of 5.0.0. Used by restamp_bundle.py.
"""
import gzip, hashlib, re

TOKEN = re.compile(r"<g\b([^>]*)>|</g>|<path\b([^>]*)/>")
ATTRIBUTE = re.compile(r'([\w-]+)="([^"]*)"')


def bodies(page):
    """(word_key, letter index) -> [(start, end, d) of each body path element], in file order."""
    found, stack, word, index = {}, [], None, -1
    for m in TOKEN.finditer(page):
        if m[0] == "</g>":
            kind = stack.pop()
            if kind == "word":
                word = None
        elif m[1] is not None:
            a = dict(ATTRIBUTE.findall(m[1]))
            kind = a.get("class")
            if kind == "word":
                word, index = a["data-word-key"], -1
            elif kind == "letter" and word is not None:
                index += 1
                found[word, index] = []
            if not m[1].endswith("/"):
                stack.append(kind)
        elif stack and stack[-1] == "letter" and word is not None:
            a = dict(ATTRIBUTE.findall(m[2]))
            if a.get("data-kind") == "body":
                found[word, index].append((m.start(), m.end(), a["d"]))
    return found


def digest(outlines):
    return hashlib.sha256(" ".join(outlines).encode()).hexdigest()[:16]


def read(path):
    """page number -> [(word_key, letter index, digest before, outlines after)]"""
    todo = {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        next(f)
        for line in f:
            page, key, index, before, after = line.rstrip("\n").split("\t")
            todo.setdefault(int(page), []).append((key, int(index), before, after.split("|")))
    return todo


def recut_page(page, changes, name):
    """The page with the changes made, and the number of letters changed. A change already there stays."""
    found, edits, changed = bodies(page), [], 0
    for key, index, before, after in changes:
        have = found.get((key, index), [])
        outlines = [d for _, _, d in have]
        if outlines == after:
            continue
        if digest(outlines) != before or len(after) > len(outlines):
            raise SystemExit(f"{name}: letter {index} of {key} is not the one the list was made for")
        changed += 1
        for n, (start, end, d) in enumerate(have):
            element = page[start:end].replace(f' d="{d}"', f' d="{after[n]}"', 1) if n < len(after) else ""
            edits.append((start, end, element))
    for start, end, element in sorted(edits, reverse=True):
        page = page[:start] + element + page[end:]
    return page, changed


def recut(files, path):
    """Apply the list to the pages of a letter bundle. Returns the numbers of letters and pages changed."""
    letters = pages = 0
    for number, changes in sorted(read(path).items()):
        name = f"pages/{number:03}.svg"
        page, changed = recut_page(files[name].decode(), changes, name)
        files[name] = page.encode()
        letters += changed
        pages += changed > 0
    return letters, pages
