#!/usr/bin/env python3
"""Show one run split several ways and let him PICK, instead of asking him to draw.

    python3 tools/build_letter_variants_page.py --family كا --per 12
    python3 tools/build_letter_variants_page.py --words 3:2:15:2,6:2:36:6

Abdullah, 2026-09-13: "i draw using mouse, so its approximate ... and not uniform ...
give several variations and i will pick the correct ones, no drawing."

He is right, and it changes the instrument. A drawn line carries his intent AND his mouse
tremor, and the two cannot be separated afterwards -- which is why the build already throws
the tremor away and refits the geometry to the ink. A PICK carries only the intent, and the
geometry it selects is exact because the pipeline generated it. One click, no jitter, and
the answer is a boundary the cutter can use verbatim.

So each card shows the run several times, once per candidate boundary, and he clicks the one
that is right. The candidates are the build's own boundary offset along the stroke, so the
sweep passes through every answer the mushaf actually gives this shape -- for كا that means
one variant near 0.33, where 86 runs sit, and one near 0.70, where 391 do.

Output is one line per pick, the same shape as a drawn record but with the chord the
pipeline made:  {"page":…, "wid":…, "run":…, "text":…, "cuts":[[…]], "src":"picked"}
"""
import argparse
import html
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402
from tools import build_letter_labels as B  # noqa: E402
from tools import build_letter_cuts as BC   # noqa: E402

# The sweep's step is the resolution of the answer: "these are the closest" (Abdullah,
# 2026-09-13) is what a 0.35u step earns. A first pass brackets, a second pass narrows around
# where the picks cluster. QSVG_PICK_STEP sets it; the span is nine variants either way.
_STEP = float(os.environ.get("QSVG_PICK_STEP", "0.35"))
_CENTRE = float(os.environ.get("QSVG_PICK_CENTRE", "0.0"))
OFFSETS = [round(_CENTRE + k * _STEP, 3) for k in (-4, -3, -2, -1, 0, 1, 2, 3, 4)]
COLORS = ["#d1495b", "#2a9d8f", "#5c6ac4", "#e9a13b", "#7a5195", "#00798c", "#b5651d"]


def run_geometry(page, wid, text):
    """(polys, labels, meta, chars) for one run, or None."""
    words, _ = L.read_words(page)
    w = next((x for x in words if x["wid"] == wid), None)
    if w is None:
        return None
    letters, runs = B.align_runs(w)
    got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == text), None)
    if got is None:
        return None
    lig, idx = got
    polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
    if not polys:
        return None
    chars = [letters[i]["ch"] for i in idx]
    from tools import letter_model as LM
    labels, meta = LM.label_run_with_model(BC.MODEL, polys, len(idx), letters=chars)
    if labels is None:
        return None
    return polys, labels, meta, chars


def boundary_line(labels, meta, j):
    """The build's own boundary between letters j and j+1, as (point, direction) in page units."""
    a, b = labels == j, labels == j + 1
    if not a.any() or not b.any():
        return None
    from scipy import ndimage
    band = (a & ndimage.binary_dilation(b, iterations=2)) | (b & ndimage.binary_dilation(a, iterations=2))
    if band.sum() < 4:
        return None
    ys, xs = np.nonzero(band)
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    cx, cy = xs.mean(), ys.mean()
    pts = np.stack([xs - cx, ys - cy], 1).astype(float)
    w, v = np.linalg.eigh(pts.T @ pts)
    d = v[:, int(np.argmax(w))]
    return (x0 + cx / z, y0 + cy / z), (float(d[0]), float(d[1]))


