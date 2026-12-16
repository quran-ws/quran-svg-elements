"""Carry Abdullah's hand cuts onto runs he has not cut: three levels, behind switches.

A run he cut by hand fixes that one run. Most runs repeat a drawing he has cut somewhere, so the
same OWNERSHIP -- which ink is which letter -- carries to them. In order of preference (his own
cut of the run outranks all of these and is applied before this module is asked):

  text      another cut run of the SAME letters, whole run       `QSVG_FAMCOPY=1`
  skeleton  another cut run of the same DOTLESS body             `QSVG_SKELCOPY=1`
            (بنا / نيا / نبا; `tools/letter_skeleton.py`)
  joint     every joint of the run from cut runs that share      `QSVG_JOINTCOPY=1`
            that joint's context (the two letters' skeleton
            classes and forms), composed into one labelling

Every switch is ON by default since 2026-10-06 (adopt1); `=0` turns one off. Measured (`.cache/reports/copy_reach.md`, `p2_copy.md`):
text fit p90 <= 0.5u copies with 1 wrong letter in 1,182; skeleton and joint gates are set in
`p2_copy.md` from a leave-one-out over his cuts.

HOW (text, skeleton). The source run is aligned to the target by an anisotropic similarity
refined by ICP on the two contours (`fit`): x and y scale separately because a run stretches
along the line, no rotation because the baseline is shared. Every target ink pixel is carried
into the source frame and takes the owner of the source ink it lands on, or of the nearest
source ink in a gap. The gate is the fit: p90 distance, carried source contour -> target contour.

HOW (joint). A template is one joint of a cut run: the artwork outline points on his ink of the
two letters, and his ownership of those two letters. It is placed blind -- an expected position
from per-letter widths, a baseline from the ink, multi-start ICP -- and accepted when `sym` (the
worse of template->target p90 and target->template p90 near the joint) is within the gate.
Two faults of the experiment are fixed here:
  (a) ORDER. A row of equal teeth (فينبيكم) gives one template several equally good places. Every
      equally good place is kept, and the run's joints are placed JOINTLY (`_dp`): in reading
      order, at least MIN_SEP apart, nearest their expected positions. Two joints never share a tooth.
  (b) NEIGHBOURHOOD. A template knows two letters. Its verdict -- before or after its joint -- is
      used only on target pixels that land within MARGIN of those two letters' ink; elsewhere it
      says nothing. Each pixel's letter is the interval its joints allow; pixels pinned to one
      letter are seeds, the rest take the nearest seed their interval allows.
Every accepted template at the chosen place VOTES per pixel, so one odd source is outvoted.
A run is copied at this level only if EVERY joint has an accepted place.

PROVENANCE. A copy is recorded with everything needed to redo it without a second ICP: level,
source run keys, the fitted transform(s), and a digest of each source's ownership and ink.
`replay` redoes it exactly. The emitter replays rather than re-deriving: a source re-cut or
renamed since the cut build no longer matches its digest, and the copy is STALE -- not applied.
A copy is never his drawing of this run and is never recorded as `drawn`.
"""
import hashlib
import math
import json
import os
import sys

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from tools import letters_lib as L
from tools import letter_skeleton as SK

# All three DEFAULT ON since 2026-10-06: adopted by Abdullah on the adopt1 measurements
# (docs/LETTERS-STATE.md). `=0` turns a level off.
ON = os.environ.get("QSVG_FAMCOPY", "1") != "0"
SKEL_ON = os.environ.get("QSVG_SKELCOPY", "1") != "0"
JOINT_ON = os.environ.get("QSVG_JOINTCOPY", "1") != "0"
# Gates, from the leave-one-out over his 348 cuts (`tools/exp_copy_levels.py`, 2026-10-05; WRONG =
# a letter IoU < 0.5 against his cut of the target; ft14 on the same letters in brackets):
#   text      fit <= 0.25: 0/237 [21]   0.25-0.5: 1/152 [30]   0.5-1.0: 29/109 [10]  -> 0.5
#   skeleton  fit <= 0.25: 0/178 [17]   0.25-0.5: 1/84  [7]    0.5-1.0: 0/10 (4 runs) -> 0.5
#   joint     sym <= 0.25: 0/188 [21] cross-family; shams pass 11 of 2,660 placements -> 0.25
#             (sym 0.25-0.5: 5/232 [19], shams pass 181 of 2,660: not a gate)
# Every wrong letter above at or under its gate is on a target whose OWN cut is held back as a
# source (p503 تم stacked and unconfirmed, p70 لجهلية name-swapped, p76 لحسا starved).
MAX_FIT = float(os.environ.get("QSVG_FAMCOPY_FIT", "0.5"))
SKEL_FIT = float(os.environ.get("QSVG_SKELCOPY_FIT", "0.5"))
JOINT_SYM = float(os.environ.get("QSVG_JOINTCOPY_SYM", "0.25"))
# Templates tried per joint, nearest in span first. A cost bound, not a quality knob: the
# ل-over-ح contexts alone hold dozens of templates and each placement is ~60 ms.
JOINT_TPL = int(os.environ.get("QSVG_JOINTCOPY_TPL", "12"))
LEVELS = ("text", "skeleton", "joint")

Z = 12                       # the scale every copy experiment measured at
STEP = 0.25                  # contour sampling, units
SX, SY = (0.6, 1.8), (0.85, 1.15)      # joint placement scale bounds (exp_joint_copy)
# QSVG_COPY_SXMIN (default 0 = off, as adopt12). A joint placement or a whole-run fit that SQUEEZES the
# source in x below this factor is refused: the next source, the next level or the model is tried.
# Measured 2026-10-21 on the 1,750 runs of adopt12 ending in [عغفق][رز] (task ain-ra-slivers,
# .cache/reports/ain-ra-slivers_2026-10-21.md): a source whose ع/ق carries a kashida (p498 لعز, p13 قر,
# p166 فر, p574 لقر), squeezed onto a target without one, lands the ownership boundary ALONG the ر's
# rising head, so the ر is drawn in two pieces with the ع/ق holding the middle of its head. Final ر/ز
# in two pieces: text copies 187 of 288 at sx < 0.8, 11 of 150 at 0.8-0.9, 2 of 300 at 0.9-1.1, 0 of 63
# above; joint copies 27 of 28 at sx < 0.75, 33 of 40 at 0.75-0.85, 5 of 529 at 0.85-1.2, 0 of 21 above.
# Stretching a source (sx > 1) is harmless: the kashida-less ع grows along its baseline.
SX_MIN = float(os.environ.get("QSVG_COPY_SXMIN", "0") or 0)
# QSVG_COPY_WHOLE (default 0 = off). A composed copy that draws a letter in MORE connected pieces
# (8-connected, each >= WHOLE_MIN of the letter, on the cutter's canvas) than the source record draws
# the letter it was copied from is refused in `apply`, at the cut and at the emit alike. The outcome
# test for the same defect: on the family above every two-piece ر is made in the composition (62 of
# 65 joint, 157 of 200 text), not in the realisation.
WHOLE = os.environ.get("QSVG_COPY_WHOLE", "0") == "1"
WHOLE_MIN = 0.02
NEAR = 2.5                   # units around a placed joint for the reverse statistic
EQUAL = 0.05                 # starts within this of a template's best p90 are equally good places
POS_TOL = 0.75               # places of one joint closer than this are the same place
# Adjacent joints in his cuts (anchor = mean of the seam pixels), 2026-10-05, 317 pairs over 348
# owned runs, in units: -1.58 (p136 لحق) and 0.67 (p76 لحسا) -- both on the suspect list, both
# `anchor-forced` because no build can realise them -- then NOTHING until 1.56, and 1.5-2.0: 7,
# 2.0-2.5: 2, 2.5-3.0: 15, 3.0-3.5: 28, ... up to 12u. The threshold sits inside the empty band.
MIN_SEP = 1.0
# A template speaks for a target pixel only if the pixel lands within MARGIN of its two letters'
# ink: twice the gate (sym <= 0.25u means the outlines agree to a quarter unit at p90).
MARGIN = 0.5

_RECS = None                 # {(page, wid, text): the hand-cut record applied (`winner`), if it states ownership}
_IDX = None                  # text -> keys, skeleton -> keys, joint context -> [(key, j)]
_LOADED = {}                 # key -> source dict or None
_TPL = {}                    # (key, j) -> template or None
_WORDS = {}                  # page -> {wid: word}
_WID = None


# ---------------------------------------------------------------------------- sources
def winner(recs):
    """Which of several records of ONE run (page, wid, text) the build applies, as an index into
    `recs` (file order): the LAST, with exact ownership (`owned`, an Inkscape or cut-sheet cut)
    outranking drawn lines whatever the order. File order is time order -- every writer appends
    (ingest_partition_verdicts --append) or replaces in place (ingest_run_svgs, which keeps one
    record per run) -- so the last line is his newest cut.

    `snapshot` has applied this rule since 2026-10-20. Until 2026-10-21 every READER took the
    FIRST record: `records()` here (setdefault), and `drawing_for` for the cut step and the
    emit (it matches by text and returns the first hit), so a re-cut appended after an older
    record of the same run was never applied -- measured on p200 كفر with a swapped copy
    appended: the cut record came out identical to adopt11's, the swap ignored. Now `records()`,
    `skip_report`, build_letter_cuts._drawn_labels and hand_skips all go through this function.
    Measured 2026-10-21: the live file (1,562 records) and every snapshot since pre-adopt8 hold
    0 runs with two records, so no shipped cut changes; this is what happens when one appears."""
    own = [i for i, r in enumerate(recs) if r.get("owned")]
    return (own or list(range(len(recs))))[-1]


def by_run(path):
    """{(page, wid, text): [(line number, record), ...]} of a hand-cut file, in file order."""
    out = {}
    if os.path.exists(path):
        for i, line in enumerate(open(path, encoding="utf-8")):
            if line.strip():
                r = json.loads(line)
                out.setdefault((r["page"], r["wid"], r["text"]), []).append((i + 1, r))
    return out


def describe(r):
    """A record in a few words for the skip rows: its provenance and what it holds."""
    n = len(r.get("cuts") or [])
    return "%s, %s" % (r.get("src") or "no src", "owned" if r.get("owned") else
                       "%d drawn line%s" % (n, "" if n == 1 else "s"))


def records():
    """The owned hand cuts, one per run: of a run's records the one `winner` picks, which is the
    one `_drawn_labels` applies to that run, so it is the one that may speak for others."""
    global _RECS
    if _RECS is None:
        from tools import build_letter_labels as B
        _RECS = {}
        for k, g in by_run(B.HAND_CUTS_PATH).items():
            r = g[winner([x for _, x in g])][1]
            if r.get("owned"):
                _RECS[k] = r
    return _RECS


def reset():
    """Forget everything loaded (tests, leave-one-out)."""
    global _RECS, _IDX, _NAMES, _QUAR
    _RECS = _IDX = _NAMES = _QUAR = None
    _LOADED.clear()
    _TPL.clear()
    _ELIG.clear()


# ---------------------------------------------------------------------------- which cuts may speak
# A record stays in the truth set whatever happens here; these rules decide only whether it may
# be COPIED onto other runs (coordinator, 2026-10-05). Each is derived from the record, none is a list.
#   chain     `letter_chain` must find the naming `consistent`, or `unsettled-2`. A record the
#             chain would relabel, or whose pieces are not a chain at all, names some piece out of
#             order: copying it would spread the error (p70 لجهلية, p325 حتى, the three سميع).
#   stacked   an `unsettled-2` solid whose two pieces overlap in x past STACKED is one letter drawn
#             above the other: "further right" cannot name them, so the names wait for his
#             confirmation (`docs/defects/volunteers/names.jsonl`, matched on the pieces' key).
#   starved   a letter under STARVED of the run's ink is a broken cut (p76 لحسا, p136 لحق at
#             0.15%, p556 لحمد at 0.72%); over the 101 records ingested 2026-10-05 the lowest
#             share was 7.0%, so the threshold sits inside an empty band.
STACKED = 0.5        # = cut_sheet.STACKED: x-overlap of the narrower piece; empty band 0.29-0.73
STARVED = 0.02
# His name confirmations. An arm build points QSVG_COPY_NAMES at a frozen copy, so a confirmation
# that arrives mid-build cannot give two workers (or the cut build and the emit) different sources.
NAMES = os.environ.get("QSVG_COPY_NAMES") or os.path.join(L.ROOT, "docs", "defects", "volunteers", "names.jsonl")
_ELIG = {}
_NAMES = None


def _xover(a, b):
    w = min(a[1] - a[0], b[1] - b[0])
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) / w if w > 1e-9 else 0.0


PICKS = os.environ.get("QSVG_COPY_PICKS") or os.path.join(os.path.dirname(NAMES), "name_picks.jsonl")


