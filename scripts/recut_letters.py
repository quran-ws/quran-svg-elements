"""Move cuts between joined letters in the letter pages of a bundle (v5.0.1).

A list in tools/bundles/<mushaf>.recut.tsv.gz gives, for each letter whose cut moved: the page,
the word, the letter's index in the word, the SHA-256 (first 16 digits) of the body outlines it
has, and the outlines it gets. Only the `d` of those body paths changes. Where two pieces of one
letter became one, the second path goes. The words, their text, the marks and every other letter
stay byte for byte, and the ink of each word is the same: the ink is divided differently.

The outlines in the list were cut by Quran.ws on the pages of 5.0.0. Used by restamp_bundle.py.

Where two pieces were joined, a part of the old cut can stay in the outline as a spur: the outline
goes out along a line and comes back on it. A filled letter does not show it. read() stops at a
list that has one (5.0.1 had 13).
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


COMMAND = re.compile(r"([A-DF-Za-df-z])([^A-DF-Za-df-z]*)")    # e is part of a number: 1e-5
NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+)(?:e[-+]?\d+)?")
SIZE = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4}
CLOSED, LONG, THIN = 0.05, 0.4, 0.05    # in units of the path; one is about 0.11 of a page unit


def steps(d):
    """The subpaths of an outline, each closed: [[points of each command, from its start to its end]]"""
    subpaths, now, start, last = [], 0j, 0j, None

    def close():
        if subpaths and subpaths[-1] and now != start:
            subpaths[-1].append([now, start])

    for letter, rest in COMMAND.findall(d):
        kind, numbers = letter.upper(), [float(n) for n in NUMBER.findall(rest)]
        if kind == "Z":
            close()
            now, last = start, None
            continue
        size = SIZE[kind]
        if not numbers or len(numbers) % size:
            raise ValueError(f"{letter} has {len(numbers)} numbers")
        for k in range(0, len(numbers), size):
            v, o = numbers[k:k + size], now if letter.islower() else 0j
            if kind == "H":
                points = [complex(o.real + v[0], now.imag)]
            elif kind == "V":
                points = [complex(now.real, o.imag + v[0])]
            else:
                points = [o + complex(x, y) for x, y in zip(v[::2], v[1::2])]
            if kind == "S":
                points.insert(0, 2 * now - last if last is not None else now)
            if kind == "M" and k == 0:
                close()
                start = points[0]
                subpaths.append([])
            else:
                subpaths[-1].append([now, *points])
            last = points[-2] if kind in "CS" else None
            now = points[-1]
    close()
    return subpaths


def spurs(d, most=8):
    """The spurs of an outline: [(root, tip)]. A spur is a run of commands, at most `most`, that ends where
    it started, goes away from there, and encloses next to nothing. It can lie across the start point of the
    outline. A narrow tip of the print can look the same: look at the outline before you change the list."""
    found = []
    for subpath in steps(d):
        n, i = len(subpath), 0
        while i < n:
            root, points = subpath[i][0], [subpath[i][0]]
            for j in range(i, i + min(n, most)):
                points += subpath[j % n][1:]
                if abs(points[-1] - root) > CLOSED:
                    continue
                around = points + [root]
                length = sum(abs(b - a) for a, b in zip(around, around[1:]))
                area = abs(sum((a.conjugate() * b).imag for a, b in zip(around, around[1:]))) / 2
                tip = max(points, key=lambda p: abs(p - root))
                if abs(tip - root) > LONG and area < THIN * length:
                    found.append((root, tip))
                    i = j
                    break
            i += 1
    return found


def read(path):
    """page number -> [(word_key, letter index, digest before, outlines after)]. A spur stops the run."""
    todo = {}
    with gzip.open(path, "rt", encoding="utf-8") as f:
        next(f)
        for line in f:
            page, key, index, before, after = line.rstrip("\n").split("\t")
            todo.setdefault(int(page), []).append((key, int(index), before, after.split("|")))
    bad = [f"letter {index} of {key}" for changes in todo.values() for key, index, _, after in changes
           if any(spurs(d) for d in after)]
    if bad:
        raise SystemExit(f"{path}: {len(bad)} outlines go out and come back on one line: {', '.join(bad)}")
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
