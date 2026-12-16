#!/usr/bin/env python3
"""Read an emitted page SVG and return the facts the index files are built from.

The SVG is authoritative (FORMAT.md §10.9): every index value here is read out
of the shipped page, never out of a pipeline-internal cache. That is what makes
the checker's cross-reference test meaningful — if the two disagreed, the index
would be wrong and nothing would notice.

One exception, by design (2026-09-04): a production page carries `data-wid`
and `data-uthmani` only. The four derived text forms — rasm, imlaei, search,
qpc — are a text index, not geometry, and ship once, here, from the same word
cache and the same derivations the emitter uses (`text_forms`). The SVG still
rules where the two meet: the cache's uthmani must equal the page's
`data-uthmani` for every word, or the build stops.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET

from bundle_geom import IDENTITY, mat_mul, parse_transform, path_extremes, union

ROOT = os.environ.get("QSVG_ROOT") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
SVGNS = "{http://www.w3.org/2000/svg}"

TEXT_FIELDS = ("uthmani", "rasm", "imlaei", "search", "qpc")
HIZB_PREFIX = "\u06de\u00a0"       # bundle_letters.HIZB_PREFIX: the sign, a no-break space


def text_forms(page, cache_dir=None):
    """{wid: {uthmani, rasm, imlaei, search, qpc}} for one page, from the
    verified word cache, derived exactly as the dev profile writes them
    inline: rasm = quran_meta.rasm(uthmani), search = quran_meta.rasm(imlaei)
    (FORMAT.md §6.1)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import assign_words
    import quran_meta
    cache_dir = cache_dir or os.path.join(ROOT, ".cache", "words")
    out = {}
    # The word source (quran.com's page layout) disagrees with the print about
    # which words sit on 25 pages (CLAUDE.md "Juz 30"); the pipeline repairs
    # page membership from the artwork's own markers, so an emitted page can
    # hold a word the cache files under its neighbour (p120 holds 5:77:1,
    # cached on p121). Never by more than one page: read the neighbours too.
    for pg in (page - 1, page, page + 1):
        if not 1 <= pg <= 604:
            continue
        for words in assign_words.page_words(pg, cache_dir).values():
            for w in words:
                wid = "%d:%d:%d" % (w["surah"], w["ayah"], w["pos"])
                out[wid] = {"uthmani": w["uthmani"],
                            "rasm": quran_meta.rasm(w["uthmani"]),
                            "imlaei": w["imlaei"],
                            "search": quran_meta.rasm(w["imlaei"]),
                            "qpc": w.get("qpc_out") or w.get("qpc") or None}
    return out


def _tag(e):
    return e.tag[len(SVGNS):] if e.tag.startswith(SVGNS) else e.tag


def _box_of(el, M):
    """Tight box of every <path d> under `el`, in the frame reached by M.

    Transforms are composed all the way down, INCLUDING a transform on the
    <path> itself: 6,700-odd paths carry one (the emitter's frame compensation
    for ink moved between lines), and ignoring it puts the box in the wrong
    place — caught on p144 `6:125:9`, whose box was 8.4 units short until the
    path transform was applied.
    """
    box = None
    stack = [(el, M)]
    while stack:
        node, frame = stack.pop()
        for child in node:
            f = frame
            tr = child.get("transform")
            if tr:
                f = mat_mul(parse_transform(tr), frame)
            if _tag(child) == "path":
                d = child.get("d")
                if d:
                    box = union(box, path_extremes(d, f))
            else:
                stack.append((child, f))
    return box


_HIZB_MARK = re.compile(r'<g class="(?:hizb-mark|division-mark)"([^>]*)>')
_ATTR = re.compile(r'([\w:-]+)="([^"]*)"')


def division_marks(path):
    """The DRAWN rosettes (۞) of a page: a layer of its own, 199 in the mushaf against 240
    rubʿ BOUNDARIES. The 41 boundaries without one all fall on an ayah 1, where the surah
    header stands in its place. v1.0.0–v1.1.2 publish this list in index/divisions.json.

    Read from the text, not the tree walk: in a letter build the rosette's group is the first
    child of a word, which the walk does not descend into. The attributes are CONTEXT, not
    series: `data-nisf` is the half (1 or 2), not the 1..60 ordinal `data-nisf-start` carries."""
    out = []
    for m in _HIZB_MARK.finditer(open(path, encoding="utf-8").read()):
        a = dict(_ATTR.findall(m.group(1)))

        def num(*names):
            for n in names:
                if a.get(n) is not None:
                    return int(a[n])
            return None
        out.append({
            "ayah": a.get("data-aid", a.get("data-ayah-key")),
            "rub": num("data-rub", "data-rubu-al-hizb"),
            "rub_in_hizb": num("data-rub-in-hizb", "data-rubu-al-hizb-in-hizb"),
            "half": num("data-nisf"),
            "hizb": num("data-hizb"),
            "juz": num("data-juz"),
        })
    return out