def _confirmed():
    """{(page, wid, text): (file, pieces key or None)} where HIS last word on a run's letter names
    -- across the check list (`names.jsonl`: confirmed / recoloured) and the side-by-side picks
    (`name_picks.jsonl`: swap / saved) -- is an answer. Later rows replace earlier ones per file."""
    global _NAMES
    if _NAMES is None:
        import re
        _NAMES = {}
        rows = []
        for path in (NAMES, PICKS):
            if os.path.exists(path):
                rows += [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
        last = {}
        for r in sorted(rows, key=lambda r: r.get("t", "")):
            last[os.path.basename(r.get("f") or "")] = r
        for f, r in last.items():
            m = re.match(r"p(\d+)_(.+)_([^_]+)\.svg$", f)
            ok = r.get("verdict") in ("confirmed", "recoloured") or r.get("choice") in ("swap", "saved")
            if m and ok and "abdullah" in (r.get("who") or "").lower():
                _NAMES[(int(m.group(1)), m.group(2).replace("-", ":"), m.group(3))] = (f, r.get("key"))
    return _NAMES


def _run_file(f):
    import glob
    defects = os.path.join(L.ROOT, "docs", "defects")
    return next(iter(sorted(glob.glob(os.path.join(defects, "cut-*", os.path.basename(f))))), None)


def _file_pieces(path):
    """(pieces key, {letter: [page polygons]}) of a run file as it is now. The key is
    cut_sheet._pieces_key: a re-cut changes it, a recolour does not."""
    import re
    s = open(path, encoding="utf-8").read()
    head = re.search(r"<svg\b([^>]*)>", s, re.S).group(1)
    x0 = float(re.search(r'data-x0="([^"]+)"', head).group(1))
    y1 = float(re.search(r'data-y1="([^"]+)"', head).group(1))
    art = re.search(r'<g id="artwork">(.*?)</g>', s, re.S)
    ps = re.findall(r'<path id="L(\d+)" d="([^"]*)"', art.group(1) if art else "")
    key = hashlib.sha1("\n".join(sorted(d for _, d in ps)).encode("utf-8")).hexdigest()[:16] if ps else None
    by = {}
    for k, d in ps:
        by.setdefault(int(k), []).extend([[(x0 + x, y1 - y) for x, y in poly] for poly in L.flatten(d)])
    return key, by


def _record_is_file(rec, by):
    """Does the hand-cut record name the pieces as the run file does now? A recolour or a pick
    renames the FILE; the record follows only when it is ingested again."""
    n = len(rec["owned"])
    if sorted(by) != list(range(n)):
        return False
    allp = [p for k in range(n) for p in by[k]]
    x0, y0, x1, y1 = L.bbox(allp)
    fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
    for k in range(n):
        a = L.raster([list(p) for p in by[k]], *fr, 8)
        b = L.raster([list(p) for p in rec["owned"][str(k)]], *fr, 8)
        h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
        a, b = a[:h, :w], b[:h, :w]
        if (a & b).sum() < 0.9 * max(1, (a | b).sum()):
            return False
    return True


FROZEN = os.environ.get("QSVG_COPY_SOURCES")    # an arm's frozen verdicts (`--freeze`), or None
_FROZEN = None


def _md5(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def _check_frozen_handcuts():
    """Frozen verdicts are only true of the hand cuts they were derived from. A freeze records the
    file's md5; building against any other file is refused, not noted (audit 2026-10-07)."""
    from tools import build_letter_labels as B
    want = json.load(open(FROZEN, encoding="utf-8")).get("hand_cuts_md5")
    if want and _md5(B.HAND_CUTS_PATH) != want:
        raise SystemExit("family_copy: %s was frozen from hand cuts md5 %s, but %s is %s -- "
                         "re-freeze, or point QSVG_HANDCUTS at the snapshot it was frozen from"
                         % (FROZEN, want, B.HAND_CUTS_PATH, _md5(B.HAND_CUTS_PATH)))


def eligibility(key):
    """(may this cut be a copy source, why not). Needs the source geometry -- unless the arm
    runs on frozen verdicts (QSVG_COPY_SOURCES), which the cut build and the emit then share."""
    global _FROZEN
    key = tuple(key)
    if key in _ELIG:
        return _ELIG[key]
    if FROZEN:
        if _FROZEN is None:
            _FROZEN = {_unk(k): v for k, v in json.load(open(FROZEN, encoding="utf-8"))["verdicts"].items()}
            _check_frozen_handcuts()
        why = _FROZEN.get(key, "not-frozen")
        _ELIG[key] = (why is None, why)
        return _ELIG[key]
    from tools.letter_chain import chain
    s = source(key, gate=False)
    if s is None:
        out = (False, "unloadable")
    else:
        lab, ink, n = s["lab"], s["ink"], s["n"]
        tot = max(1, int(ink.sum()))
        ch = chain(lab, ink, n)
        out = (True, None)
        if min(int((lab == k).sum()) for k in range(n)) / tot < STARVED:
            out = (False, "starved")
        elif ch["status"] not in ("consistent", "unsettled-2"):
            out = (False, "chain-" + ch["status"])
        else:
            # Stacked is the cut page's own test (`cut_sheet._doubt`: a solid cut into exactly two
            # PIECES overlapping in x past STACKED), asked of the run file, so this rule and his check
            # list cannot disagree. A record with no run file falls back to the same test on the
            # letters of each unsettled-2 solid. (The two differ on a kaf, drawn in several pieces.)
            path = _run_file("p%03d_%s_%s.svg" % (key[0], key[1].replace(":", "-"), key[2]))
            if path:
                from tools import cut_sheet as _CS
                stacked = "stacked" in ((_CS._doubt(path) or {}).get("why") or [])
            else:
                stacked = False
                for x in ch["solids"]:
                    if x["status"] == "unsettled-2":
                        cols = [np.nonzero((lab == l).any(0))[0] for l in x["labels"]]
                        stacked |= _xover(*[(c.min(), c.max() + 1) for c in cols]) >= STACKED
            if stacked:
                conf = _confirmed().get(key)
                path = _run_file(conf[0]) if conf else None
                fk, by = _file_pieces(path) if path else (None, {})
                if not conf or (conf[1] and conf[1] != fk) or not _record_is_file(records()[key], by):
                    out = (False, "stacked-unconfirmed")
    _ELIG[key] = out
    return out


def sources():
    """The owned records that may be copied onto other runs."""
    return [k for k in sorted(records()) if eligibility(k)[0]]


def quarantined(key):
    """The copy LEVELS a frozen arm withholds this source from (`quarantine_sources.py`): a set of
    "text" / "skeleton" / "joint". The source stays eligible at every other level. Only a freeze
    carries a quarantine; without one, or without the key, nothing is withheld."""
    global _QUAR
    if not FROZEN:
        return frozenset()
    if _QUAR is None:
        q = json.load(open(FROZEN, encoding="utf-8")).get("quarantine") or {}
        _QUAR = {_unk(k): frozenset(v["levels"] if isinstance(v, dict) else v) for k, v in q.items()}
    return _QUAR.get(tuple(key), frozenset())


_QUAR = None


def _index():
    global _IDX
    if _IDX is None:
        by_text, by_skel, by_ctx = {}, {}, {}
        for key in sources():
            text = key[2]
            q = quarantined(key)
            if "text" not in q:
                by_text.setdefault(text, []).append(key)
            sk = SK.skel_key_or_none(text)
            if sk is not None and "skeleton" not in q:
                by_skel.setdefault(sk, []).append(key)
            ctxs = [] if "joint" in q else (SK.joint_contexts(text) or [])
            for j, ctx in enumerate(ctxs):
                by_ctx.setdefault(ctx, []).append((key, j))
        _IDX = (by_text, by_skel, by_ctx)
    return _IDX


def contour(polys):
    return np.asarray(L.resample(polys, STEP), dtype=float)


def _word(page, wid):
    if page not in _WORDS:
        if len(_WORDS) > 64:               # sources are spread over ~250 pages; bound the memory
            _WORDS.clear()
        _WORDS[page] = {w["wid"]: w for w in L.read_words(page)[0]}
    return _WORDS[page].get(wid)


def digest(rec, polys):
    """What a copy depends on from its source: his ownership and the source's ink."""
    h = hashlib.sha1(json.dumps({"text": rec["text"], "owned": rec["owned"]}, sort_keys=True,
                                ensure_ascii=False).encode("utf-8"))
    for p in polys:
        h.update(np.round(np.asarray(p, dtype=float), 3).tobytes())
    return h.hexdigest()[:16]


def source(key, gate=True):
    """A cut run as a copy source: contour, frame, ownership raster, nearest-owner raster.
    None if it cannot be loaded or (with `gate`) may not be copied (`eligibility`)."""
    key = tuple(key)
    if gate and key in records() and not eligibility(key)[0]:
        return None
    if key in _LOADED:
        return _LOADED[key]
    from tools import build_letter_labels as B
    out = None
    rec = records().get(key)
    w = _word(key[0], key[1]) if rec is not None else None
    if w is not None:
        letters, runs = B.align_runs(w)
        got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == key[2]), None)
        if got is not None:
            lig, idx = got
            polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
            n = len(idx)
            if polys and all(rec["owned"].get(str(k)) for k in range(n)):
                x0, y0, x1, y1 = L.bbox(polys)
                fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
                ink = L.raster([list(p) for p in polys], *fr, Z)
                lab = np.full(ink.shape, -1, dtype=np.int16)
                for k in range(n):
                    lab[L.raster([list(p) for p in rec["owned"][str(k)]], *fr, Z) & ink] = k
                if all((lab == k).any() for k in range(n)):
                    # every source cell answers with the owner of its nearest source ink
                    _, (ri, ci) = ndimage.distance_transform_edt(lab < 0, return_indices=True)
                    owner = lab[ri, ci]
                    lab = np.where(ink, owner, -1).astype(np.int16)    # seam ink takes its nearest owner
                    out = {"key": key, "n": n, "contour": contour(polys), "fr": fr, "ink": ink,
                           "lab": lab, "owner": owner, "digest": digest(rec, polys)}
    _LOADED[key] = out
    return out


# ---------------------------------------------------------------------------- whole-run copy
def fit(src, dst, iters=12):
    """(sx, sy, tx, ty) taking src points onto dst: bbox start, then ICP. No rotation."""
    s0, s1, d0, d1 = src.min(0), src.max(0), dst.min(0), dst.max(0)
    sx = (d1[0] - d0[0]) / max(1e-6, s1[0] - s0[0])
    sy = (d1[1] - d0[1]) / max(1e-6, s1[1] - s0[1])
    tx, ty = d0[0] - s0[0] * sx, d0[1] - s0[1] * sy
    tree = cKDTree(dst)
    for _ in range(iters):
        cur = np.stack([src[:, 0] * sx + tx, src[:, 1] * sy + ty], 1)
        tgt = dst[tree.query(cur)[1]]
        for k in (0, 1):
            a, b = src[:, k], tgt[:, k]
            va = a - a.mean()
            sc = float((va * (b - b.mean())).sum() / max(1e-9, (va * va).sum()))
            off = float(b.mean() - sc * a.mean())
            if k == 0:
                sx, tx = sc, off
            else:
                sy, ty = sc, off
    cur = np.stack([src[:, 0] * sx + tx, src[:, 1] * sy + ty], 1)
    resid = float(np.percentile(tree.query(cur)[0], 90))
    return (sx, sy, tx, ty), resid


def _canvas_points(meta):
    ink = meta["ink"].astype(bool)
    rr, cc = np.nonzero(ink)
    z = meta["z"]
    return ink, rr, cc, meta["x0"] + (cc + .5) / z, meta["y0"] + (rr + .5) / z


def _carry(src, T, meta):
    """The source's ownership on the target canvas, through the transform T."""
    sx, sy, tx, ty = T
    ink, rr, cc, px, py = _canvas_points(meta)
    qx, qy = (px - tx) / sx, (py - ty) / sy
    fr, own = src["fr"], src["owner"]
    c = np.clip(np.floor((qx - fr[0]) * Z).astype(int), 0, own.shape[1] - 1)
    r = np.clip(np.floor((qy - fr[1]) * Z).astype(int), 0, own.shape[0] - 1)
    lab = np.full(ink.shape, -1, dtype=np.int64)
    lab[rr, cc] = own[r, c]
    return lab


def best_whole(keys, rp, n, exclude=None):
    """The best-fitting source among `keys`: (key, fit, T) or None. No gate."""
    dst = contour(rp)
    if len(dst) < 8:
        return None
    best = None
    for key in keys:
        if exclude is not None and (key[0], key[1]) == exclude:
            continue
        s = source(key)
        if s is None or s["n"] != n:
            continue
        T, resid = fit(s["contour"], dst)
        if SX_MIN and T[0] < SX_MIN:
            continue                    # QSVG_COPY_SXMIN: a source squeezed in x is another glyph
        if best is None or resid < best[1]:
            best = (key, resid, T)
    return best


def _whole_prov(level, key, resid, T):
    return {"level": level, "from": [list(key)], "fit": round(float(resid), 4),
            "T": [[float(v) for v in T]], "digest": {_k(key): source(key)["digest"]}}


def _k(key):
    return "%d|%s|%s" % tuple(key)


def _unk(s):
    p, w, t = s.split("|", 2)
    return int(p), w, t


# ---------------------------------------------------------------------------- joint copy
_POS = {"I": "initial", "M": "medial", "F": "final", "X": "isolated"}
_HAND_W = {"ا": 0.4, "ء": 0.5, "ر": 0.8, "ز": 0.8, "د": 0.8, "ذ": 0.8, "و": 0.8, "ب": 1.4, "ت": 1.4,
           "ث": 1.4, "ن": 1.1, "ي": 1.2, "ى": 1.2, "س": 1.7, "ش": 1.7, "ص": 1.8, "ض": 1.8, "ك": 1.4,
           "ل": 0.9, "م": 1.0, "ه": 1.0, "ة": 1.0, "ف": 1.3, "ق": 1.3}     # assign_words.WIDTH


def widths(text):
    """Expected drawn width per letter: the calibrated per-(letter, form) table
    (`.cache/letter-widths.json`, least squares over ligature spans, no hand cut in it), else
    assign_words' hand widths. Same prior as exp_joint_copy."""
    global _WID
    if _WID is None:
        p = os.path.join(L.ROOT, ".cache", "letter-widths.json")
        _WID = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    out = []
    for ch, f in zip(text, SK.forms(text)):
        e = _WID.get(ch, {})
        got = e.get(_POS[f]) or e.get("medial") or e.get("initial") or e.get("final") or e.get("isolated")
        out.append(got["width"] if got and got["samples"] >= 3 else _HAND_W.get(ch, 1.0) * 8.0)
    return out


def _seam(lab, a, b, fr):
    A, Bm = lab == a, lab == b
    nb = np.zeros_like(A)
    nb[1:, :] |= A[:-1, :]
    nb[:-1, :] |= A[1:, :]
    nb[:, 1:] |= A[:, :-1]
    nb[:, :-1] |= A[:, 1:]
    s = Bm & nb
    if not s.any():
        return None
    yy, xx = np.nonzero(s)
    return fr[0] + (xx.mean() + .5) / Z, fr[1] + (yy.mean() + .5) / Z