def all_necks(run_polys, labels, meta, max_n=8, min_gap=1.6, min_len=0.25, max_len=7.0):
    """Every place this run could be parted, shortest crossing first.

    `dk_lib.neck_cut` finds the shortest crossing NEAR the boundary the model already drew,
    which is the right question when the boundary is roughly right and the wrong one when it
    is in the wrong place entirely. The كا case is the second kind: the kaf's arm is filed
    with the alef, and the repair is a cut at the junction of the upright and the arm -- a
    different neck, several units from where the boundary sits. Sweeping the existing
    boundary cannot reach it, so the picker was offering nine variations on one wrong idea.

    A neck is a pair of contour points whose chord stays inside the ink, is short, and joins
    parts of the outline that are far apart ALONG it -- adjacent points are always close and
    mean nothing. Accepted shortest-first, each suppressing others within `min_gap` of it, so
    what comes back is one candidate per place rather than a cluster at the thinnest one.
    """
    from scipy import ndimage
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    ink = labels >= 0
    ink_d = ndimage.binary_dilation(ink, iterations=1)
    pts = np.array(L.resample(run_polys, 0.08), dtype=float)
    n = len(pts)
    if n < 12:
        return []
    A, B = pts[:, None, :], pts[None, :, :]
    d = np.hypot(A[..., 0] - B[..., 0], A[..., 1] - B[..., 1])
    idx = np.arange(n)
    along = np.abs(idx[:, None] - idx[None, :])
    along = np.minimum(along, n - along)               # the contour is closed
    # `min_len` matters more than it looks. Accepting from 0.25 up and taking the SHORTEST
    # first fills the list with degenerate pinches at contour wiggles rather than joints: the
    # build's own cuts run p1 0.69, p50 1.37, p95 3.36 over 232 of them, and under 0.5u is 0.9%.
    # Left at the floor, every candidate offered beside a real cut was a fifth of its length and
    # crossed the stroke the wrong way, which decided a reviewer's picks by rendering alone
    # (2026-09-16). The default is unchanged; callers that want plausible cuts pass the band.
    ok = (d > min_len) & (d < max_len) & (along > n // 12)
    for t in (0.15, 0.3, 0.5, 0.7, 0.85):
        px = A[..., 0] * (1 - t) + B[..., 0] * t
        py = A[..., 1] * (1 - t) + B[..., 1] * t
        cc = np.clip(((px - x0) * z).astype(int), 0, ink.shape[1] - 1)
        rr = np.clip(((py - y0) * z).astype(int), 0, ink.shape[0] - 1)
        ok &= ink_d[rr, cc]
    iu = np.triu_indices(n, 1)
    cand = [(float(d[i, j]), i, j) for i, j in zip(*iu) if ok[i, j]]
    if not cand:
        return []
    cand.sort()
    out = []
    for dist, i, j in cand:
        mid = ((pts[i][0] + pts[j][0]) / 2, (pts[i][1] + pts[j][1]) / 2)
        if any(np.hypot(mid[0] - m[0], mid[1] - m[1]) < min_gap for m, _ in out):
            continue
        out.append((mid, [list(pts[i]), list(pts[j])]))
        if len(out) >= max_n:
            break
    # right to left, the reading order, so the variants read the way the letters do
    out.sort(key=lambda mc: -mc[0][0])
    return [c for m, c in out]


def variant_cut(centre, direction, offset, length=9.0):
    """The candidate chord: the boundary moved `offset` units along the stroke."""
    (cx, cy), (dx, dy) = centre, direction
    nx, ny = -dy, dx                       # along the stroke, across the boundary
    px, py = cx + nx * offset, cy + ny * offset
    return [[px - dx * length / 2, py - dy * length / 2],
            [px + dx * length / 2, py + dy * length / 2]]


def split_by_chord(polys, chord):
    """Which side of the chord each contour point falls: a display split, not the final cut."""
    (ax, ay), (bx, by) = chord[0], chord[-1]
    dx, dy = bx - ax, by - ay
    out = []
    for poly in polys:
        side = [((qx - ax) * dy - (qy - ay) * dx) > 0 for qx, qy in poly]
        out.append(side)
    return out


_UID = [0]


def pieces_for(polys, run_d, masks_frame, chord, n, j):
    """The pieces the CUTTER makes with this chord, or None if it refuses.

    The first version clipped by the chord's infinite LINE, and that is not what the cutter
    does: a chord is local, and divides the outline only where the segment itself crosses it
    (`split_contour_by_chord`, and the two ways of doing it globally that were measured and
    rejected there). On كا the alef and the kaf's arm cross, so an infinite line sweeps the
    whole run and takes ink the real cut never would -- Abdullah picked from those pictures
    in good faith and the boundaries came out at 0.89-0.99 of the ink (2026-09-14). A picker
    whose variants are not the cut is worse than no picker: it spends his judgement on a
    fiction. So each variant is now CUT, by the same call the build makes.
    """
    labels, meta = masks_frame
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    masks = [labels == k for k in range(n)]
    chords = [[] for _ in range(n - 1)]
    chords[j] = [list(chord)]
    try:
        return L.cut_run_masks(run_d, masks, chords, (x0, y0, z))
    except L.CutError:
        return None


def others_by_owner(polys_by_contour, run_d, masks_frame, n):
    """The run's OTHER contours, each given to the letter whose mask covers most of it.

    The cut is made on the main contour; a kaf's bowl, a dot, a detached tooth are contours
    of their own and no chord touches them. Leaving them out of the picture drew a كا with no
    bowl -- the shape he was asked to judge was not the shape on the page.
    """
    labels, meta = masks_frame
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    out = []
    for poly_d in polys_by_contour:
        if poly_d == run_d:
            continue
        m = L.raster(L.flatten(poly_d), x0, y0, meta["shape"][1] / z, meta["shape"][0] / z, z)
        rr = np.zeros(meta["shape"], dtype=bool)
        h2, w2 = min(meta["shape"][0], m.shape[0]), min(meta["shape"][1], m.shape[1])
        rr[:h2, :w2] = m[:h2, :w2]
        share = [int(((labels == k) & rr).sum()) for k in range(n)]
        out.append((int(np.argmax(share)) if max(share) else 0, poly_d))
    return out


def svg_for(polys, chord, box, scale=9.0, pieces=None, others=(), swap=False):
    """The run filled, one colour per piece of the CUT this chord makes."""
    x0, y0, x1, y1 = box
    w, h = (x1 - x0) * scale, (y1 - y0) * scale

    def X(qx):
        return (qx - x0) * scale

    def Y(qy):
        return (y1 - qy) * scale

    out = ['<svg viewBox="0 0 %.1f %.1f" width="%.0f" height="%.0f">' % (w, h, w, h)]
    if pieces:
        for i, pd in enumerate(pieces):
            d = " ".join("M" + " L".join("%.2f %.2f" % (X(qx), Y(qy)) for qx, qy in poly) + " Z"
                         for poly in L.flatten(pd))
            out.append('<path d="%s" fill="%s" fill-rule="evenodd"/>' % (d, COLORS[i % len(COLORS)]))
    else:
        # the cutter refused this chord: show the run whole and say so
        d = " ".join("M" + " L".join("%.2f %.2f" % (X(qx), Y(qy)) for qx, qy in poly) + " Z"
                     for poly in polys)
        out.append('<path d="%s" fill="#b9b8b1" fill-rule="evenodd"/>' % d)
    for owner, pd in others:
        d = " ".join("M" + " L".join("%.2f %.2f" % (X(qx), Y(qy)) for qx, qy in poly) + " Z"
                     for poly in L.flatten(pd))
        k = (1 - owner) if swap and owner in (0, 1) else owner
        out.append('<path d="%s" fill="%s" fill-rule="evenodd"/>' % (d, COLORS[k % len(COLORS)]))
    (ax, ay), (bx, by) = chord[0], chord[-1]
    out.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="#000" stroke-width=".8" '
               'stroke-dasharray="3 3" opacity=".35"/>'
               % (X(ax), Y(ay), X(bx), Y(by)))
    out.append("</svg>")
    return "".join(out)


