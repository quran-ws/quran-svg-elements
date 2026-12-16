#!/usr/bin/env python3
"""One editable SVG per run, for cutting by hand in Inkscape.

    python3 tools/export_run_svgs.py --family كا --share 0.25 0.50 --per 6
    python3 tools/export_run_svgs.py --words 3:2:15:2,70:3:156:15 --out docs/defects/cut-by-hand
    python3 tools/export_run_svgs.py --words 131:6:31:9=تهم --out docs/defects/cut-v15   # one run of the word

Abdullah, 2026-09-14, after none of sixteen offered variants was right: "can you create svg
files for each one and I will split it for you using inkscape by hand."

A chord is one straight crossing, and some splits are not one straight crossing. كا is the
case: the kaf's arm and bowl belong together while the alef's upright runs between them, and
no single chord separates that — every variant the picker could generate was wrong, which is
an honest answer about the generator, not about him.

So: the run's ink, alone, in page coordinates, at a size a person can work at. He cuts it in
Inkscape and **fills each piece with the colour of the letter it is**, from the legend drawn
beside the artwork. Colour is the channel because it survives any edit — dividing a path,
node editing, boolean ops, duplicating — where object order and ids do not.

Reading them back (`tools/ingest_run_svgs.py`) needs no transform: the coordinates in the
file ARE page coordinates with y flipped once, and the flip is recorded on the root element,
so a piece drawn in Inkscape maps back to the artwork exactly.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402
from tools import build_letter_labels as B  # noqa: E402

# The cut page names every piece: a bare ء the word build files in another group is its own letter here
# (QSVG_HAMZA_PIECE, `build_letter_cuts._regroup_by_pieces`). On for the cut page and its export/ingest whatever the
# build uses (=0 turns it off): p567 ٱلسَّمَآءُ showed 5 pieces under 4 names, and the ء took the ا's colour.
from tools import build_letter_cuts as _BLC  # noqa: E402
_BLC.HAMZAPIECE = os.environ.get("QSVG_HAMZA_PIECE", "1") != "0"

# one colour per letter position; the legend in each file names them
COLORS = ["#d1495b", "#2a9d8f", "#5c6ac4", "#e9a13b", "#7a5195", "#00798c", "#b5651d", "#3d5a80"]
PX = 26.0            # px per page unit: a 12-unit run opens about 300 px wide


def export(page, wid, text, out_dir, pad=1.0):
    words, _ = L.read_words(page)
    w = next((x for x in words if x["wid"] == wid), None)
    if w is None:
        return None
    letters, runs = B.align_runs(w)
    got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == text), None)
    if got is None:      # a run named by its letters (the sheet's ؤنا is the record's نا, whose letters are ؤ ن ا)
        got = next(((lig, idx) for lig, idx in (runs or [])
                    if _seatless("".join(letters[i]["ch"] for i in idx)) == _seatless(text)), None)
    if got is None:
        return None
    lig, idx = got
    bodies = [p for p in lig["paths"] if p["kind"] == "body" and p["d"]]
    polys = [q for p in bodies for q in L.flatten(p["d"])]
    if not polys:
        return None
    chars = [letters[i]["ch"] for i in idx]
    x0, y0, x1, y1 = L.bbox(polys)
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    W, H = (x1 - x0), (y1 - y0)
    legend_h = 2.6

    def P(poly):
        return "M" + " L".join("%.4f %.4f" % (qx - x0, y1 - qy) for qx, qy in poly) + " Z"

    d = " ".join(P(poly) for poly in polys)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
        'viewBox="0 0 %.4f %.4f" width="%.0f" height="%.0f" '
        'data-page="%d" data-wid="%s" data-run="%s" data-letters="%s" '
        'data-x0="%.6f" data-y1="%.6f">'
        % (W, H + legend_h, W * PX, (H + legend_h) * PX, page, wid, lig["text"], "".join(chars), x0, y1),
        '<title>%s — p%d %s</title>' % (text, page, wid),
        '<desc>Cut this into one path per letter and fill each with its letter colour from the '
        'legend. Coordinates are the page\'s own, y flipped once (y_page = data-y1 - y_here). '
        'Do not move or scale the artwork.</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<g id="artwork">',
        '<path id="ink" d="%s" fill="#9a9a94" fill-rule="evenodd"/>' % d,
        '</g>',
        '<g id="legend" transform="translate(0 %.4f)">' % H,
    ]
    for k, ch in enumerate(chars):
        parts.append('<rect x="%.3f" y="0.5" width="1.6" height="1.6" fill="%s"/>'
                     % (0.3 + k * 3.4, COLORS[k % len(COLORS)]))
        parts.append('<text x="%.3f" y="1.85" font-size="1.3" font-family="sans-serif" '
                     'fill="#333">%s</text>' % (0.3 + k * 3.4 + 1.9, ch))
    parts.append('</g></svg>')
    os.makedirs(out_dir, exist_ok=True)
    name = "p%03d_%s_%s.svg" % (page, wid.replace(":", "-"), text)
    open(os.path.join(out_dir, name), "w", encoding="utf-8").write("\n".join(parts))
    return name, chars


def _seatless(t):
    # The sheet names a run in KFGQPC letters (ئهم), the cut record in uthmani ones (يهم): compare without the hamza seat.
    return t.translate(str.maketrans("ئؤأإآى", "يوااای"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--family")
    ap.add_argument("--words")
    ap.add_argument("--share", nargs=2, type=float, metavar=("LO", "HI"))
    ap.add_argument("--per", type=int, default=8)
    ap.add_argument("--out", default="docs/defects/cut-by-hand")
    ap.add_argument("--flagged", metavar="JSON",
                    help="take the words from an audit_letter_geometry dump, worst first")
    ap.add_argument("--agree", type=int, default=3,
                    help="--flagged: how many DIFFERENT checks must fire on the word")
    a = ap.parse_args()

    targets = []
    if a.flagged:
        # The runs worth a person's hand are the ones the build is most likely wrong about,
        # and the geometry audit already ranks them. Agreement is the filter: a word several
        # independent checks fire on is a defect, where any one of them alone is a prior.
        import collections
        byword = collections.defaultdict(set)
        for f in json.load(open(a.flagged, encoding="utf-8")):
            byword[(f["page"], f["wid"])].add(f["check"])
        picked = sorted(((len(v), pg, wid) for (pg, wid), v in byword.items()
                         if len(v) >= a.agree), reverse=True)
        targets += [(pg, wid, None) for _n, pg, wid in picked[:a.per]]
    if a.words:
        for tok in a.words.split(","):
            # page:surah:ayah:word, optionally =RUN to pick that run of the word (default: its first)
            tok, _, run = tok.partition("=")
            bits = tok.split(":")
            targets.append((int(bits[0]), ":".join(bits[1:]), run or None))
    if a.family:
        for p in range(1, 605):
            if len(targets) >= a.per:
                break
            f = os.path.join(L.CUTS_DIR, "%03d.json" % p)
            if not os.path.exists(f):
                continue
            rec = json.load(open(f, encoding="utf-8"))
            for wid, w in rec["words"].items():
                for r in w["runs"]:
                    if r["text"] != a.family or len(targets) >= a.per:
                        continue
                    if a.share:
                        sh = ((r.get("model") or {}).get("share") or [None])[0]
                        if sh is None or not (a.share[0] <= sh <= a.share[1]):
                            continue
                    targets.append((p, wid, a.family))

    made = []
    for page, wid, text in targets:
        rec = json.load(open(os.path.join(L.CUTS_DIR, "%03d.json" % page), encoding="utf-8"))
        for r in rec["words"].get(wid, {}).get("runs", []):
            if text and _seatless(r["text"]) != _seatless(text):
                continue
            if len(r.get("letters", [])) < 2:
                continue
            got = export(page, wid, r["text"], a.out)
            if got:
                made.append(got)
            break
        else:            # no record run carries the sheet's name: find it by the letters it holds
            got = text and export(page, wid, text, a.out)
            if got:
                made.append(got)
    for name, chars in made:
        print("  %-34s %s" % (name, " ".join(chars)))
    print("%d files in %s" % (len(made), a.out))


if __name__ == "__main__":
    main()