def _baseline(ink, fr):
    return fr[1] + (int(np.argmax(ink.sum(1))) + .5) / Z


def template(key, j):
    """Joint j of a cut run: outline points on letters j, j+1, their ownership, the joint anchor."""
    tk = (tuple(key), j)
    if tk in _TPL:
        return _TPL[tk]
    out = None
    s = source(key)
    if s is not None and 0 <= j < s["n"] - 1:
        lab, fr, pts, near = s["lab"], s["fr"], s["contour"], s["owner"]
        c = np.clip(np.floor((pts[:, 0] - fr[0]) * Z).astype(int), 0, lab.shape[1] - 1)
        r = np.clip(np.floor((pts[:, 1] - fr[1]) * Z).astype(int), 0, lab.shape[0] - 1)
        o = near[r, c]
        tp = pts[(o == j) | (o == j + 1)]
        m2 = (lab == j) | (lab == j + 1)
        if len(tp) >= 12 and (lab == j).any() and (lab == j + 1).any():
            d2, (r2, c2) = ndimage.distance_transform_edt(~m2, return_indices=True)
            a = _seam(lab, j, j + 1, fr) or _seam(lab, j + 1, j, fr)
            if a is None:                  # the two letters do not touch: midway between their inks
                ya, xa = np.nonzero(lab == j)
                yb, xb = np.nonzero(lab == j + 1)
                a = (fr[0] + ((xa.min() + xb.max()) / 2. + .5) / Z,
                     fr[1] + ((ya.mean() + yb.mean()) / 2. + .5) / Z)
            xs = np.nonzero(m2.any(0))[0]
            out = {"key": tuple(key), "j": j, "pts": tp, "own2": lab[r2, c2], "d2": d2 / Z, "fr": fr,
                   "anchor": a, "base": _baseline(s["ink"], fr),
                   "span": (xs.max() - xs.min() + 1) / Z}
    _TPL[tk] = out
    return out


def target(rp, text):
    """What placement may read of a target: its ink and contour, nothing of any cut."""
    pts = contour(rp)
    x0, y0, x1, y1 = L.bbox(rp)
    fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
    ink = L.raster([list(p) for p in rp], *fr, Z)
    w = np.array(widths(text), dtype=float)
    cum = np.cumsum(w) / w.sum()
    xe = [x1 - (x1 - x0) * cum[k] for k in range(len(text) - 1)]
    edges = [x1] + xe + [x0]
    return {"pts": pts, "tree": cKDTree(pts), "grid": _nn_grid(pts), "base": _baseline(ink, fr), "xe": xe,
            "width": x1 - x0, "span": [edges[k] - edges[k + 2] for k in range(len(text) - 1)]}


GRID = 0.125                 # nearest-point lookup cell for the ICP iterations, units


def _nn_grid(pts, pad=16.0):
    """Nearest target contour point for every GRID cell around the run. The ICP iterations look
    correspondences up here (to within GRID/sqrt(2)); every statistic a gate reads is computed
    with the exact KD tree. Measured on p4 يبصر: 16 KD queries were 90% of a placement's time."""
    x0, y0 = pts.min(0) - pad
    x1, y1 = pts.max(0) + pad
    W, H = int(np.ceil((x1 - x0) / GRID)) + 1, int(np.ceil((y1 - y0) / GRID)) + 1
    occ = np.full((H, W), -1, dtype=np.int64)
    occ[((pts[:, 1] - y0) / GRID).astype(int), ((pts[:, 0] - x0) / GRID).astype(int)] = np.arange(len(pts))
    _, (ri, ci) = ndimage.distance_transform_edt(occ < 0, return_indices=True)
    return (float(x0), float(y0), occ[ri, ci])


def _nn(grid, x, y):
    x0, y0, idx = grid
    c = np.clip(((x - x0) / GRID).astype(int), 0, idx.shape[1] - 1)
    r = np.clip(((y - y0) / GRID).astype(int), 0, idx.shape[0] - 1)
    return idx[r, c]


def _icp_multi(tp, tree, dst_pts, T0, iters=15, grid=None):
    """ICP from every start at once: T0 (S, 4) of (sx, sy, tx, ty). Scale clipped to SX/SY.
    Correspondences from `grid` when given (approximate), the final distances always exact."""
    T = np.array(T0, dtype=float)
    S_, N = len(T), len(tp)
    mu = tp.mean(0)
    va = tp - mu
    vv = (va * va).sum(0)
    for _ in range(iters):
        cx = tp[None, :, 0] * T[:, :1] + T[:, 2:3]
        cy = tp[None, :, 1] * T[:, 1:2] + T[:, 3:4]
        if grid is not None:
            idx = _nn(grid, cx.ravel(), cy.ravel()).reshape(S_, N)
        else:
            idx = tree.query(np.stack([cx.ravel(), cy.ravel()], 1))[1].reshape(S_, N)
        tgt = dst_pts[idx]
        for k, lim in ((0, SX), (1, SY)):
            b = tgt[:, :, k]
            sc = (va[None, :, k] * (b - b.mean(1, keepdims=True))).sum(1) / max(1e-9, vv[k])
            sc = np.clip(sc, lim[0], lim[1])
            T[:, k] = sc
            T[:, 2 + k] = b.mean(1) - sc * mu[k]
    cx = tp[None, :, 0] * T[:, :1] + T[:, 2:3]
    cy = tp[None, :, 1] * T[:, 1:2] + T[:, 3:4]
    cur = np.stack([cx, cy], 2)
    d = tree.query(cur.reshape(-1, 2))[0].reshape(S_, N)
    return T, cur, d


def place(tpl, tgt, k):
    """Every equally good place of a template at target joint k: [(x, y, sym, fwd, T)], one per
    distinct place. `fwd` is template->target p90; `sym` adds target->template p90 near the joint."""
    xe, bt = tgt["xe"][k], tgt["base"]
    ax, ay = tpl["anchor"]
    W = min(max(0.2 * tgt["width"], 3.0), 10.0)
    T0 = [(1.0, 1.0, xe + dx - ax, bt - tpl["base"] + dy)
          for dx in np.arange(-W, W + 1e-6, 0.75) for dy in (-1.5, 0.0, 1.5)]
    Ts, curs, ds = _icp_multi(tpl["pts"], tgt["tree"], tgt["pts"], T0, grid=tgt.get("grid"))
    p90 = np.percentile(ds, 90, axis=1)
    out = []
    for i in np.nonzero(p90 <= p90.min() + EQUAL)[0]:
        sx, sy, tx, ty = Ts[i]
        A = (ax * sx + tx, ay * sy + ty)
        dn = np.hypot(tgt["pts"][:, 0] - A[0], tgt["pts"][:, 1] - A[1]) < NEAR
        rev = float(np.percentile(cKDTree(curs[i]).query(tgt["pts"][dn])[0], 90)) if dn.sum() >= 5 else 9.9
        out.append((float(A[0]), float(A[1]), max(float(p90[i]), rev), float(p90[i]),
                    [float(v) for v in Ts[i]]))
    out.sort(key=lambda c: (c[2], c[0]))
    kept = []
    for c in out:                           # one place per POS_TOL: its best start
        if all(abs(c[0] - q[0]) >= POS_TOL for q in kept):
            kept.append(c)
    return kept


def _cluster(cands):
    """Places of one joint, pooled over templates: [{x, sym, support, members}], members one per
    template (its best candidate in the place)."""
    cl = []
    for c in sorted(cands, key=lambda c: (c["x"], c["sym"])):
        if cl and c["x"] - cl[-1]["xs"][-1] < POS_TOL:
            cl[-1]["xs"].append(c["x"])
            cl[-1]["all"].append(c)
        else:
            cl.append({"xs": [c["x"]], "all": [c]})
    out = []
    for g in cl:
        mem = {}
        for c in sorted(g["all"], key=lambda c: c["sym"]):
            mem.setdefault((c["src"], c["j"]), c)
        m = sorted(mem.values(), key=lambda c: (c["sym"], c["src"], c["j"]))
        out.append({"x": float(np.median(g["xs"])), "sym": m[0]["sym"], "support": len(m), "members": m})
    return out


def _dp(places, xe):
    """One place per joint, in reading order (joint k right of joint k+1 by >= MIN_SEP), nearest
    the expected positions; ties to more support, then a better fit. None if no order exists."""
    nj = len(places)
    cost = [[abs(p["x"] - xe[k]) - 1e-3 * p["support"] + 1e-2 * p["sym"] for p in places[k]]
            for k in range(nj)]
    if _DP_LOOSE_W:
        # QSVG_JOINT_REPICK only (see `repick`): a place pays REPICK_W units per unit of fit above the strict gate
        cost = [[c + _DP_LOOSE_W * max(0.0, p["sym"] - REPICK_STRICT) for c, p in zip(cost[k], places[k])]
                for k in range(nj)]
    best = [dict() for _ in range(nj)]
    for c, v in enumerate(cost[0]):
        best[0][c] = (v, None)
    for k in range(1, nj):
        for c, v in enumerate(cost[k]):
            prev = [(best[k - 1][b][0], b) for b in best[k - 1]
                    if places[k - 1][b]["x"] - places[k][c]["x"] >= MIN_SEP]
            if prev:
                pv, pb = min(prev)
                best[k][c] = (pv + v, pb)
    if not best[-1]:
        return None
    c = min(best[-1], key=lambda b: best[-1][b][0])
    out = [c]
    for k in range(nj - 1, 0, -1):
        c = best[k][c][1]
        out.append(c)
    return out[::-1]


# QSVG_JOINTCOPY_TPL2 (default 0 = off; -1 = no cap). JOINT_TPL is a cost bound, and it became a quality
# knob the day the source set grew: the 70 cut-v5/v6 records of adopt12 added templates whose span sat
# NEARER the target than the templates that fitted, pushed those out of the top 12, and 116 joint copies
# adopt11 had made (103 at the loose gate, 13 at the strict) came back None in adopt12 and fell to the
# model (dropped-copies, 2026-10-21: every one of them is found again with the cap lifted). With the
# switch above JOINT_TPL, a run the capped search leaves WITHOUT a copy is searched once more with the cap
# at the switch's value. The first pass is unchanged, so every run that found a copy under the cap keeps
# it byte for byte; a copy the second pass finds says so in its provenance ("tpl": the cap that found it).
JOINT_TPL2 = int(os.environ.get("QSVG_JOINTCOPY_TPL2", "0"))


def find_joint(page, wid, text, rp, n, gate=None, keep=None, max_tpl=None):
    """A joint-level copy for this run, or None. `keep(key)` filters template sources (leave-one-
    out, cross-family); the run's own cut is never a source. Returns the provenance."""
    gate = JOINT_SYM if gate is None else gate
    retry = max_tpl is None and (JOINT_TPL2 < 0 or JOINT_TPL2 > JOINT_TPL)
    max_tpl = JOINT_TPL if max_tpl is None else max_tpl
    out = _find_joint_capped(page, wid, text, rp, n, gate, keep, max_tpl)
    if out is None and retry:
        cap = 10 ** 6 if JOINT_TPL2 < 0 else JOINT_TPL2
        out = _find_joint_capped(page, wid, text, rp, n, gate, keep, cap)
        if out is not None:
            out["tpl"] = cap
    return out


def _find_joint_capped(page, wid, text, rp, n, gate, keep, max_tpl):
    ctxs = SK.joint_contexts(text)
    if not ctxs or len(ctxs) != n - 1:
        return None
    by_ctx = _index()[2]
    per = []
    for k_, ctx in enumerate(ctxs):
        tk = [(key, j) for key, j in by_ctx.get(ctx, ())
              if (key[0], key[1]) != (page, wid) and (keep is None or keep(key))]
        if NEXTCTX:
            ok = [(key, j) for key, j in tk if nextctx_ok(text, k_, key[2], j)]
            tk = ok if ok or not NEXTCTX_KEEP else tk        # QSVG_JOINT_NEXTCTX_KEEP: no agreeing source -> all
        if not tk:
            return None
        per.append(tk)
    tgt = target(rp, text)
    places = [None] * (n - 1)
    dropped = []                                                       # QSVG_NEWSRC_FIT only
    for k in sorted(range(n - 1), key=lambda k: (len(per[k]), k)):     # the scarcest joint first
        tpls = [t for t in (template(key, j) for key, j in per[k]) if t is not None]
        tpls.sort(key=lambda t: (abs(np.log(max(t["span"], 1e-3) / max(tgt["span"][k], 1e-3))), t["key"], t["j"]))
        cands = _joint_cands(tpls, tgt, k, gate, max_tpl, dropped)
        if not cands:
            return None
        places[k] = _cluster(cands)
        if _SOLO_MAX:
            # QSVG_JOINT_REPICK_SOLO (repick only): a loose place one template stands for must fit within this
            places[k] = [p for p in places[k] if p["support"] > 1 or p["sym"] <= _SOLO_MAX]
            if not places[k]:
                return None
    choice = _dp(places, tgt["xe"])
    if choice is None:
        return None
    joints, srcs = [], set()
    for k, c in enumerate(choice):
        p = places[k][c]
        joints.append({"k": k, "x": round(p["x"], 3), "sym": round(p["sym"], 4),
                       "votes": [{"src": list(m["src"]), "j": m["j"], "T": m["T"], "sym": round(m["sym"], 4)}
                                 for m in p["members"]]})
        srcs.update(m["src"] for m in p["members"])
    out = {"level": "joint", "from": [list(s) for s in sorted(srcs)],
           "fit": round(max(j["sym"] for j in joints), 4), "joints": joints,
           "digest": {_k(s): source(s)["digest"] for s in sorted(srcs)}}
    if dropped:
        out["newsrc_dropped"] = sorted(dropped)    # QSVG_NEWSRC_FIT: [joint, new places refused, best old sym]
    return out