def card(page, wid, text, j, chars, polys, centre, direction, share_now,
         run_d=None, masks_frame=None, n=0, others=(), necks=None):
    box = L.bbox(polys)
    pad = 1.2
    box = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
    out = ['<section class="card" data-page="%d" data-wid="%s" data-run="%s" data-j="%d">' %
           (page, html.escape(wid), html.escape(text), j)]
    out.append('<h2><span class="ar">%s</span> <span class="meta">p%d %s — boundary between '
               '<b class="ar">%s</b> and <b class="ar">%s</b>, now %.2f / %.2f</span></h2>'
               % (html.escape(text), page, html.escape(wid),
                  html.escape(chars[j]), html.escape(chars[j + 1]),
                  share_now[j], share_now[j + 1]))
    out.append('<div class="row">')
    # A neck says WHERE to cut. Which side is which letter is a second question, and on كا it
    # is the one that matters: the kaf's arm is filed with the alef, so cutting at the right
    # place and keeping the model's ownership still draws the kaf as a bowl. So each neck is
    # offered both ways round, and the pick records which.
    variants = ([(k, ch, sw) for k, ch in enumerate(necks) for sw in (False, True)] if necks
                else [(off, variant_cut(centre, direction, off), False) for off in OFFSETS])
    for i, (off, ch, swap) in enumerate(variants):
        pieces = pieces_for(polys, run_d, masks_frame, ch, n, j) if run_d else None
        if pieces and swap:
            pieces = list(reversed(pieces))
        lab = (("%d%s" % (off + 1, "′" if swap else "")) if necks else "%+.2fu" % off) \
            if pieces else "no cut"
        out.append('<button class="v"%s data-cut=\'%s\' data-off="%.2f" data-swap="%d">'
                   '%s<span class="lab">%s</span></button>'
                   % ("" if pieces else ' disabled', json.dumps(ch), off, 1 if swap else 0,
                      svg_for(polys, ch, box, pieces=pieces, others=others, swap=swap), lab))
    out.append('<div class="chosen"><span class="tag">your pick</span><span class="slot"></span>'
               '<span class="lab off"></span></div>')
    out.append('</div><div class="verdict"><button class="none">none of these</button>'
               '<span class="picked"></span></div></section>')
    return "".join(out)


