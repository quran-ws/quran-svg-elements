#!/usr/bin/env python3
"""Every KFGQPC character linked to its ink, and every piece of ink to a character.

    python3 tools/audit_glyph_link.py 1 604 --jobs 32
    python3 tools/audit_glyph_link.py 3 --list        # what is unlinked on one page

The project's goal, in Abdullah's words: "our goal is simply to map the KFGQPC Word text to the
SVG, so every glyph or text element is linked to its exact visual shape" (2026-09-14), with the
criterion "each non zero width in the word should has in ink".

That is a two-sided statement and this audit tests both sides, because either alone is easy to
satisfy and worthless. Cover every character and you can still have ink belonging to nothing;
account for every path and you can still have a character no shape answers to.

  GLYPH WITHOUT INK    a character the font advances -- it stands on the line, so it is drawn --
                       with NOTHING in the file claiming its offset, or with a letter group
                       that holds no body path. This is Abdullah's criterion exactly.
  GLYPH DRAWN AS A MARK  its shape is linked, but by a mark path rather than a letter group.
                       The small waw and small ya of a pronominal suffix, and the tatweel that
                       seats a hamza: the font says they stand on the line, the cut is still
                       keyed on uthmani, which calls them marks. Linked, wrongly classed --
                       a different thing from missing, so counted apart.
  GLYPH SHARING INK    a character whose ink is present but still drawn in one group with its
                       neighbours, because the cutter could not separate that run. Linked, but
                       not yet to a shape of its own -- counted apart, because it is the
                       cutter's remaining work and not a missing link.
  MARK WITHOUT INK     a combining character with no mark path claiming its offset.
  INK WITHOUT A GLYPH  a letter group or mark path carrying no `data-at`: ink the pipeline
                       draws and cannot say which character it belongs to.
  TWO GLYPHS, ONE INK  one offset claimed by two letter groups. Legitimate for a letter the
                       print splits across two runs, so it is counted apart rather than failed.

What this audit is blind to: whether the link is RIGHT. It reads the offsets the emitter wrote
and checks they cover the text and the ink; it cannot tell a fatha linked to the neighbouring
fatha's character. The emitter's own rule is what guards that -- stamp only where the count
leaves one reading, never a guess -- and `audit_pixels` is what guards the ink.
"""
import argparse
import collections
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

_AT = re.compile(r'data-at="([\d ]+)"')


def audit_word(word):
    """{check: [detail…]} for one emitted word group."""
    qpc = word["attrs"].get("data-qpc")
    if not qpc:
        return {"no-text": [word["wid"]]}
    body = L.body_code_points()
    out = collections.defaultdict(list)

    # what the text asks for
    want_glyph = [i for i, ch in enumerate(qpc) if ch in body and ch != " "]
    want_mark = [i for i, ch in enumerate(qpc)
                 if ch not in body and ch != " " and L.qpc_mark_labels().get(ch)]

    # what the ink offers
    got_glyph = collections.Counter()
    inkless, shared = set(), set()
    for m in re.finditer(r'<g class="letter"([^>]*)>(.*?)</g>', word["inner"], re.S):
        at = _AT.search(m.group(1))
        if not at:
            out["ink-without-a-glyph"].append("letter %s" % (
                re.search(r'data-text="([^"]*)"', m.group(1)) or [""]).group(1)
                if re.search(r'data-text="([^"]*)"', m.group(1)) else "letter")
            continue
        ats = [int(x) for x in at.group(1).split()]
        for i in ats:
            got_glyph[i] += 1
            if len(ats) > 1:
                shared.add(i)
            if 'data-kind="body"' not in m.group(2):
                inkless.add(i)

    got_mark = collections.Counter()
    mark_at = set()
    for m in re.finditer(r'<path ([^>]*?)/?>', word["inner"]):
        a = m.group(1)
        if 'data-kind="mark"' not in a:
            continue
        at = _AT.search(a)
        if at:
            for x in at.group(1).split():
                got_mark[int(x)] += 1
                mark_at.add(int(x))
        else:
            nm = re.search(r'data-mark="([^"]*)"', a)
            out["ink-without-a-glyph"].append("mark %s" % (nm.group(1) if nm else "?"))

    for i in want_glyph:
        if not got_glyph[i]:
            key = "glyph-drawn-as-a-mark" if i in mark_at else "glyph-without-ink"
            out[key].append("%s@%d" % (qpc[i], i))
        elif i in inkless:
            out["glyph-without-ink"].append("%s@%d empty" % (qpc[i], i))
        elif i in shared:
            out["glyph-sharing-ink"].append("%s@%d" % (qpc[i], i))
        elif got_glyph[i] > 1:
            out["two-glyphs-one-ink"].append("%s@%d x%d" % (qpc[i], i, got_glyph[i]))
    for i in want_mark:
        if not got_mark[i]:
            out["mark-without-ink"].append("%s@%d" % (qpc[i], i))
    return dict(out)


def audit_page(page):
    try:
        words, _ = L.read_words(page, svg_dir=L.LETTERS_SVG)
    except FileNotFoundError:
        return page, {}, 0, 0, 0
    counts = collections.Counter()
    detail = collections.defaultdict(list)
    nglyph = nmark = 0
    for w in words:
        qpc = w["attrs"].get("data-qpc") or ""
        body = L.body_code_points()
        nglyph += sum(1 for ch in qpc if ch in body and ch != " ")
        nmark += sum(1 for ch in qpc
                     if ch not in body and ch != " " and L.qpc_mark_labels().get(ch))
        for k, v in audit_word(w).items():
            counts[k] += len(v)
            if len(detail[k]) < 12:
                detail[k].append("%s %s %s" % (w["wid"], qpc, "; ".join(v[:4])))
    return page, dict(counts), nglyph, nmark, len(words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int, nargs="?", default=1)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--list", action="store_true", help="print examples")
    ap.add_argument("--json")
    a = ap.parse_args()
    pages = list(range(a.first, (a.last or a.first) + 1))
    tot = collections.Counter()
    per_page = {}
    ng = nm = nw = 0
    with ProcessPoolExecutor(min(a.jobs, len(pages))) as ex:
        for page, counts, g, m, w in ex.map(audit_page, pages):
            tot.update(counts)
            ng += g
            nm += m
            nw += w
            if counts:
                per_page[page] = counts
    print("%s words | %s glyphs and %s marks the KFGQPC text writes"
          % ("{:,}".format(nw), "{:,}".format(ng), "{:,}".format(nm)))
    print()
    for k in ("glyph-without-ink", "glyph-drawn-as-a-mark", "glyph-sharing-ink",
              "mark-without-ink", "ink-without-a-glyph", "two-glyphs-one-ink", "no-text"):
        n = tot.get(k, 0)
        base = (ng if k.startswith("glyph-") else (nm if k == "mark-without-ink" else None))
        print("  %-22s %9s%s" % (k, "{:,}".format(n),
                                 "   %.2f%%" % (100.0 * n / base) if base else ""))
    print("\npages clean %d of %d" % (len(pages) - len(per_page), len(pages)))
    if a.list:
        for page in pages:
            _p, counts, _g, _m, _w = audit_page(page)
            if not counts:
                continue
            print("\np%03d %s" % (page, dict(counts)))
    if a.json:
        json.dump(per_page, open(a.json, "w"), indent=0)
        print("wrote %s" % a.json)


if __name__ == "__main__":
    main()