# QSVG_JOINT_NEXTCTX (default 0 = off), 2026-11-15, his rule (badsrc sheet, p322 قبلك): "they are two different shapes, lam
# with kaf after it has a curve at end" -- a ل before ك keeps a curved foot (his p74 قبلك), a ل before ى is a straight stem
# and the letter before takes the baseline up to it (his p315 لمثلى); "similar to any laam with ا after it or straight line
# too". Both records are right. A joint context is the two letters AT the joint (ب|ل = ث|ل), so p315's straight-stem ل was
# carried into قبلك. With the switch on, a source joint (a|b) speaks for a target joint (a|b) only if the letter AFTER b
# agrees (NEXT_KEY: same class, or both runs end at b) -- at the cut (`_find_joint_capped`, `find_partial`, so also
# QSVG_JOINT_REPICK and QSVG_COPY_TEXT_SXMAX) and at the emit for a cut record made without it (`nextctx`: the disagreeing
# votes are dropped; a joint left with none is searched again, strict gate then loose; none found -> no copy, said out
# loud). Scope NEXTCTX_SCOPE: the letters b it applies to, measured on his records (.cache/reports/joint_nextctx.md): copying
# joint (a|b) between his own records, a source whose next letter differs fits worse on 674 of 1,413 target joints and
# better on 443 (+0.04 u2 median) -- but a source whose letter BEFORE a differs is off by as much (+0.05), so for most
# letters it is "more shared context, closer cut", not a shape rule, and as a filter on every letter it would empty
# 15,952 of 19,933 joint copies' joints (adopt22). For ل his "foot" class is a shape: a foot target copied from stem
# sources is worse on 10 of 12 joints (+0.47 u2), driven by ل before ا. So the default scope is ل alone.
NEXTCTX = os.environ.get("QSVG_JOINT_NEXTCTX", "0") == "1"
NEXTCTX_SCOPE = os.environ.get("QSVG_JOINT_NEXTCTX_SCOPE", "ل")     # letters b it applies to; "*" = every letter
# The class of the letter after b. For ل his two (2026-11-15, "I think end ك or ا or ل after ل give it similar shape"): a
# final ك, an ا or a ل after it -> "foot" (the curved foot of his p74 قبلك); any other letter -> "stem" (his p315 لمثلى).
# Every other b: the skeleton class+form of the letter after it.
def _next_class_lam(ch, form):
    return "foot" if ch in "ال" or (ch == "ك" and form in "FX") else "stem"


NEXT_CLASS = {"ل": _next_class_lam}


def next_key(text, k):
    """What follows joint k (letters k|k+1) of a run: '$' when k+1 ends the run, else the class of letter k+2 --
    NEXT_CLASS of letter k+1 when it has one, else letter k+2's skeleton class+form."""
    if k + 2 >= len(text):
        return "$"
    cls = NEXT_CLASS.get(text[k + 1])
    if cls is not None:
        return cls(text[k + 2], SK.forms(text)[k + 2])
    try:
        return SK.skel_letters(text)[k + 2]
    except KeyError:
        return text[k + 2]


# QSVG_JOINT_NEXTCTX_ONEWAY=1: only a target whose class is "foot" is held to its class (his records: a foot target copied
# from stem sources is worse on 10 of 12 joints; a stem target copied from foot sources on 24 of 57, better on 33).
NEXTCTX_ONEWAY = os.environ.get("QSVG_JOINT_NEXTCTX_ONEWAY", "0") == "1"
# QSVG_JOINT_NEXTCTX_KEEP=1: a joint with NO agreeing source keeps the disagreeing ones (a preference, not a filter), so the
# switch never takes a copy away: mushaf-wide (adopt22's records) 200 of the 287 copies whose joint loses every source
# find no other copy and would fall to the model.
NEXTCTX_KEEP = os.environ.get("QSVG_JOINT_NEXTCTX_KEEP", "0") == "1"


def nextctx_ok(text, k, stext, j):
    """QSVG_JOINT_NEXTCTX: may joint j of source run `stext` speak for joint k of target run `text`."""
    if NEXTCTX_SCOPE != "*" and text[k + 1] not in NEXTCTX_SCOPE:
        return True
    want = next_key(text, k)
    if NEXTCTX_ONEWAY and want != "foot" and text[k + 1] in NEXT_CLASS:
        return True
    return want == next_key(stext, j)


_NEXTCTX = {}


def _nextctx_joints(joints, text):
    """(joints with the disagreeing votes dropped, any joint left empty, any vote dropped)."""
    out, empty, fewer = [], False, False
    for jt in joints:
        vs = [v for v in jt["votes"] if nextctx_ok(text, jt["k"], v["src"][2], v["j"])]
        empty |= not vs
        fewer |= len(vs) < len(jt["votes"])
        out.append(dict(jt, votes=vs, sym=min((v["sym"] for v in vs), default=jt["sym"])))
    return out, empty, fewer


def nextctx(prov, page, wid, text, rp, n, notes=None):
    """QSVG_JOINT_NEXTCTX at the emit: the copy `prov` with every vote of a disagreeing source dropped. A joint copy with a
    joint left with no vote is searched again (strict gate, then the loose one); a joint-partial copy loses the part (a
    tooth's two joints) that has one. None when no copy is left. A copy every vote of which agrees is `prov` itself."""
    if not (NEXTCTX and prov and prov.get("level") in ("joint", PARTIAL)):
        return prov
    key = (page, wid, text, prov.get("level"))
    if key not in _NEXTCTX:
        why, res = None, prov
        if prov["level"] == "joint":
            joints, empty, fewer = _nextctx_joints(prov.get("joints", []), text)
            if empty:
                res = None
                for g in (JOINT_SYM, REPICK_LOOSE):
                    res = _find_joint_capped(page, wid, text, rp, n, g, None, int(prov.get("tpl") or JOINT_TPL))
                    if res is not None:
                        break
                why = "research" if res is not None else "dropped"
                if res is None and NEXTCTX_KEEP:
                    why, res = "kept", prov
            elif fewer:
                why, res = "votes", dict(prov, joints=joints, fit=round(max(jt["sym"] for jt in joints), 4))
        else:
            parts, fewer = [], False
            for pt in prov.get("parts", []):
                joints, empty, f = _nextctx_joints(pt["joints"], text)
                fewer |= f or empty
                if not empty:
                    parts.append(dict(pt, joints=joints, fit=max(jt["sym"] for jt in joints)))
            if not parts:
                why, res = "dropped", None
            elif fewer:
                why, res = "votes", dict(prov, parts=parts, fit=round(max(pt["fit"] for pt in parts), 4))
        if why == "votes":
            js = res["joints"] if res["level"] == "joint" else [jt for pt in res["parts"] for jt in pt["joints"]]
            srcs = sorted({tuple(v["src"]) for jt in js for v in jt["votes"]})
            res["from"] = [list(s) for s in srcs]
            res["digest"] = {_k(s): source(s)["digest"] for s in srcs}
        _NEXTCTX[key] = (why, res)
    why, res = _NEXTCTX[key]
    if why and notes is not None:
        notes.append("copy-nextctx-%s:%s" % (why, text))
    return res


# QSVG_JOINT_REPICK (default 0 = off), 2026-11-08, his adopt21-vs-adopt22 sheet (لشيطن p88/p400/p444/p480/p308, بسلطن p532,
# تقتلو p285/p513: adopt21 right 8, adopt22 right 0). `_dp` picks one place per joint by distance to the expected joint
# and weighs the fit at 1e-2 per unit, so ONE new template placed at sym 0.46-0.49 (the loose gate is 0.5) a third of a unit
# nearer the expected joint beat a place of 12 templates at sym 0.16 (تقتلو joint 0: p265 بقطع over يقطين/نفسهم/نفسكم)
# or of one at 0.31 (لشيطن joint 3: p236 لشيطن over p514 ببطن). The copy then drew the joint wrong and skin-fix/loop-fix
# re-cut it. With the switch on, the EMIT re-runs the loose joint search of a joint-level copy that has a joint above
# the strict gate (REPICK_STRICT, 0.25), with a place paying REPICK_W units of distance per unit of fit above that gate,
# and replays the copy it then picks; a run whose pick does not change keeps its recorded provenance object as it is.
# It needs no re-cut: the same sources, templates (cap JOINT_TPL) and placement the loose cut pass used.
REPICK = os.environ.get("QSVG_JOINT_REPICK", "0") == "1"
REPICK_W = float(os.environ.get("QSVG_JOINT_REPICK_W", "10") or 10)
REPICK_STRICT = 0.25
REPICK_LOOSE = 0.5          # the loose cut pass's gate (build_letters_pipeline.sh cut_pass p 0.5)
REPICK_SOLO = float(os.environ.get("QSVG_JOINT_REPICK_SOLO", "0") or 0)
_DP_LOOSE_W = 0.0
_SOLO_MAX = 0.0
_REPICK = {}


def repick(prov, page, wid, text, rp, n, notes=None):
    """QSVG_JOINT_REPICK: the joint copy this run gets when a loose place pays for its fit (see above), or `prov`."""
    global _DP_LOOSE_W
    if not (REPICK and prov and prov.get("level") == "joint"):
        return prov
    if not any(j.get("sym", 0) > REPICK_STRICT for j in prov.get("joints", [])):
        return prov
    key = (page, wid, text)
    if key not in _REPICK:
        global _SOLO_MAX
        _DP_LOOSE_W, _SOLO_MAX = REPICK_W, REPICK_SOLO
        err = False
        try:
            new = _find_joint_capped(page, wid, text, rp, n, REPICK_LOOSE, None, int(prov.get("tpl") or JOINT_TPL))
        except Exception:                                    # noqa: BLE001 -- never lose a run to the switch
            new, err = None, True
        finally:
            _DP_LOOSE_W, _SOLO_MAX = 0.0, 0.0
        if new is None:
            # QSVG_JOINT_REPICK_SOLO: no joint copy is left once a lone loose place must fit within SOLO -> the model
            _REPICK[key] = "drop" if (REPICK_SOLO and not err) else None
        else:
            same = [(j["k"], j["x"]) for j in new["joints"]] == [(j["k"], j["x"]) for j in prov["joints"]]
            _REPICK[key] = None if same else new
    new = _REPICK[key]
    if new == "drop":
        if notes is not None:
            notes.append("copy-repick-dropped:%s" % text)
        return None
    if new is None:
        return prov
    if notes is not None:
        notes.append("copy-repick:%s:%s" % (",".join("%d@%.2f>%.2f" % (a["k"], a["x"], b["x"]) for a, b in
                                                     zip(prov["joints"], new["joints"]) if a["x"] != b["x"]), text))
    return new


# QSVG_COPY_TEXT_SXMAX (default 0 = off), 2026-11-08, same sheet: a whole-run copy (text/skeleton) STRETCHED in x past this
# factor is replaced at the emit by the joint-level copy of the run (strict gate, then the loose one; the QSVG_JOINT_REPICK
# cost when that is on), when one exists. His verdicts on the sheet's text copies at sx > 1.1: adopt21's joint copy right
# and the text copy wrong on p178/p41 منه (sx 1.20/1.18), p161/p278 قليلا (1.11/1.19), p602 لبيت (1.12); the text copy
# right on p82 فما (1.13) and p263 لسما (1.24). A fit to 7 runs, not a measured rule: an arm, not a default.
TEXT_SXMAX = float(os.environ.get("QSVG_COPY_TEXT_SXMAX", "0") or 0)
_TEXTFB = {}


def text_fallback(prov, page, wid, text, rp, n, notes=None):
    """QSVG_COPY_TEXT_SXMAX: the joint copy that replaces a stretched whole-run copy, or `prov`."""
    global _DP_LOOSE_W
    if not (TEXT_SXMAX and prov and prov.get("level") in ("text", "skeleton") and prov.get("T")
            and prov["T"][0][0] > TEXT_SXMAX):
        return prov
    key = (page, wid, text)
    if key not in _TEXTFB:
        new = None
        for gate in (REPICK_STRICT, REPICK_LOOSE):
            _DP_LOOSE_W = REPICK_W if REPICK else 0.0
            try:
                new = _find_joint_capped(page, wid, text, rp, n, gate, None, JOINT_TPL)
            except Exception:                                # noqa: BLE001
                new = None
            finally:
                _DP_LOOSE_W = 0.0
            if new is not None:
                break
        _TEXTFB[key] = new
    new = _TEXTFB[key]
    if new is None:
        if notes is not None:
            notes.append("copy-text-sx-kept:%.3f:%s" % (prov["T"][0][0], text))
        return prov
    if notes is not None:
        notes.append("copy-text-sx>joint:%.3f:%s" % (prov["T"][0][0], text))
    return new


def compose(prov, n, meta):
    """The joint-level labelling on the target canvas from a provenance. Returns (labels, stats)
    or (None, stats). Each joint's templates speak only near their own two letters (MARGIN);
    a pixel's letter is the interval its joints allow, majority vote per joint."""
    ink, rr, cc, px, py = _canvas_points(meta)
    N = len(rr)
    lo = np.zeros(N, dtype=np.int64)
    hi = np.full(N, n - 1, dtype=np.int64)
    for jt in prov["joints"]:
        k = jt["k"]
        after = np.zeros(N, dtype=np.int32)
        before = np.zeros(N, dtype=np.int32)
        for v in jt["votes"]:
            t = template(tuple(v["src"]), v["j"])
            if t is None:
                return None, {"why": "template"}
            sx, sy, tx, ty = v["T"]
            qx, qy = (px - tx) / sx, (py - ty) / sy
            fr = t["fr"]
            c = np.floor((qx - fr[0]) * Z).astype(int)
            r = np.floor((qy - fr[1]) * Z).astype(int)
            H, W = t["own2"].shape
            inside = (c >= 0) & (r >= 0) & (c < W) & (r < H)
            ci, ri = np.clip(c, 0, W - 1), np.clip(r, 0, H - 1)
            near = inside & (t["d2"][ri, ci] <= MARGIN)
            side = t["own2"][ri, ci] == t["j"] + 1
            after += near & side
            before += near & ~side
        a, b = after > before, before > after
        lo[a] = np.maximum(lo[a], k + 1)
        hi[b] = np.minimum(hi[b], k)
    bad = lo > hi
    lo[bad], hi[bad] = 0, n - 1
    seed = lo == hi
    stats = {"conflict": round(float(bad.mean()), 4) if N else 0.0,
             "seeded": round(float(seed.mean()), 4) if N else 0.0}
    lab = np.full(ink.shape, -1, dtype=np.int64)
    dist = np.empty((n, N))
    for l in range(n):
        sm = np.zeros(ink.shape, dtype=bool)
        sel = seed & (lo == l)
        if not sel.any():
            return None, dict(stats, why="letter %d unpinned" % l)
        sm[rr[sel], cc[sel]] = True
        dist[l] = ndimage.distance_transform_edt(~sm)[rr, cc]
    ls = np.arange(n)[:, None]
    dist[(ls < lo[None, :]) | (ls > hi[None, :])] = np.inf
    lab[rr, cc] = np.argmin(dist, 0)
    return lab, stats