HEAD = """<meta charset="utf-8">
<title>Pick the Cut</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400&family=IBM+Plex+Sans:wght@400;500&family=Noto+Naskh+Arabic:wght@400;600&display=swap">
<style>
:root{--bg:#f7f6f3;--card:#fff;--ink:#1b1b1a;--muted:#6f6e68;--rule:#e3e2db;--accent:#2f4858;
      --pick:#e7eef1;--band0:#f0ece2;--band1:#e8eef0}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#151613;--card:#1d1e1b;--ink:#ecebe5;--muted:#97968c;--rule:#2f302c;--accent:#8fbacb;
      --pick:#22333a;--band0:#1f1d17;--band1:#181f22}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "IBM Plex Sans",system-ui,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:24px 18px 80px}
h1{font-size:24px;margin:0 0 4px}
.intro{color:var(--muted);max-width:66ch;margin:0 0 22px}
.card{background:var(--card);border:1px solid var(--rule);margin:0 0 16px;padding:14px 16px}
.card h2{font-size:15px;font-weight:500;margin:0 0 10px}
.ar{font-family:"Noto Naskh Arabic",serif;font-size:20px}
.meta{color:var(--muted);font-size:13px;font-weight:400}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start}
button.v{background:var(--card);border:1px solid var(--rule);border-radius:2px;padding:6px 6px 2px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:2px;position:relative}
button.v:hover{border-color:var(--accent)}
button.v[aria-pressed=true]{border-color:var(--accent);box-shadow:0 0 0 2px var(--accent);background:var(--pick)}
button.v[aria-pressed=true] .lab{color:var(--accent);font-weight:600}
button.v[aria-pressed=true]::after{content:"✓";position:absolute;top:2px;right:4px;font:12px/1 "IBM Plex Sans",sans-serif;color:var(--accent);font-weight:600}
.lab{font:11px "IBM Plex Mono",monospace;color:var(--muted)}
/* the pick, echoed at the end of its own row so the answer is legible without hunting */
.chosen{border-left:2px solid var(--accent);padding-left:10px;margin-left:4px;display:none;flex-direction:column;align-items:center;gap:2px}
.chosen.on{display:flex}
.chosen .tag{font:10px "IBM Plex Mono",monospace;letter-spacing:.1em;text-transform:uppercase;color:var(--accent)}
.card.answered{border-color:var(--accent)}
/* each band gets its own ground, so which question a card belongs to is never in doubt */
.band{padding:14px 16px 2px;margin:0 0 18px;border:1px solid var(--rule)}
.band[data-band="0"]{background:var(--band0)}
.band[data-band="1"]{background:var(--band1)}
.band > h2.title{font-size:16px;font-weight:500;margin:0 0 4px}
.band > p.note{margin:0 0 14px;color:var(--muted);font-size:13px}
.verdict{margin-top:8px;display:flex;gap:12px;align-items:center}
button.none{font:inherit;font-size:13px;background:transparent;border:1px solid var(--rule);padding:5px 10px;cursor:pointer;color:var(--muted)}
.picked{font:12px "IBM Plex Mono",monospace;color:var(--accent)}
.bar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--rule);padding:10px 18px;display:flex;gap:14px;align-items:center}
.bar button{font:inherit;padding:7px 14px;border:1px solid var(--accent);background:var(--accent);color:var(--card);cursor:pointer}
#out{position:fixed;inset:auto 0 0 0;max-height:42vh;overflow:auto;background:var(--card);border-top:2px solid var(--accent);padding:12px 18px;display:none}
#out textarea{width:100%;height:30vh;font:12px "IBM Plex Mono",monospace}
</style>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--family", help="run text, e.g. كا")
    ap.add_argument("--words", help="page:wid,… to show")
    ap.add_argument("--per", type=int, default=12)
    ap.add_argument("--necks", action="store_true",
                    help="offer every place the run could be parted, not offsets of one boundary")
    ap.add_argument("--share", nargs=2, type=float, metavar=("LO", "HI"),
                    help="only runs whose FIRST letter takes a share in this range -- how a "
                         "family split several ways is asked about one band at a time")
    ap.add_argument("--model", default=".cache/letters/model_ft11.pt")
    ap.add_argument("--out", default="docs/defects/letters_pick.html")
    a = ap.parse_args()
    BC._init_model(a.model)

    targets = []
    if a.words:
        for tok in a.words.split(","):
            bits = tok.split(":")
            targets.append((int(bits[0]), ":".join(bits[1:]), None))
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

    cards = []
    for page, wid, text in targets:
        rec = json.load(open(os.path.join(L.CUTS_DIR, "%03d.json" % page), encoding="utf-8"))
        for r in rec["words"].get(wid, {}).get("runs", []):
            if text and r["text"] != text:
                continue
            if len(r.get("letters", [])) < 2:
                continue
            g = run_geometry(page, wid, r["text"])
            if not g:
                continue
            polys, labels, meta, chars = g
            share = (r.get("model") or {}).get("share") or meta["share"]
            main = max((p for p in
                        [q for q in (r.get("eid") or [])] ), default=None)
            run_d = None
            for lg in [None]:
                pass
            from tools import letters_lib as _L
            words_, _ = _L.read_words(page)
            w_ = next(x for x in words_ if x["wid"] == wid)
            lig_ = next(l for l in w_["ligatures"] if l["text"] == r["text"])
            bodies = [p for p in lig_["paths"] if p["kind"] == "body" and p["d"]]
            run_d = max(bodies, key=lambda p: len(p["d"]))["d"] if bodies else None
            others = others_by_owner([p["d"] for p in bodies], run_d, (labels, meta), len(chars))
            for j in range(len(chars) - 1):
                bl = boundary_line(labels, meta, j)
                if bl:
                    necks = all_necks(polys, labels, meta) if a.necks else None
                    cards.append(card(page, wid, r["text"], j, chars, polys, bl[0], bl[1], share,
                                      run_d=run_d, masks_frame=(labels, meta), n=len(chars),
                                      others=others, necks=necks))
            break

    body = ['<div class="wrap"><h1>Pick the cut</h1>',
            '<p class="intro">Each row is the same run split nine ways: the build\'s own boundary '
            'in the middle, and the same boundary moved along the stroke either side of it. '
            'Click the one that is right. Nothing is drawn, so nothing is approximate — the '
            'chord you pick is the one the cutter uses, exactly as generated.</p>']
    body += cards
    body.append('<div class="bar"><button id="copy">Copy the picks</button>'
                '<span id="count">0 picked</span></div>'
                '<div id="out"><textarea readonly></textarea></div></div>')
    body.append("""<script>
