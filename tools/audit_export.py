#!/usr/bin/env python3
"""Export-shape invariants of the emitted page SVG, the ones a consumer's
converter measured on 2026-09-04 (docs/defects/upstream_svg_issues.md).

Each check is one line of the consumer's list, stated as a property that
must hold on EVERY page of the production profile:

    markers   one <g class="ayah-marker"> per ayah, each with id + data-aid,
              one ornament and one numeral inside, and no two markers drawing
              the same ornament at the same spot. The artwork on p1/p2 draws
              every ornament twice; the copy rides inside the same marker as
              data-duplicate="1" (collapsing it darkens the rim — pixel
              identity forbids it) and is not counted as a second ornament.
    viewbox   viewBox="0 0 345 550" on every page (p1/p2 in the artwork use
              an offset viewBox that the emitter folds into the page frame)
    kinds     every <path> carries data-kind
    xforms    no <path> carries a transform (a cross-path translation is baked
              into the absolute moveto instead)
    noise     every absolute moveto the emitter writes has at most three
              decimals (the source relative segments have three; the emitter's
              accumulated float sum is written back as the designer's number)
    textattrs a word group carries data-wid, data-w and data-uthmani only; the
              other text forms live in the bundle's index/by-page/NNN.json
    wbw       every word group carries data-w, the global word id of the
              word-by-word source (tools/build_wbw_map.py)

  and on a LETTER page (data-decomposition="letter", the v1.2.0 letter layer):

    noise     learns the cut piece: a <path data-cut="1"> is an outline the letter
              cutter produced, not the designer's, and its chord points are written
              at six decimals (measured: 1..6, never more). The three-decimal rule is
              about the emitter's float noise on the DESIGNER's numbers, so a cut piece
              is held to six instead -- counted as `cutnoise` when it has more. No word
              page has a cut piece, so the rule reads exactly as before there.
    letterattrs  a <g class="letter"> carries data-text, data-index, data-at and
              data-unsplit only; data-run, data-src and data-conf (build provenance)
              and data-eid / data-sig on paths are dev-profile only
    letters   every word group that holds letter ink (data-kind="body") holds at
              least one letter group, and no body path sits outside one

    python3 tools/audit_export.py [first [last]] [--jobs N]
    python3 tools/audit_export.py [first [last]] --pages DIR   # check built pages
                                                            # (e.g. a bundle's pages/)

Prints one line per failing page and a totals line; exit 1 if any check
fails anywhere. Runs the emitter in the production profile.
"""
import argparse
import json
import os
import re
import sys
from collections import Counter
from multiprocessing import Pool

ROOT = os.environ.get("QSVG_ROOT") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.dirname(os.path.abspath(__file__))
BODY_VIEWBOX = "0 0 345 550"
NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
TEXT_FORMS = ("data-imlaei", "data-rasm-imlai", "data-qpc", "data-rasm", "data-search")
LETTER_ATTRS = {"class", "data-text", "data-index", "data-at", "data-unsplit"}
_G = re.compile(r"<g\b[^>]*>|</g>")