# ---------------------------------------------------------------------------- partial joint copy
# QSVG_TOOTHJOINT=1 (default OFF, 2026-10-07, `.cache/reports/p5_tooth_joints.md`). A run the
# model leaves with a MEDIAL TOOTH (skeleton class of ب, form M) under MIN_SHARE of its ink, and
# that no whole-run level copied, gets only that tooth's two joints from his cuts: joint k-1
# (previous letter | tooth) and joint k (tooth | next letter), each from templates of the same
# joint context, placed and gated exactly as the joint level (sym <= JOINT_SYM, jointly ordered by
# `_dp`). Both must be accepted, or nothing changes. The rest of the run stays the model's: the
# templates may only move ink among the three letters k-1, k, k+1, and only where they speak.
# The model's labelling is part of the decision, so the provenance carries it (`base`, run-length
# coded on the build's own canvas); replay redoes the composition from it and the sources, with no
# model, which is how the emitter and copy_check draw exactly what was decided.
# Default ON (=0 off): adopted 2026-10-07 on adopt3.
PARTIAL_ON = os.environ.get("QSVG_TOOTHJOINT", "1") != "0"
PARTIAL = "joint-partial"
TOOTH = SK.SKELETON_IM["ب"]
MIN_SHARE = float(os.environ.get("QSVG_LETTERS_MINSHARE", "0.02"))    # = letter_model.MIN_SHARE


def medial_teeth(text):
    """Indices of the medial teeth of a run text (each has a joint on both sides)."""
    try:
        f = SK.forms(text)
    except KeyError:
        return []
    return [k for k, ch in enumerate(text) if f[k] == "M" and SK.SKELETON_IM.get(ch) == TOOTH]


def find_partial(page, wid, text, rp, n, k, gate=None, keep=None, max_tpl=None, ctxs=None, tgt=None):
    """The two joints of letter k from his cuts: {"k", "joints", "fit"} or None. `ctxs` overrides
    the contexts the templates are drawn from (shams); the run's own cut is never a source."""
    gate = JOINT_SYM if gate is None else gate
    max_tpl = JOINT_TPL if max_tpl is None else max_tpl
    own = SK.joint_contexts(text)
    if not own or len(own) != n - 1 or not 0 < k < n - 1:
        return None
    use = ctxs or (own[k - 1], own[k])
    by_ctx = _index()[2]
    tgt = tgt or target(rp, text)
    places = []
    for jj, ctx in zip((k - 1, k), use):
        tk = [(key, j) for key, j in by_ctx.get(ctx, ())
              if (key[0], key[1]) != (page, wid) and (keep is None or keep(key))
              and (not NEXTCTX or ctxs is not None or nextctx_ok(text, jj, key[2], j))]
        tpls = [t for t in (template(key, j) for key, j in tk) if t is not None]
        tpls.sort(key=lambda t: (abs(np.log(max(t["span"], 1e-3) / max(tgt["span"][jj], 1e-3))), t["key"], t["j"]))
        cands = _joint_cands(tpls, tgt, jj, gate, max_tpl)
        if not cands:
            return None
        places.append(_cluster(cands))
    choice = _dp(places, [tgt["xe"][k - 1], tgt["xe"][k]])
    if choice is None:
        return None
    joints = []
    for i, c in enumerate(choice):
        p = places[i][c]
        joints.append({"k": k - 1 + i, "x": round(p["x"], 3), "sym": round(p["sym"], 4),
                       "votes": [{"src": list(m["src"]), "j": m["j"], "T": m["T"], "sym": round(m["sym"], 4)}
                                 for m in p["members"]]})
    return {"k": k, "joints": joints, "fit": max(j["sym"] for j in joints)}


def _rle(a):
    v = a.ravel().astype(np.int64) + 1
    cut = np.nonzero(np.diff(v))[0] + 1
    st = np.concatenate([[0], cut])
    ln = np.diff(np.concatenate([st, [len(v)]]))
    return [int(x) for pair in zip(v[st], ln) for x in pair]


def _unrle(r, shape):
    v = np.repeat(np.asarray(r[0::2], dtype=np.int64), np.asarray(r[1::2], dtype=np.int64)) - 1
    return v.reshape(shape)


def base_of(meta):
    """The model's labelling as the decision saw it, on its own canvas: -1 off ink."""
    lab = np.full(meta["ink"].shape, -1, dtype=np.int64)
    for k, m in enumerate(meta["masks"]):
        lab[m & meta["ink"]] = k
    return {"x0": float(meta["x0"]), "y0": float(meta["y0"]), "z": meta["z"], "shape": list(lab.shape),
            "rle": _rle(lab)}


def _base_on(base, meta):
    """The recorded base carried onto `meta`'s canvas: each ink pixel takes the base owner of the
    nearest base ink (identical to the base when the canvas is the build's own)."""
    b = _unrle(base["rle"], tuple(base["shape"]))
    _, (ri, ci) = ndimage.distance_transform_edt(b < 0, return_indices=True)
    owner = b[ri, ci]
    ink, rr, cc, px, py = _canvas_points(meta)
    c = np.clip(np.floor((px - base["x0"]) * base["z"]).astype(int), 0, b.shape[1] - 1)
    r = np.clip(np.floor((py - base["y0"]) * base["z"]).astype(int), 0, b.shape[0] - 1)
    lab = np.full(ink.shape, -1, dtype=np.int64)
    lab[rr, cc] = owner[r, c]
    return lab


def _jvotes(jt, px, py):
    """(after, before) vote counts per pixel for one placed joint, MARGIN-limited as `compose`."""
    after = np.zeros(len(px), dtype=np.int32)
    before = np.zeros(len(px), dtype=np.int32)
    for v in jt["votes"]:
        t = template(tuple(v["src"]), v["j"])
        if t is None:
            return None
        sx, sy, tx, ty = v["T"]
        qx, qy = (px - tx) / sx, (py - ty) / sy
        fr = t["fr"]
        c = np.floor((qx - fr[0]) * Z).astype(int)
        r = np.floor((qy - fr[1]) * Z).astype(int)
        H, W = t["own2"].shape
        inside = (c >= 0) & (r >= 0) & (c < W) & (r < H)
        ci, ri = np.clip(c, 0, W - 1), np.clip(r, 0, H - 1)
        near = inside & (t["d2"][ri, ci] <= MARGIN)
        side = t["own2"][ri, ci] == t["j"] + 1
        after += near & side
        before += near & ~side
    return after, before


def compose_partial(prov, n, meta):
    """The base labelling with each part's tooth re-owned by its two joints. A pixel of letters
    k-1, k, k+1 gets the interval its joints allow ([k, ..] after joint k-1, [.., k] before joint
    k) and keeps its base letter if that is inside, else the nearest allowed letter. Pixels of any
    other letter, pixels no template speaks for, and contradicted pixels keep the base."""
    lab = _base_on(prov["base"], meta)
    ink, rr, cc, px, py = _canvas_points(meta)
    cur = lab[rr, cc]
    for part in prov["parts"]:
        k = part["k"]
        lo = np.full(len(rr), k - 1)
        hi = np.full(len(rr), k + 1)
        for jt in part["joints"]:
            got = _jvotes(jt, px, py)
            if got is None:
                return None
            a, b = got[0] > got[1], got[1] > got[0]
            lo[a] = np.maximum(lo[a], jt["k"] + 1)
            hi[b] = np.minimum(hi[b], jt["k"])
        sel = (cur >= k - 1) & (cur <= k + 1) & (lo <= hi)
        cur = np.where(sel, np.clip(cur, lo, hi), cur)
    lab[rr, cc] = cur
    return lab


def copied_partial(page, wid, text, rp, n, meta, keep=None):
    """(labels, provenance) for a run whose medial tooth the model starved, or None."""
    ink_px = max(1, int(meta["ink"].sum()))
    starved = [k for k in medial_teeth(text) if k < n and int((meta["masks"][k] & meta["ink"]).sum()) / ink_px < MIN_SHARE]
    if not starved:
        return None
    tgt = target(rp, text)
    parts = [p for p in (find_partial(page, wid, text, rp, n, k, keep=keep, tgt=tgt) for k in starved) if p]
    if not parts:
        return None
    srcs = sorted({tuple(v["src"]) for p in parts for j in p["joints"] for v in j["votes"]})
    prov = {"level": PARTIAL, "from": [list(s) for s in srcs], "fit": round(max(p["fit"] for p in parts), 4),
            "parts": parts, "digest": {_k(s): source(s)["digest"] for s in srcs}, "base": base_of(meta)}
    lab = apply(prov, n, meta)
    return None if lab is None else (lab, prov)


# ---------------------------------------------------------------------------- apply, find, replay
# QSVG_COPY_DTW (default off, 2026-10-26): a text/skeleton copy is carried by the outline correspondence and a
# corner snap (tools/copy_dtw.py) instead of the one stretch; same source, same T, same provenance. Only the
# emitter's `replay` passes the target run (`rp`, `chars`), so the cut build and the switch-off path are
# untouched. The carry's state (chords for the exact split, or why it declined) is kept per run for
# `emit_letters._realise_copy`.
DTW_ON = os.environ.get("QSVG_COPY_DTW", "0") == "1"
_DTW_STATE = {}


def _joint_dtw(prov, n, meta, lab, rp, chars, key):
    """QSVG_COPY_DTW_JOINT: the joint-level carry by the outline where the emitter passes the run; today's
    compose labels otherwise, and as the fallback the emitter reverts to."""
    if lab is None or rp is None or chars is None or not DTW_ON:
        return lab
    from tools import copy_dtw as CD
    if not CD.JOINT_ON:
        return lab
    try:
        lab2, st = CD.carry_joint(prov, rp, chars, meta, lab)
    except Exception as e:                           # noqa: BLE001 -- a carry that crashes declines
        lab2, st = None, {"why": "error:" + type(e).__name__}
    if key is not None:
        st["carry_T"] = lab
        _DTW_STATE[key] = st
    return lab2 if lab2 is not None else lab


def apply(prov, n, meta, rp=None, chars=None, key=None):
    """The labels a provenance stands for, on the target canvas, or None."""
    if prov.get("level") == PARTIAL:
        lab = compose_partial(prov, n, meta)
        lab = _joint_dtw(prov, n, meta, lab, rp, chars, key)
    elif prov.get("level") == "joint":
        lab, _st = compose(prov, n, meta)
        lab = _joint_dtw(prov, n, meta, lab, rp, chars, key)
    elif prov.get("level") in ("text", "skeleton"):
        s = source(tuple(prov["from"][0]))
        if s is None or s["n"] != n:
            return None
        lab = None
        if DTW_ON and rp is not None and chars is not None:
            from tools import copy_dtw as CD
            try:
                lab, st = CD.carry(prov, rp, chars, meta)
            except Exception as e:                       # noqa: BLE001 -- a carry that crashes declines
                lab, st = None, {"why": "error:" + type(e).__name__}
            if key is not None:
                # today's carry travels with the state: a run the exact split cannot realise reverts to it
                st["carry_T"] = _carry(s, prov["T"][0], meta)
                _DTW_STATE[key] = st
        if lab is None:
            lab = _carry(s, prov["T"][0], meta)
    else:
        return None
    if lab is None or any(not (lab == k).any() for k in range(n)):
        return None                # a copy that leaves a letter with no ink is not a cut of this run
    if WHOLE:
        allowed = _src_pieces(prov, n)
        if any(_npieces(lab == k) > allowed[k] for k in range(n)):
            return None            # QSVG_COPY_WHOLE: a copy that breaks a letter its source draws whole
    if NOSLIVER:
        # QSVG_COPY_NOSLIVER: a copy may not add a strip its source does not have
        z = meta.get("z", Z)
        got = _max_tongue(lab, n, z)
        if got >= NOSLIVER_LEN:
            base = 0.0
            if prov.get("level") in ("text", "skeleton"):
                s = source(tuple(prov["from"][0]))
                if s is not None:
                    base = _max_tongue(s["lab"], s["n"], Z)
            if got >= max(NOSLIVER_LEN, base + 0.3):
                return None
    return lab


# QSVG_COPY_NOSLIVER (default off, 2026-10-24). Abdullah: "are all stolen meem fixed too?" -- about 2,000 runs of
# adopt13y draw a thin strip taken from a م, 1,773 of them copies, 533 from eight of his cuts (لمو p333, من p202, مر
# p466, لهم p293, ممن p227, علم p573, نتم p246, منهم p92), and all eight of his cuts are CLEAN (longest tongue 0.47-0.89u):
# the strip is made by the copy, laying his boundary onto a م of another shape. A copy whose labels carry a thin
# tongue (what an opening of radius 0.25u removes from a letter, >= NOSLIVER_LEN long, alongside another letter over
# >= 60% of its length) that its source does not carry is refused, and the next level or source is tried.
NOSLIVER = os.environ.get("QSVG_COPY_NOSLIVER", "0") == "1"
NOSLIVER_LEN = float(os.environ.get("QSVG_COPY_NOSLIVER_LEN", "1.0"))