var picks = {};
document.querySelectorAll('section.card').forEach(function(card){
  var key = card.dataset.page + ':' + card.dataset.wid + ':' + card.dataset.j;
  card.querySelectorAll('button.v').forEach(function(b){
    b.addEventListener('click', function(){
      card.querySelectorAll('button.v').forEach(function(o){ o.setAttribute('aria-pressed','false'); });
      b.setAttribute('aria-pressed','true');
      card.classList.add('answered');
      var ch = card.querySelector('.chosen');
      ch.classList.add('on');
      ch.querySelector('.slot').innerHTML = b.querySelector('svg').outerHTML;
      ch.querySelector('.lab.off').textContent = (+b.dataset.off > 0 ? '+' : '') + b.dataset.off + 'u';
      picks[key] = {page:+card.dataset.page, wid:card.dataset.wid, text:card.dataset.run,
                    after:+card.dataset.j, cut:JSON.parse(b.dataset.cut), offset:+b.dataset.off,
                    swap:b.dataset.swap === '1'};
      card.querySelector('.picked').textContent = 'picked ' + b.dataset.off + 'u';
      tally();
    });
  });
  card.querySelector('button.none').addEventListener('click', function(){
    picks[key] = {page:+card.dataset.page, wid:card.dataset.wid, text:card.dataset.run,
                  after:+card.dataset.j, none:true};
    card.querySelector('.picked').textContent = 'none of these';
    card.classList.add('answered');
    card.querySelectorAll('button.v').forEach(function(o){ o.setAttribute('aria-pressed','false'); });
    card.querySelector('.chosen').classList.remove('on');
    tally();
  });
});
function tally(){ document.getElementById('count').textContent = Object.keys(picks).length + ' picked'; }
document.getElementById('copy').addEventListener('click', function(){
  var lines = Object.keys(picks).map(function(k){ return JSON.stringify(picks[k]); }).join('\\n');
  var out = document.getElementById('out'); out.style.display = 'block';
  var ta = out.querySelector('textarea'); ta.value = lines; ta.select();
  try { document.execCommand('copy'); } catch(e) {}
});
</script>""")
    open(a.out, "w", encoding="utf-8").write(HEAD + "".join(body))
    print("%s: %d cards, %d variants each" % (a.out, len(cards), len(OFFSETS)))


if __name__ == "__main__":
    main()
