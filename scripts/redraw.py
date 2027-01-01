#!/usr/bin/env python3
"""Draw some elements of a bundle's pages again, from a list.

tools/bundles/<mushaf>.redraw.tsv.gz has one row for each element: the page, the level (`words` or
`letters` for an element only that bundle has, else `both`), the first 16 characters of the SHA-256 of the
element as it is, and the element as it must be. An element is one tag.

The list is exact: each row must match one element of its page, and only the values of `d`,
`transform`, `ayah:x` and `ayah:y` may differ. An element drawn again already stays. Anything else
stops the build.
"""
import gzip, hashlib, re, sys
from collections import Counter
from pathlib import Path

TAG = re.compile(r"<[^>]*>")
DRAWN = re.compile(r'( (?:d|transform|ayah:x|ayah:y)=")[^"]+')


def key(tag):
    return hashlib.sha256(tag.encode()).hexdigest()[:16]


def read(path, level):
    """{page: {key: element}} of the rows for this level."""
    out = {}
    with gzip.open(path, "rt", encoding="utf-8", newline="\n") as f:
        if next(f) != "page\tlevel\twas\telement\n":
            sys.exit(f"{path}: not a list of elements")
        for line in f:
            page, where, was, now = line.rstrip("\n").split("\t")
            if where not in ("both", "words", "letters"):
                sys.exit(f"{path}: {where!r} is not a level")
            if where not in ("both", level):
                continue
            if out.setdefault(int(page), {}).setdefault(was, now) != now:
                sys.exit(f"{path}: page {page} has {was} twice")
    return out


def redraw_page(svg, rows, name):
    """The page with the elements of `rows` in place of the old ones, and how many were replaced."""
    found = Counter(map(key, TAG.findall(svg)))
    for was, now in rows.items():
        if found[was] + found[key(now)] != 1:
            sys.exit(f"{name}: the element for {now[:80]} is there {found[was] + found[key(now)]} times, not once")

    def swap(match):
        tag = match.group()
        now = rows.get(key(tag))
        if now is None:
            return tag
        if DRAWN.sub(r"\1~", now) != DRAWN.sub(r"\1~", tag) or not TAG.fullmatch(now):
            sys.exit(f"{name}: more than the drawing of {tag[:80]} changes")
        return now

    return TAG.sub(swap, svg), sum(found[was] for was in rows)


def redraw(files, path, level):
    """Apply the list to the pages of a bundle. Returns the number of elements and of pages."""
    rows, changed, pages = read(path, level), 0, 0
    for page, todo in rows.items():
        name = f"pages/{page:03}.svg"
        if name not in files:
            sys.exit(f"{name} is not in the bundle")
        svg, count = redraw_page(files[name].decode(), todo, name)
        files[name] = svg.encode()
        changed += count
        pages += count > 0
    return changed, pages