def _max_tongue(lab, n, z):
    """The longest thin tongue (units) of any letter of a label map running alongside another letter."""
    r = max(1, int(round(0.25 * z)))
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    se = xx * xx + yy * yy <= r * r
    ink = lab >= 0
    best = 0.0
    for k in range(n):
        m = lab == k
        if m.sum() < 20:
            continue
        rem = m & ~ndimage.binary_opening(m, structure=se)
        if not rem.any():
            continue
        others = ndimage.binary_dilation(ink & ~m, iterations=1)
        cl, nc = ndimage.label(rem, structure=np.ones((3, 3), dtype=bool))
        for c in range(1, nc + 1):
            comp = cl == c
            ys, xs = np.nonzero(comp)
            ln = float(np.hypot(ys.ptp() + 1, xs.ptp() + 1)) / z
            if ln > best and (comp & others).sum() >= 0.6 * ln * z:
                best = ln
    return best


_NPC = {}                    # (source key, letter) -> pieces the record draws it in


def _npieces(mask):
    """Connected pieces (8-connected) of a letter mask holding >= WHOLE_MIN of its ink."""
    lab, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    if n <= 1:
        return int(n)
    sizes = ndimage.sum(mask, lab, range(1, n + 1))
    return int((sizes >= WHOLE_MIN * sizes.sum()).sum())


def _src_pieces(prov, n):
    """Per target letter, the most pieces any source of the provenance draws the letter it stands
    for (1 where no source speaks for the letter)."""
    allowed = [1] * n
    pairs = []
    if prov.get("level") in ("text", "skeleton"):
        key = tuple(prov["from"][0])
        pairs = [(key, k, k) for k in range(n)]
    else:
        for jt in prov.get("joints", []):
            k = jt["k"]
            for v in jt["votes"]:
                pairs += [(tuple(v["src"]), k, v["j"]), (tuple(v["src"]), k + 1, v["j"] + 1)]
    for key, k, j in pairs:
        if not 0 <= k < n:
            continue
        if (key, j) not in _NPC:
            s = source(key)
            _NPC[(key, j)] = _npieces(s["lab"] == j) if s is not None and 0 <= j < s["n"] else 1
        allowed[k] = max(allowed[k], _NPC[(key, j)])
    return allowed


def find(level, page, wid, text, rp, n, keep=None, gate=None):
    """The best copy at one level for this run, as a provenance, gated; or None.
    `keep(key)` restricts sources (leave-one-out). The run's own cut is never a source."""
    by_text, by_skel, _ = _index()
    if level == "text":
        keys, g = by_text.get(text, ()), MAX_FIT if gate is None else gate
    elif level == "skeleton":
        sk = SK.skel_key_or_none(text)
        keys = [k for k in by_skel.get(sk, ()) if k[2] != text] if sk is not None else ()
        g = SKEL_FIT if gate is None else gate
    else:
        return find_joint(page, wid, text, rp, n, gate=gate, keep=keep)
    keys = [k for k in keys if keep is None or keep(k)]
    got = best_whole(keys, rp, n, exclude=(page, wid))
    if got is None or got[1] > g:
        return None
    if NEWSRC and is_new(got[0]):
        return _newsrc_whole(level, got, keys, g, page, wid, text, rp, n, keep)
    return _whole_prov(level, *got)


# QSVG_NEWSRC_FIT (default 0 = off), 2026-11-12, his decision after the adopt21-vs-adopt22 sheet: p236 لشيطن (cut-v15)
# took the ط-ن joint from p514 ببطن on 5 runs (لشيطن/للشيطن/بسلطن) at sym 0.49 against 0.31 and lost all 5; p265 بقطع ->
# تقتلو (0.46 against 0.16), p315 لمثلى -> قبلك (0.33 against 0.24), p106 لبيت -> لبثت likewise; where the new copies FIT
# they won 11-0. A NEW record (`is_new`: not in the older snapshot, or its ownership changed since) always draws its own
# run (that is `_drawn_labels`, untouched), but speaks for ANOTHER run only where it fits at least as well as the best
# OLDER source would there; where no older source qualifies at all it may speak if it passes the normal gates.
# "Fit" is the cost each level already gates on, all p90 point-to-outline distances in units, lower is better:
#   text / skeleton  `best_whole`'s resid: p90 of the source outline's distance to the target after the ICP fit;
#   joint            `place`'s sym per joint: max(template->target p90, target->template p90 near the joint).
# Joint level (`_joint_cands`, so the cut's find_joint, find_partial, the emit's QSVG_JOINT_REPICK and the
# QSVG_COPY_TEXT_SXMAX fallback alike): per joint, the older templates are searched as without the new ones (their own
# top JOINT_TPL by span), and a new template's place is kept only at sym <= the best older place's sym at that joint.
# Whole-run levels (`_newsrc_whole`): a new source that wins a level is kept when its resid <= the best older fit at
# this level or any later enabled level (text, skeleton resid; joint: the worst joint's sym of the older-only joint
# copy), else the older source of this level is used, else nothing (the cascade goes on).
NEWSRC = os.environ.get("QSVG_NEWSRC_FIT", "0") == "1"
NEWSRC_BASE = os.environ.get("QSVG_NEWSRC_BASE") or os.path.join(L.ROOT, ".cache", "letters", "merge-adopt21",
                                                                   "handcuts.jsonl")
_NEW = None


def new_keys():
    """The records that are NEW: the freeze's `newsrc.new` list when it has one, else derived from QSVG_NEWSRC_BASE
    (a run whose applied record is absent there, or whose ownership differs from the record applied there)."""
    global _NEW
    if _NEW is None:
        fz = json.load(open(FROZEN, encoding="utf-8")) if FROZEN else {}
        if fz.get("newsrc") is not None:
            _NEW = frozenset(_unk(k) for k in fz["newsrc"]["new"])
        else:
            if not os.path.exists(NEWSRC_BASE):
                raise SystemExit("family_copy: QSVG_NEWSRC_FIT needs the older snapshot %s" % NEWSRC_BASE)
            old = {}
            for k, g in by_run(NEWSRC_BASE).items():
                r = g[winner([x for _, x in g])][1]
                if r.get("owned"):
                    old[k] = json.dumps(r["owned"], sort_keys=True)
            _NEW = frozenset(k for k, r in records().items() if old.get(k) != json.dumps(r["owned"], sort_keys=True))
    return _NEW


def is_new(key):
    return NEWSRC and tuple(key) in new_keys()


def _joint_cands(tpls, tgt, k, gate, max_tpl, dropped=None):
    """The gated places of `tpls` (sorted by span) at target joint k. Off: the first max_tpl, as always. QSVG_NEWSRC_FIT:
    the older templates' own first max_tpl, plus the new templates of the first max_tpl whose place fits at least as
    well as the best older place at this joint (any, when no older place passes the gate)."""
    def cands_of(ts):
        out = []
        for t in ts:
            for x, y, sym, fwd, T in place(t, tgt, k):
                if sym <= gate and not (SX_MIN and T[0] < SX_MIN):
                    out.append({"x": x, "sym": sym, "fwd": fwd, "src": t["key"], "j": t["j"], "T": T})
        return out
    if not NEWSRC:
        return cands_of(tpls[:max_tpl])
    top = tpls[:max_tpl]
    if not any(is_new(t["key"]) for t in top):
        return cands_of(top)
    olds = [t for t in tpls if not is_new(t["key"])][:max_tpl]
    keep = {id(t) for t in olds} | {id(t) for t in top}
    cands = cands_of([t for t in tpls if id(t) in keep])
    best_old = min((c["sym"] for c in cands if not is_new(c["src"])), default=None)
    if best_old is None:
        return cands
    out = [c for c in cands if not is_new(c["src"]) or c["sym"] <= best_old]
    if dropped is not None and len(out) < len(cands):
        dropped.append([k, len(cands) - len(out), round(best_old, 4)])
    return out


def _newsrc_whole(level, got, keys, g, page, wid, text, rp, n, keep):
    """QSVG_NEWSRC_FIT at a whole-run level whose best source `got` is new (see above)."""
    old_keep = (lambda k: not is_new(k)) if keep is None else (lambda k: keep(k) and not is_new(k))
    here = best_whole([k for k in keys if not is_new(k)], rp, n, exclude=(page, wid))
    here = here if here is not None and here[1] <= g else None
    fits = [here[1]] if here else []
    for lv in [x for x in enabled() if LEVELS.index(x) > LEVELS.index(level)]:
        p = find(lv, page, wid, text, rp, n, keep=old_keep)
        if p is not None:
            fits.append(float(p["fit"]))
    best_old = min(fits) if fits else None
    if best_old is None or got[1] <= best_old:
        prov = _whole_prov(level, *got)
        if best_old is not None:
            prov["newsrc"] = {"kept": True, "old_fit": round(best_old, 4)}
        return prov
    if here is None:
        print("newsrc: p%d %s %s %s new %s fit %.3f > older %.3f: refused" % (page, wid, text, level, _k(got[0]), got[1],
                                                                            best_old), file=sys.stderr)
        return None
    prov = _whole_prov(level, *here)
    prov["newsrc"] = {"refused": _k(got[0]), "new_fit": round(float(got[1]), 4), "old_fit": round(best_old, 4)}
    return prov


def enabled():
    return [lv for lv, on in zip(LEVELS, (ON, SKEL_ON, JOINT_ON)) if on]


def copied_labels(page, wid, text, rp, n, meta):
    """Ownership for this run copied from his cuts of other runs, or None.

    Returns (labels on the cutter's canvas, provenance). The levels are tried in order -- same
    text, same skeleton, joint by joint -- each only when its switch is on. The labels are made
    from the provenance by `apply`, the same function `replay` uses, so the emitter redoes
    exactly this copy."""
    for level in enabled():
        prov = find(level, page, wid, text, rp, n)
        if prov is None:
            continue
        lab = apply(prov, n, meta)
        if lab is not None:
            return lab, prov
    if PARTIAL_ON and meta.get("masks") is not None:
        return copied_partial(page, wid, text, rp, n, meta)
    return None


def replay(prov, page, wid, text, rp, n, meta):
    """Redo a recorded copy exactly: (labels, None), or (None, why). STALE when a source is gone
    or no longer matches its digest -- re-cut or renamed since the cut build."""
    if not prov or prov.get("level") not in LEVELS + (PARTIAL,) or not prov.get("digest"):
        return None, "copy-stale"
    for ks, dg in prov["digest"].items():
        s = source(_unk(ks))
        if s is None or s["digest"] != dg:
            return None, "copy-stale"
    lab = apply(prov, n, meta, rp=rp, chars=list(text), key=(page, wid, text)) if DTW_ON else apply(prov, n, meta)
    if lab is None:
        return None, "copy-unapplied"
    return lab, None


# ---------------------------------------------------------------------------- skips, said out loud
# A record the freeze will not copy, or copies at fewer levels, used to be visible only as a
# string in sources.json: p131 كذبت read "unloadable" for two builds when what had happened is
# that the word build split the run in two (review 2026-10-20, "latent silent skips"). This lists
# every such record with the reason in words. It reads the same verdicts the build reads -- the
# frozen file when QSVG_COPY_SOURCES is set -- and changes none of them.

def _unloadable_why(key):
    """Why `source(key)` comes back None, in words: the first step of `source` that fails."""
    from tools import build_letter_labels as B
    rec = records().get(key)
    if rec is None:
        return "not-owned", "the record states no ownership"
    w = _word(key[0], key[1])
    if w is None:
        return "no-word", "the word build has no word %s on p%d" % (key[1], key[0])
    try:
        letters, runs = B.align_runs(w)
    except ValueError as e:
        return "word-unaligned", "align_runs refuses the word: %s" % e
    if runs is None:
        return "word-unaligned", "align_runs cannot file the word's runs (run-text-mismatch)"
    texts = [lig["text"] for lig, _ in runs]
    got = next(((lig, idx) for lig, idx in runs if lig["text"] == key[2]), None)
    if got is None:
        for i in range(len(texts)):
            for j in range(i + 2, len(texts) + 1):
                if "".join(texts[i:j]) == key[2]:
                    return "no-run:word-split", ("the word build split the run since the record: %s"
                                                 % " | ".join(texts[i:j]))
        return "no-run", "no run of the word is %s (runs now: %s)" % (key[2], " | ".join(texts))
    lig, idx = got
    n = len(idx)
    polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
    if not polys:
        return "no-ink", "the run has no body ink"
    missing = [k for k in range(n) if not rec["owned"].get(str(k))]
    if missing:
        return "owned-mismatch", ("the record names %d letters, the run has %d (missing %s)"
                                  % (len(rec["owned"]), n, missing))
    return "empty-letter", "a letter of the record holds none of the run's ink"