def read_page(path, page):
    """Return a dict of everything the index needs from one page SVG.

    Boxes are in **viewBox units** — the page frame and the line frame are both
    applied — so a consumer can overlay them on the rendered page directly.
    """
    root = ET.parse(path).getroot()
    view_box = root.get("viewBox")

    words = []          # in document order == reading order (FORMAT §5.4)
    lines_seen = []
    marks = 0
    surahs = []
    ayat = []           # aid, in document order, first appearance
    seen_aid = set()
    divisions = {}      # aid -> {juz|hizb|nisf|rub: n} for divisions starting here

    def walk(el, M):
        nonlocal marks
        for child in el:
            t = _tag(child)
            if t != "g":
                continue
            cls = child.get("class") or ""
            N = M
            tr = child.get("transform")
            if tr:
                N = mat_mul(parse_transform(tr), M)
            if cls == "word":
                wid = child.get("data-wid")
                rec = {"wid": wid, "line": cur_line[0],
                       "aid": wid.rsplit(":", 1)[0],
                       # the global word id (FORMAT §6.1); None if a page
                       # predates it, and the checker then fails the bundle
                       "w": int(child.get("data-w")) if child.get("data-w") else None}
                for f in TEXT_FIELDS:
                    rec[f] = child.get("data-" + f)
                rec["box"] = _box_of(child, N)
                # the letter layer (v1.2.0): how many <g class="letter"> the word holds and
                # how many of them are an honest unsplit gap. Zero on a word-level page, and
                # the index writes neither field then (build_bundle --letters).
                rec["letters"] = rec["unsplit"] = 0
                for node in child.iter():
                    if node.get("data-kind") == "mark" \
                            and not node.get("data-mark-part"):
                        marks += 1
                    if _tag(node) == "g" and node.get("class") == "letter":
                        rec["letters"] += 1
                        if node.get("data-unsplit") == "1":
                            rec["unsplit"] += 1
                words.append(rec)
                if rec["aid"] not in seen_aid:
                    seen_aid.add(rec["aid"])
                    ayat.append(rec["aid"])
                continue
            if cls == "line":
                cur_line[0] = int(child.get("data-line"))
                lines_seen.append(cur_line[0])
            if cls == "ayah":
                # the four division attributes repeat on every fragment of the
                # ayah (FORMAT §6.2), so first writer wins and the rest agree
                got = {k: int(child.get("data-%s-start" % k))
                       for k in ("juz", "hizb", "nisf", "rub")
                       if child.get("data-%s-start" % k) is not None}
                if got:
                    divisions.setdefault(child.get("data-aid"), got)
            if cls in ("surah-name", "basmalah"):
                sid = child.get("data-sid")
                if cls == "surah-name" and sid:
                    surahs.append(int(sid))
            walk(child, N)

    cur_line = [None]
    walk(root, IDENTITY)

    # production pages: fill the four forms the page does not carry, and
    # prove the cache and the page agree on the one they share
    if any(w[f] is None for w in words for f in TEXT_FIELDS):
        forms = text_forms(page)
        for w in words:
            rec = forms.get(w["wid"])
            if rec is None:
                raise RuntimeError("page %d: %s is on the page but not in the "
                                   "word cache" % (page, w["wid"]))
            if w["uthmani"] != rec["uthmani"] and w["uthmani"] == HIZB_PREFIX + rec["uthmani"]:
                # the bundle wrote the hizb sign into this word's text (bundle_letters.hizb_link):
                # the display forms carry it, the folded keys (rasm, search) do not
                rec = dict(rec, **{f: HIZB_PREFIX + rec[f] for f in ("uthmani", "imlaei", "qpc")
                                   if rec.get(f)})
            if w["uthmani"] != rec["uthmani"]:
                raise RuntimeError("page %d: %s data-uthmani %r != cache %r"
                                   % (page, w["wid"], w["uthmani"], rec["uthmani"]))
            for f in TEXT_FIELDS:
                if w[f] is None:
                    w[f] = rec[f]

    # every surah with ink on the page, not only those whose banner is here
    page_surahs = sorted({int(a.split(":")[0]) for a in seen_aid})

    return {
        "page": page,
        "view_box": view_box,
        "lines": sorted(set(lines_seen)),
        "words": words,
        "marks": marks,
        "ayat": ayat,
        "surahs": page_surahs,
        "banners": sorted(set(surahs)),
        "divisions": divisions,
        "division_marks": division_marks(path),
    }


def read_page_n(args):
    """ProcessPool entry point: (dir, page) -> record."""
    d, page = args
    return read_page(os.path.join(d, "%03d.svg" % page), page)
