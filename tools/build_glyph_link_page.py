#!/usr/bin/env python3
"""The glyph-link inspector: a mushaf page with every KFGQPC character beside its ink.

    python3 tools/glyph_link_server.py            # browse all 604, this is usually what you want
    python3 tools/build_glyph_link_page.py 3      # one page, as a standalone file

`audit_glyph_link.py` says how many characters are linked; this says WHICH, by eye. Click a
word and its KFGQPC spelling comes up character by character -- each card showing the character
and the ink the decomposition cut for it, drawn in place against the rest of the word, so what
you are looking at is the CUT and not a fragment floating on its own. Two page-wide modes
recolour every path by link status or by letter.

It also shows what `audit_letter_geometry` found, on the word in front of you rather than as a
count in a terminal: every flag on the selected word, the cards of the letters they name
outlined, and a page-wide toggle that marks every flagged word in the artwork. The page opens
on the word with the MOST agreeing checks, because several independent checks firing on one
word is this project's own standard for a defect -- on p54 that is ٱلسَّمِيعُ, where size,
reversal, dot-side and mark-orphan all land on the same ي that the ع has swallowed.

Written because everything this project has learned about its own defects, it learned from
Abdullah reading the output rather than the audit -- the p591 exchange was found that way with
three audits calling the line clean.

The page is self-contained: the SVG is inlined, so a built file opens with no server.
"""
import collections
import json
import os
import re
import sys
import unicodedata as ud

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TMPL = os.path.join(HERE, "glyph_link_page.tmpl")
LAST = 604
GEO = os.path.join(L.ROOT, "docs", "defects", "letter_geometry.json")
_GEO = None


def geometry_flags(page):
    """{wid: [{idx, ch, check, why, score}…]} — what `audit_letter_geometry` found on this page.

    Read once and kept, because the page builder is called per page and the dump is one file
    for the whole mushaf. Absent, the page simply shows no flags: the inspector is useful
    without them and must not depend on an audit having been run.
    """
    global _GEO
    if _GEO is None:
        _GEO = collections.defaultdict(lambda: collections.defaultdict(list))
        if os.path.exists(GEO):
            for f in json.load(open(GEO, encoding="utf-8")):
                _GEO[f["page"]][f["wid"]].append(
                    {k: f[k] for k in ("idx", "ch", "check", "why", "score") if k in f})
    return _GEO.get(page, {})


def word_data(page):
    """{wid: {qpc, uthmani, w, cells}} — what the inspector needs that only Python knows."""
    body = L.body_code_points()
    labels = L.qpc_mark_labels()
    flags = geometry_flags(page)
    out = {}
    for w in L.read_words(page, svg_dir=L.LETTERS_SVG)[0]:
        q = w["attrs"].get("data-qpc") or ""
        cells = []
        for i, ch in enumerate(q):
            if ch == " ":
                continue
            kind = "glyph" if ch in body else "mark"
            cells.append({"i": i, "ch": ch, "kind": kind,
                          "lab": None if kind == "glyph" else labels.get(ch),
                          "cp": "U+%04X" % ord(ch),
                          "name": ud.name(ch, "?").replace("ARABIC ", "").title()})
        out[w["wid"]] = {"qpc": q, "uthmani": w.get("uthmani") or "",
                         "w": w["attrs"].get("data-w") or "", "cells": cells,
                         "flags": flags.get(w["wid"], [])}
    return out


TYPE_REF = os.path.join(L.ROOT, ".cache", "letters", "type_ref.json")
_REF = None


def type_size(page):
    """The median word height on the page, in page units — a proxy for the type size.

    The mushaf does not set every page at one size: pages 1 and 2 carry the Fatiha and the
    opening of al-Baqara in a small block, drawn SMALLER than the rest of the book (median word
    height 11.6 and 10.2 against about 14.2 elsewhere) and filling a quarter of the page. Fitted
    to the same 345x550 frame as everything else, their text comes out half the size and the
    panel is mostly empty.
    """
    out = []
    for w in L.read_words(page, svg_dir=L.LETTERS_SVG)[0]:
        polys = [q for pa in w["paths"] if pa["kind"] == "body" and pa["d"]
                 for q in L.flatten(pa["d"])]
        if polys:
            x0, y0, x1, y1 = L.bbox(polys)
            out.append(y1 - y0)
    if not out:
        return None
    out.sort()
    return out[len(out) // 2]


def type_ref():
    """The mushaf's ordinary type size, measured rather than chosen.

    The median of the per-page medians over a spread of pages, cached. Sampled rather than read
    from all 604 because the median of 24 medians is stable to a hundredth here and the whole
    sweep costs a minute; the sample deliberately skips 1 and 2, which are the pages this
    number exists to correct.
    """
    global _REF
    if _REF is None:
        if os.path.exists(TYPE_REF):
            _REF = json.load(open(TYPE_REF))["ref"]
        else:
            vals = [v for v in (type_size(p) for p in range(3, 604, 25)) if v]
            vals.sort()
            _REF = vals[len(vals) // 2] if vals else 14.2
            os.makedirs(os.path.dirname(TYPE_REF), exist_ok=True)
            json.dump({"ref": _REF, "pages": list(range(3, 604, 25))}, open(TYPE_REF, "w"))
    return _REF


def render(page, nav=None):
    """The whole page as one self-contained HTML string.

    `nav` is {'href': a URL template with {p} for the page number, 'last': N} when the page is
    being served and can link to its neighbours; None for a standalone file, which then just
    says which page it is.
    """
    svg = open(os.path.join(L.LETTERS_SVG, "%03d.svg" % page), encoding="utf-8").read()
    # inlined into HTML: the XML declaration and the namespaced ayah:x/ayah:y are XML-only
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg).strip()
    svg = svg.replace(' xmlns:ayah="https://quranpedia.net"', "")
    svg = re.sub(r'\sayah:(x|y)="[^"]*"', "", svg)

    h = type_size(page)
    data = "window.WORDS = %s; window.PAGE = %d; window.NAV = %s; window.TYPE = %s;" % (
        json.dumps(word_data(page), ensure_ascii=False), page,
        json.dumps(dict(nav, page=page)) if nav else "null",
        json.dumps({"h": round(h, 3), "ref": round(type_ref(), 3)} if h else None))
    html = open(TMPL, encoding="utf-8").read()
    return html.replace("/*__DATA__*/", data).replace("<!--__SVG__-->", svg)


def main():
    page = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(
        L.ROOT, ".cache", "glyph-link-%03d.html" % page)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    open(out, "w", encoding="utf-8").write(render(page))
    print("wrote %s (%.1f MB)" % (out, os.path.getsize(out) / 1e6))


if __name__ == "__main__":
    main()