def snapshot(src, dst, superseded=None, prior=None):
    """Copy the hand-cut file into a build's arm folder with ONE record per run (2026-10-20).

    The key is (page, wid, text), the key every consumer matches a record on: `drawing_for` (by
    text inside the word), `records()` here, the scoreboard's truth, score_against_hand, and
    ingest_run_svgs, which replaces a re-cut in place on exactly this key. NOT the `run` index:
    nothing in the build reads it, older ingests wrote a constant 0, and a run the word build has
    since re-grouped keeps its old index under a new text (p30 لحرا / لحر, p110 لأ / لا, p131
    كذبت / كذ share an index and are different runs; both records of each stay).

    Which record wins: the LAST one, because every writer appends (ingest_partition_verdicts) or
    replaces in place (ingest_run_svgs), so file order is time order and the last is his newest
    cut. One exception, the rule ingest_run_svgs already applies when it folds a cut: exact
    ownership (`owned`, an Inkscape or cut-sheet cut) outranks a drawn-line record, whatever their
    order (`winner`). Since 2026-10-21 every reader applies the same rule, so a build that reads
    the live file applies the record the snapshot keeps; the snapshot still names each dropped one.

    With no duplicate the copy is byte for byte, so a freeze made from the source still matches
    (`hand_cuts_md5`). The dropped records are written to `superseded` as skip rows (stage
    `snapshot`, reason `superseded`), after the rows of `prior` (an earlier snapshot's list, when
    `src` is itself a snapshot). Returns (rows, summary)."""
    import collections
    import shutil
    lines = open(src, encoding="utf-8", newline="").readlines()
    recs, groups, by_run = {}, collections.defaultdict(list), collections.defaultdict(set)
    for i, line in enumerate(lines):
        if line.strip():
            r = json.loads(line)
            recs[i] = r
            groups[(r["page"], r["wid"], r["text"])].append(i)
            by_run[(r["page"], r["wid"], r.get("run"))].add(r["text"])
    drop, changed = {}, 0
    for key, ix in groups.items():
        if len(ix) > 1:
            win = ix[winner([recs[i] for i in ix])]
            changed += win != ix[0]
            for i in ix:
                if i != win:
                    drop[i] = (win, ix[0])
    if drop:
        with open(dst, "w", encoding="utf-8", newline="") as fh:
            fh.write("".join(l for i, l in enumerate(lines) if i not in drop))
    else:
        shutil.copyfile(src, dst)
    rows = json.load(open(prior, encoding="utf-8")) if prior else []

    for i in sorted(drop):
        w, first = drop[i]
        r, k = recs[i], recs[w]
        rows.append({"stage": "snapshot", "page": r["page"], "wid": r["wid"], "text": r["text"],
                     "reason": "superseded", "severity": "skip",
                     "detail": "line %d (%s) superseded by line %d (%s)%s" % (
                         i + 1, describe(r), w + 1, describe(k),
                         "; the readers before 2026-10-21 applied this one" if i == first else ""),
                     "line": i + 1, "src": r.get("src"), "kept_line": w + 1, "kept_src": k.get("src")})
    if superseded:
        json.dump(rows, open(superseded, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    collide = sum(1 for t in by_run.values() if len(t) > 1)
    summary = ("snapshot: %d records, %d runs (page, wid, text); %d superseded on %d runs (%d change the "
               "record the readers before 2026-10-21 applied)%s; run-index collisions under another text, both "
               "kept: %d -> %s" % (len(recs), len(groups), len(drop),
                                   sum(1 for ix in groups.values() if len(ix) > 1), changed,
                                   "" if drop else ", copied byte for byte", collide, dst))
    return rows, summary


def skip_report(pages=None):
    """Every owned record the freeze withholds from copying, wholly or at some levels.

    [{stage, page, wid, text, reason, detail}]: `reason` is the verdict (`unloadable` refined to
    what failed, e.g. `no-run:word-split`), `shadowed` for a record of a run that another record
    of the same run outranks (`winner`: the latest, exact ownership first; the row names the one
    applied), `quarantined` for a source withheld at some levels."""
    from tools import build_letter_labels as B
    out = []

    def row(key, reason, detail, severity="skip"):
        out.append({"stage": "freeze", "page": key[0], "wid": key[1], "text": key[2],
                    "reason": reason, "detail": detail, "severity": severity})
    for key, g in by_run(B.HAND_CUTS_PATH).items():
        if len(g) < 2 or (pages and key[0] not in pages):
            continue
        w = winner([r for _, r in g])
        for i, (ln, r) in enumerate(g):
            if i != w:
                row(key, "shadowed", "line %d (%s) is shadowed by line %d (%s), the latest record, "
                    "which is the one applied" % (ln, describe(r), g[w][0], describe(g[w][1])))
    for key in sorted(records()):
        if pages and key[0] not in pages:
            continue
        ok, why = eligibility(key)
        if not ok:
            detail = {"not-frozen": "the frozen sources file has no verdict for this record",
                      "starved": "a letter holds under %.0f%% of the run" % (100 * STARVED),
                      "stacked-unconfirmed": "stacked naming he has not confirmed"}.get(why, why)
            if why == "unloadable":
                why, detail = _unloadable_why(key)
            elif why and why.startswith("chain-"):
                detail = "letter_chain finds the naming %s" % why[6:]
            row(key, why, detail)
        q = quarantined(key)
        if q:
            row(key, "quarantined", "withheld as a %s source (still copied at %s)"
                % ("/".join(sorted(q)), "/".join(x for x in LEVELS if x not in q) or "no level"), "partial")
    return out


def main():
    import argparse
    import collections
    ap = argparse.ArgumentParser(description="Freeze which hand cuts may be copied, for one arm build.")
    ap.add_argument("--freeze", help="write {verdicts: {page|wid|text: null or why}} here")
    ap.add_argument("--skips", help="write every record the freeze withholds, with the reason, here "
                    "(reads QSVG_COPY_SOURCES when set; changes nothing)")
    ap.add_argument("--pages", help="with --skips: only these pages, comma-separated")
    ap.add_argument("--snapshot", nargs=2, metavar=("SRC", "DST"),
                    help="copy the hand-cut file SRC to DST with one record per (page, wid, text), the "
                    "last winning and exact ownership over drawn lines (`snapshot`); changes nothing else")
    ap.add_argument("--superseded", help="with --snapshot: write the dropped records here; with --skips: "
                    "put these rows (a snapshot's list) first in the skip report")
    ap.add_argument("--superseded-from", help="with --snapshot: an earlier snapshot's dropped records, "
                    "carried into --superseded (SRC is itself a snapshot)")
    a = ap.parse_args()
    if a.snapshot:
        rows, summary = snapshot(a.snapshot[0], a.snapshot[1], a.superseded, a.superseded_from)
        print(summary)
        for r in rows:
            print("  superseded p%03d %-10s %-14s %s" % (r["page"], r["wid"], r["text"], r["detail"]))
        return
    if a.skips:
        pages = {int(x) for x in a.pages.split(",")} if a.pages else None
        rows = skip_report(pages)
        if a.superseded and os.path.exists(a.superseded):
            rows = [r for r in json.load(open(a.superseded, encoding="utf-8"))
                    if not pages or r["page"] in pages] + rows
        json.dump(rows, open(a.skips, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("freeze skips: %d %s -> %s" % (len(rows), dict(collections.Counter(r["reason"] for r in rows)),
                                             a.skips))
        for r in rows:       # a record another record of its run outranks: said out loud, one line each
            if r["reason"] in ("shadowed", "superseded"):
                print("  %s p%03d %-10s %-14s %s" % (r["reason"], r["page"], r["wid"], r["text"], r["detail"]))
        return
    if not a.freeze:
        raise SystemExit("--freeze or --skips is required")
    if FROZEN:
        raise SystemExit("--freeze derives verdicts by rule: unset QSVG_COPY_SOURCES")
    from tools import build_letter_labels as B
    v = {_k(k): eligibility(k)[1] for k in sorted(records())}
    rel = lambda p: os.path.relpath(os.path.abspath(p), L.ROOT)   # noqa: E731  (no home paths)
    json.dump({"hand_cuts": rel(B.HAND_CUTS_PATH), "hand_cuts_md5": _md5(B.HAND_CUTS_PATH),
               "names": rel(NAMES), "picks": rel(PICKS), "verdicts": v},
              open(a.freeze, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("%d records: %s -> %s" % (len(v), dict(collections.Counter(x or "source" for x in v.values())), a.freeze))


if __name__ == "__main__":
    main()


# QSVG_HISCHORD (default off, 2026-10-24). Abdullah's ask: copies of his cuts are drawn with a pixel staircase where his
# boundary runs along the stroke (ه|ي, لمبين, لا): a copy carries his ownership as PIXELS and the emitter re-fits straight
# chords to them, which fails exactly there. His own record is exact geometry: 598 of 616 of his joints (first 300
# records) are one straight edge the two letters' outlines share. `his_chords` gives that edge, mapped onto the target
# by the copy's own transform, per joint of the run; the emitter splits the target outline on it.
HISCHORD = os.environ.get("QSVG_HISCHORD", "0") == "1"
HISCHORD_DRAWN = float(os.environ.get("QSVG_HISCHORD_DRAWN", "0.7"))   # every letter at IoU >= this with the copy
HISCHORD_SQUARE = os.environ.get("QSVG_HISCHORD_SQUARE", "1") == "1"   # turn a shallow cut square to the stroke
HISCHORD_LOCAL = os.environ.get("QSVG_HISCHORD_LOCAL", "1") == "1"
HISCHORD_TEETH = os.environ.get("QSVG_HISCHORD_TEETH", "1") == "1"
HISCHORD_R = 1.5                # units of outline around a joint that register it
HISCHORD_SHIFT = 1.0            # the most a joint is moved by its local registration
HISCHORD_RESID = 0.02         # a joint's shared edge is used only when straight to within this (units, rms)


def _shared_edge(A, B, eps=0.02):
    """Vertices of A's rings lying on B's outline (within eps units)."""
    segs = [(p, q) for ring in B for p, q in zip(ring, list(ring[1:]) + [ring[0]])]
    if not segs:
        return []
    S = np.array([[p[0], p[1], q[0], q[1]] for p, q in segs], dtype=float)
    ax, ay, bx, by = S.T
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy + 1e-12
    out = []
    for ring in A:
        for x, y in ring:
            t = np.clip(((x - ax) * dx + (y - ay) * dy) / l2, 0, 1)
            if np.hypot(ax + t * dx - x, ay + t * dy - y).min() < eps:
                out.append((float(x), float(y)))
    return out


_HC = {}


def _lines(P, resid=HISCHORD_RESID):
    """Up to two straight segments covering the points P (his cut may be a chord SET: لا's two edges): [(A, B)…]."""
    def fit(Q):
        m = Q.mean(0)
        _u, s, vt = np.linalg.svd(Q - m, full_matrices=False)
        r = s[1] / max(1, len(Q)) ** .5 if len(s) > 1 else 0.0
        t = (Q - m) @ vt[0]
        return r, (tuple(m + t.min() * vt[0]), tuple(m + t.max() * vt[0])), m, vt[0]
    r, seg, m, u = fit(P)
    if r <= resid:
        return [seg]
    if len(P) < 6:
        return []
    # two lines: split at the vertex farthest from the single fit, then each side refit
    best = None
    t = (P - m) @ u
    order = np.argsort(t)
    for cut in range(3, len(P) - 2):
        a, b = P[order[:cut]], P[order[cut:]]
        ra, sa, _, _ = fit(a)
        rb, sb, _, _ = fit(b)
        if ra <= resid and rb <= resid and (best is None or ra + rb < best[0]):
            best = (ra + rb, [sa, sb])
    return best[1] if best else []


def _src_edges(key):
    """{joint a: [(P, Q)…]} his straight shared edge(s) between letters a and a+1, in source page units."""
    if key in _HC:
        return _HC[key]
    rec = records().get(key)
    out = {}
    if rec is not None and rec.get("owned"):
        n = len(rec["owned"])
        for a in range(n - 1):
            A, B = rec["owned"].get(str(a)), rec["owned"].get(str(a + 1))
            if not A or not B:
                continue
            pts = _shared_edge(A, B)
            if len(pts) < 2:
                continue
            segs = _lines(np.array(pts))
            if segs:
                out[a] = segs
    _HC[key] = out
    return out


def _map(segs, T):
    sx, sy, tx, ty = T
    return [((P[0] * sx + tx, P[1] * sy + ty), (Q[0] * sx + tx, Q[1] * sy + ty)) for P, Q in segs]


def his_chords(prov, local=None, maps=None):
    """{target joint a: [(A, B)…]} his cut edges on the target page, for a text/skeleton or joint copy; {} otherwise.
    `local` (QSVG_HISCHORD_LOCAL): the target run's outline points; each joint's edge is then moved by the shift that
    lays his source outline within HISCHORD_R of the joint onto the target's (median nearest-point ICP, at most
    HISCHORD_SHIFT units), so the line lands at the same place relative to ITS tooth or corner, not by the word's one
    stretch (his p425 عند, p321 سبقت, p367 فينا, p579 فيها: the line landed past a tooth).
    `maps` (QSVG_COPY_LANDCHORD only): a dict that receives {a: (source key, source joint, T, local shift)}."""
    if not prov:
        return {}
    lv = prov.get("level")
    jobs = []
    if lv in ("text", "skeleton"):
        key = tuple(prov["from"][0])
        jobs = [(a, segs, key, prov["T"][0], a) for a, segs in _src_edges(key).items()]
    elif lv == "joint":
        for jt in prov.get("joints", []):
            for v in jt.get("votes", []):
                e = _src_edges(tuple(v["src"])).get(v["j"])
                if e:
                    jobs.append((jt["k"], e, tuple(v["src"]), v["T"], v["j"]))
                    break
    out = {}
    tree = None
    if local is not None and len(local) > 8:
        from scipy.spatial import cKDTree
        tree = cKDTree(local)
    for a, segs, key, T, sj in jobs:
        m = _map(segs, T)
        tot = np.zeros(2)
        if tree is not None:
            src = source(key, gate=False)
            if src is not None:
                sx, sy, tx, ty = T
                pts = src["contour"] * np.array([sx, sy]) + np.array([tx, ty])
                mid = np.mean([[(A[0] + B[0]) / 2, (A[1] + B[1]) / 2] for A, B in m], axis=0)
                S = pts[np.hypot(*(pts - mid).T) <= HISCHORD_R]
                tot = np.zeros(2)
                if len(S) >= 6:
                    for _ in range(10):
                        _d, j = tree.query(S + tot)
                        step = np.median(local[j] - (S + tot), axis=0)
                        tot = tot + step
                        if np.hypot(*step) < 1e-3:
                            break
                    if np.hypot(*tot) > HISCHORD_SHIFT:
                        tot = tot * HISCHORD_SHIFT / np.hypot(*tot)
                    m = [((A[0] + tot[0], A[1] + tot[1]), (B[0] + tot[0], B[1] + tot[1])) for A, B in m]
        out[a] = m
        if maps is not None:
            maps[a] = (key, sj, T, (float(tot[0]), float(tot[1])))
    return out


# QSVG_COPY_LANDCHORD (default off, 2026-11-15; .cache/reports/joint_carry_fix.md). His badsrc sheet: his p236 لشيطن, p315
# لمثلى and p265 بقطع are RIGHT and their joint copies are WRONG (p88/p400/p444/p480 لشيطن, p308 للشيطن, p532 بسلطن: the ط
# takes the ن's rising stroke; p322 قبلك: the ب takes the foot of the ل; p285/p513 تقتلو: the ت takes the base under the
# ق). A loose joint copy places his ONE template at sym 0.33-0.49 and its region boundary lands 0.9-1.7u inside the next
# letter. His own straight edge, re-registered locally (QSVG_HISCHORD_LOCAL), lands within 0.3u of the landmark on the
# ن/ل runs, but the emitter then (1) turns it to the stroke's shortest crossing (_square_across), which at a horn or stem
# foot runs diagonally through it (ن IoU 0.09), and (2) judges it by the copy's own masks and tips -- the very labels that
# are wrong at that joint -- so it is refused in silence and the curved copy boundary ships (then skin-fix/loop-fix).
# With the switch on, for a JOINT copy only, and only where today's hischord was refused (a run copy-hischord realises is
# untouched; the emitter calls this after it): his chord keeps his angle (straight-extended, never squared); a chord that
# no longer crosses the run's outline exactly twice (his p265 chord carried onto تقتلو runs into the ق's hole: his cut is
# outer-to-outer) is slid along the stroke, at his angle, to the nearest place where it does (at most LAND_SLIDE); and
# the pieces are assigned and their tips judged against a reference that, within LAND_R of each chord, is HIS SOURCE's
# ownership read back through the vote's transform and local shift (elsewhere the copy's masks, as before). A run it
# refuses says so (`copy-landchord-refused:<why>`) and takes today's path.
LANDCHORD = os.environ.get("QSVG_COPY_LANDCHORD", "0") == "1"
LAND_R = float(os.environ.get("QSVG_COPY_LANDCHORD_R", "1.5"))         # units around a chord read from his source
LAND_SLIDE = float(os.environ.get("QSVG_COPY_LANDCHORD_SLIDE", "1.5"))  # the most a chord is slid along the stroke
LAND_STEP = 0.05
LAND_LONG = 1.5
# only joint copies whose worst joint fit (prov["fit"]) is above this; 0 = every joint copy. Every case on his sheet is a
# LOOSE place (sym 0.33-0.49 > the strict gate 0.25); a strict copy's realisation is left as it is at 0.25.
LAND_SYM = float(os.environ.get("QSVG_COPY_LANDCHORD_SYM", "0") or 0)
# ...and only a joint copy with a joint placed by ONE template at sym above this (every case on his badsrc sheet: the
# bad joint is one vote at 0.33-0.49). His A/B sheets: with no such condition the switch also re-cuts refused-hischord
# copies whose places are well supported, sheet b 42 of 80 (adopt22 44); with it 46, sheet a 33 = adopt22. 0 = no condition.
LAND_SOLO = float(os.environ.get("QSVG_COPY_LANDCHORD_SOLO", "0.3") or 0)


def land_eligible(prov):
    """QSVG_COPY_LANDCHORD's scope: a joint copy, worst fit above LAND_SYM, with a solo place above LAND_SOLO."""
    if not prov or prov.get("level") != "joint" or float(prov.get("fit") or 0) <= LAND_SYM:
        return False
    return not LAND_SOLO or any(len(j.get("votes", ())) == 1 and float(j.get("sym", 0)) > LAND_SOLO
                                for j in prov.get("joints", ()))


def _crossings(seg, rings, pad=0.02):
    """[edges crossed per ring] by the segment extended by `pad` at both ends."""
    (ax, ay), (bx, by) = seg
    L_ = max(1e-9, np.hypot(bx - ax, by - ay))
    ux, uy = (bx - ax) / L_, (by - ay) / L_
    ax, ay, bx, by = ax - pad * ux, ay - pad * uy, bx + pad * ux, by + pad * uy
    n = []
    for ring in rings:
        P = np.asarray(ring, dtype=float)
        if len(P) < 3:
            n.append(0)
            continue
        Q = np.roll(P, -1, 0)
        d1 = (bx - ax) * (P[:, 1] - ay) - (by - ay) * (P[:, 0] - ax)
        d2 = (bx - ax) * (Q[:, 1] - ay) - (by - ay) * (Q[:, 0] - ax)
        d3 = (Q[:, 0] - P[:, 0]) * (ay - P[:, 1]) - (Q[:, 1] - P[:, 1]) * (ax - P[:, 0])
        d4 = (Q[:, 0] - P[:, 0]) * (by - P[:, 1]) - (Q[:, 1] - P[:, 1]) * (bx - P[:, 0])
        n.append(int(((d1 * d2 < 0) & (d3 * d4 < 0)).sum()))
    return n


def land_segment(ink, frame, rings, A, B):
    """His chord A-B extended at his angle across the ink; slid along the stroke (normal to the chord) to the nearest
    place within LAND_SLIDE where it crosses ONE ring of the run's outline twice and no other ring, and crosses the ink
    -- once slid -- in about the length his own chord has (at most LAND_LONG times it, or +0.5u): a crossing much longer than his runs
    along a stroke (p285 تقتلو slid off the ق's hole: up the loop's outer wall), not across it. (segment, slide) or (None, None)."""
    from tools import letters_lib as _L
    L_ = np.hypot(B[0] - A[0], B[1] - A[1])
    if L_ < 1e-9:
        return None, None
    nx, ny = -(B[1] - A[1]) / L_, (B[0] - A[0]) / L_
    steps = [0.0] + [s * k * LAND_STEP for k in range(1, int(round(LAND_SLIDE / LAND_STEP)) + 1) for s in (1, -1)]
    for d in steps:
        a = (A[0] + d * nx, A[1] + d * ny)
        b = (B[0] + d * nx, B[1] + d * ny)
        seg = _L._straight_extend(ink, frame, a, b)
        if seg is None or (d and np.hypot(seg[1][0] - seg[0][0], seg[1][1] - seg[0][1]) > max(LAND_LONG * L_, L_ + 0.5)):
            continue
        if sorted(c for c in _crossings(seg, rings) if c)[-1:] == [2] and sum(_crossings(seg, rings)) == 2:
            return seg, d
    return None, None


def land_reference(masks, idx_of, maps, chords, frame, radius=None):
    """The copy's masks with every ink pixel within LAND_R (or `radius[a]`) of a carried chord relabelled by HIS
    SOURCE's owner at the corresponding source point (the vote's T and shift undone; a slid chord's map carries its
    slide in the shift). `idx_of[a]` = mask index of target letter a."""
    x0, y0, z = frame
    H, W = masks[0].shape
    lab = np.full((H, W), -1, dtype=np.int64)
    for i, m in enumerate(masks):
        lab[m] = i
    rr, cc = np.nonzero(lab >= 0)
    px, py = x0 + (cc + .5) / z, y0 + (rr + .5) / z
    for a, segs in chords.items():
        if a not in maps or a not in idx_of or a + 1 not in idx_of:
            continue
        key, sj, T, tot = maps[a]
        src = source(key, gate=False)
        if src is None:
            continue
        near = np.zeros(len(rr), dtype=bool)
        for (P, Q) in segs:
            dx, dy = Q[0] - P[0], Q[1] - P[1]
            l2 = dx * dx + dy * dy + 1e-12
            t = np.clip(((px - P[0]) * dx + (py - P[1]) * dy) / l2, 0, 1)
            near |= np.hypot(P[0] + t * dx - px, P[1] + t * dy - py) <= (radius or {}).get(a, LAND_R)
        sx, sy, tx, ty = T
        qx, qy = (px[near] - tot[0] - tx) / sx, (py[near] - tot[1] - ty) / sy
        fr, own = src["fr"], src["owner"]
        c = np.floor((qx - fr[0]) * Z).astype(int)
        r = np.floor((qy - fr[1]) * Z).astype(int)
        ok = (c >= 0) & (r >= 0) & (c < own.shape[1]) & (r < own.shape[0])
        o = np.full(len(qx), -1)
        o[ok] = own[r[ok], c[ok]]
        new = np.where(o == sj, idx_of[a], np.where(o == sj + 1, idx_of[a + 1], -1))
        sel = np.nonzero(near)[0]
        keep = new >= 0
        lab[rr[sel[keep]], cc[sel[keep]]] = new[keep]
    return [lab == i for i in range(len(masks))]


# QSVG_HISCHORD_SNAP (default off, 2026-10-26). His لو/لهم/نهم/منهم/لقو/عند/فينا reports all share one cause: a copy
# carries his ownership by ONE stretch of the whole word (sx, sy, tx, ty), so where the target is proportioned
# differently his cut lands near, not ON, the outline feature it belongs to (a tooth's base, the corner where a loop wall
# meets the baseline). Every cut of his starts and ends on the run's outline; SNAP carries those two points by the
# outline's own shape: each end's signature (signed turning over 0.15/0.3/0.6u and its tangent) is looked for on the
# target outline within SNAP_R of where the stretch puts it, and the cut is drawn between the two matched points.
SNAP = os.environ.get("QSVG_HISCHORD_SNAP", "0") == "1"
SNAP_R = float(os.environ.get("QSVG_SNAP_R", "1.0"))
SNAP_STEP = 0.05
SNAP_SCALES = (0.15, 0.3, 0.6)
_SR = {}


def rings(polys, step=SNAP_STEP):
    return [np.asarray(L.resample([p], step), dtype=float) for p in polys if len(p) >= 3]


def _src_rings(key):
    if key in _SR:
        return _SR[key]
    from tools import build_letter_labels as B
    out = None
    w = _word(key[0], key[1])
    if w is not None:
        _letters, runs = B.align_runs(w)
        got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == key[2]), None)
        if got is not None:
            polys = [q for p in got[0]["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
            out = rings(polys)
    _SR[key] = out
    return out


def feature(R, i, inside):
    """(signed turning at SNAP_SCALES, unit tangent) of ring R at point i; turning > 0 where the ink is convex."""
    n = len(R)
    p = R[i]
    f = []
    t = None
    for s in SNAP_SCALES:
        k = max(1, int(round(s / SNAP_STEP)))
        a, b = R[(i - k) % n], R[(i + k) % n]
        u, v = a - p, b - p
        nu, nv = np.hypot(*u), np.hypot(*v)
        if nu < 1e-9 or nv < 1e-9:
            f.append(0.0)
            continue
        ang = math.acos(max(-1.0, min(1.0, float(u @ v) / (nu * nv))))
        f.append((math.pi - ang) * (1.0 if inside((a + b) / 2) else -1.0))
        if t is None:
            d = b - a
            t = d / max(1e-9, np.hypot(*d))
    return np.array(f), (t if t is not None else np.array([1.0, 0.0]))


def _nearest_on(Rs, P):
    best = None
    for ri, R in enumerate(Rs):
        d = np.hypot(*(R - P).T)
        i = int(d.argmin())
        if best is None or d[i] < best[0]:
            best = (float(d[i]), ri, i)
    return best


def snap_chords(prov, trings, tinside, local=None):
    """{target joint a: [(A, B)…]}: his cut ends matched on the target outline by shape (see SNAP). {} if none."""
    if not prov:
        return {}
    lv = prov.get("level")
    jobs = []
    if lv in ("text", "skeleton"):
        key = tuple(prov["from"][0])
        jobs = [(a, segs, key, prov["T"][0]) for a, segs in _src_edges(key).items()]
    elif lv == "joint":
        for jt in prov.get("joints", []):
            for v in jt.get("votes", []):
                e = _src_edges(tuple(v["src"])).get(v["j"])
                if e:
                    jobs.append((jt["k"], e, tuple(v["src"]), v["T"]))
                    break
    mapped = his_chords(prov, local) if local is not None else {}
    T_all = np.concatenate(trings) if trings else np.zeros((0, 2))
    if not len(T_all):
        return {}
    ridx = np.concatenate([np.full(len(R), k) for k, R in enumerate(trings)])
    iidx = np.concatenate([np.arange(len(R)) for R in trings])
    out = {}
    for a, segs, key, T in jobs:
        Rs = _src_rings(key)
        s = source(key, gate=False)
        if not Rs or s is None:
            continue
        sfr, sink = s["fr"], s["ink"]

        def sin(pt, sfr=sfr, sink=sink):
            c, r = int((pt[0] - sfr[0]) * Z), int((pt[1] - sfr[1]) * Z)
            return 0 <= r < sink.shape[0] and 0 <= c < sink.shape[1] and bool(sink[r, c])
        sx, sy, tx, ty = T
        shift = np.zeros(2)
        if a in mapped and mapped[a]:
            m0 = mapped[a][0][0]
            shift = np.array([m0[0] - (segs[0][0][0] * sx + tx), m0[1] - (segs[0][0][1] * sy + ty)])
        new = []
        for P, Q in segs:
            ends = []
            for E in (P, Q):
                nr = _nearest_on(Rs, np.array(E))
                if nr is None or nr[0] > 0.2:
                    ends = None
                    break
                fs, ts = feature(Rs[nr[1]], nr[2], sin)
                tsm = np.array([ts[0] * sx, ts[1] * sy])
                tsm /= max(1e-9, np.hypot(*tsm))
                Ep = np.array([E[0] * sx + tx, E[1] * sy + ty]) + shift
                d = np.hypot(*(T_all - Ep).T)
                cand = np.nonzero(d <= SNAP_R)[0]
                if not len(cand):
                    ends = None
                    break
                best = None
                for c in cand:
                    ft, tt = feature(trings[ridx[c]], iidx[c], tinside)
                    cost = float(np.abs(ft - fs).sum()) / math.pi + 0.5 * d[c] / SNAP_R + 0.5 * (1 - abs(float(tt @ tsm)))
                    if best is None or cost < best[0]:
                        best = (cost, T_all[c])
                ends.append(best[1])
            if ends is None:
                new = None
                break
            A, B_ = ends
            u = B_ - A
            n_ = np.hypot(*u)
            if n_ < 1e-6:
                new = None
                break
            u = u / n_
            new.append((tuple(A - 0.12 * u), tuple(B_ + 0.12 * u)))
        if new:
            out[a] = new
    return out