def check_svg(svg):
    """{check: count of violations} for one emitted page."""
    bad = Counter()
    # -- markers
    # either vocabulary: this branch's names, or the v1.1.2 names once tools/vocab_rename.py
    # has run on the page (ayah-marker -> ayah-mark, data-aid -> data-ayah-key, the ornament
    # group named ayah-mark-ornament, kinds with underscores)
    groups = re.findall(r'<g class="ayah-mark(?:er)?"[^>]*>(.*?)</g>\s*</g>', svg, re.S)
    seen = Counter()
    for gi, body in zip(re.findall(r'<g class="ayah-mark(?:er)?"[^>]*>', svg), groups):
        if ('data-aid="' not in gi and 'data-ayah-key="' not in gi) or ' id="mk-' not in gi:
            bad["markers"] += 1
        orn = [p for p in re.findall(r"<path\b[^>]*>", body)
               if re.search(r'data-kind="ayah[-_]mark(?:er)?[-_]ornament"', p)
               and "data-duplicate=" not in p]
        num = re.findall(r'data-kind="ayah[-_]number"', body)
        if len(orn) != 1 or len(num) != 1:
            bad["markers"] += 1
        m = re.search(r'<g (?:class="ayah-mark-ornament" )?transform="([^"]*)">'
                      r'<path [^>]*\bd="([^"]*)"', body)
        if m:
            seen[m.groups()] += 1
    bad["markers"] += sum(v - 1 for v in seen.values() if v > 1)
    # -- viewbox
    vb = re.search(r'viewBox="([^"]*)"', svg)
    if not vb or vb.group(1) != BODY_VIEWBOX:
        bad["viewbox"] += 1
    # -- kinds / xforms
    for p in re.findall(r"<path\b[^>]*>", svg):
        if "data-kind=" not in p:
            bad["kinds"] += 1
        if "transform=" in p:
            bad["xforms"] += 1
    # -- noise: absolute movetos with more than three decimals (six on a cut piece)
    for tag in re.findall(r"<path\b[^>]*>", svg):
        dm = re.search(r'\bd="([^"]*)"', tag)
        if not dm:
            continue
        cut = 'data-cut="1"' in tag
        for x, y in re.findall(r"M(%s)[ ,]?(%s)" % (NUM, NUM), dm.group(1)):
            for v in (x, y):
                if "e" in v.lower():
                    continue
                if "." in v and len(v.split(".")[1]) > (6 if cut else 3):
                    bad["cutnoise" if cut else "noise"] += 1
    # -- textattrs
    for g in re.findall(r'<g class="word"[^>]*>', svg):
        bad["textattrs"] += sum(1 for a in TEXT_FORMS if a + '="' in g)
        if not re.search(r' data-w="\d+"', g):
            bad["wbw"] += 1
    # -- the letter layer (a word page has none of these, so both rows read 0 there)
    if 'class="letter"' in svg:
        for g in re.findall(r'<g class="letter"([^>]*)>', svg):
            bad["letterattrs"] += sum(1 for k in re.findall(r'([\w:-]+)="', g)
                                      if k not in LETTER_ATTRS)
        for p in re.findall(r"<path\b[^>]*>", svg):
            if ' data-eid="' in p or ' data-sig="' in p:
                bad["letterattrs"] += 1
        for m in re.finditer(r'<g class="word"[^>]*>', svg):
            depth, inner = 0, None
            for t in _G.finditer(svg, m.start()):
                depth += -1 if t.group(0) == "</g>" else 1
                if depth == 0:
                    inner = svg[m.end():t.start()]
                    break
            if inner is None or 'data-kind="body"' not in inner:
                continue
            loose = re.sub(r'<g class="letter"[^>]*>.*?</g>', "", inner, flags=re.S)
            if '<g class="letter"' not in inner or 'data-kind="body"' in loose:
                bad["letters"] += 1
    return dict(bad)


def _one(pg):
    os.environ["QSVG_PROFILE"] = "production"
    sys.path.insert(0, TOOLS)
    import assign_words
    _, svg, _, _ = assign_words.assign_page(
        "hafs/kfqc", pg, os.path.join(ROOT, ".cache", "words"))
    return pg, check_svg(svg)


def _one_file(job):
    d, pg = job
    with open(os.path.join(d, "%03d.svg" % pg), encoding="utf-8") as fh:
        return pg, check_svg(fh.read())


ROWS = ("markers", "viewbox", "kinds", "xforms", "noise", "textattrs", "wbw")
LETTER_ROWS = ("cutnoise", "letterattrs", "letters")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", nargs="?", type=int, default=1)
    ap.add_argument("last", nargs="?", type=int, default=604)
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--json", help="write per-page results here")
    ap.add_argument("--pages", metavar="DIR",
                    help="check the built pages DIR/NNN.svg instead of running the emitter "
                         "(a bundle's pages/, or a letter build put through the production "
                         "transform)")
    a = ap.parse_args()
    pages = range(a.first, a.last + 1)
    with Pool(a.jobs) as pool:
        if a.pages:
            res = dict(pool.map(_one_file, [(a.pages, p) for p in pages]))
        else:
            res = dict(pool.map(_one, pages))
    tot = Counter()
    for pg in pages:
        if any(res[pg].values()):
            print("p%03d %s" % (pg, " ".join("%s=%d" % kv for kv in sorted(res[pg].items()) if kv[1])))
        tot.update(res[pg])
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)
    rows = ROWS + (LETTER_ROWS if any(k in tot for k in LETTER_ROWS) or a.pages else ())
    print("TOTAL pages=%d %s" % (len(pages), " ".join(
        "%s=%d" % (k, tot.get(k, 0)) for k in rows)))
    return 1 if sum(tot.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
