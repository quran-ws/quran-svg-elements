#!/usr/bin/env python3
"""EXPERIMENT -- does one hand cut, copied onto another drawing of the same letters, match
the cut he made there himself?

    python3 tools/exp_family_copy.py --jobs 32
    python3 tools/exp_family_copy.py --report        # re-read the last run

The question behind it: one cut per family is only worth one run unless it carries. Measured
2026-09-20, 83% of instances share their family's ANSWER; this asks whether the GEOMETRY
carries too. `exp_transfer.py` (2026-09-17) carried single chords between 46 pairs from the
partition sheet; this carries whole ownership -- which ink is which letter -- between every
pair of exact-ownership hand cuts of the same letter sequence (`letters_hand_cuts.jsonl`
records with `owned`).

HOW. The source run is aligned to the target with the same anisotropic similarity + ICP as
`exp_transfer.fit` (no rotation: the baseline is shared). Every target ink pixel is mapped
back into the source frame and takes the owner of the source ink it lands on, or of the
nearest source ink when it lands in a gap. The target's own artwork supplies every pixel; the
copy supplies only which letter each one belongs to.

SCORED the way the models are (`score_models_heldout.py`): IoU per letter against his own cut
of the TARGET, at the same raster scale. The bar is the model's mask on the same run -- a copy
that does not beat ft14 there is worth nothing, however good it looks alone. The fit residual
is kept for each pair, so the report can say how much is copyable at which confidence: the
gate a production version would use.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy import ndimage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                  # noqa: E402
from tools import build_letter_labels as B          # noqa: E402
from tools.exp_transfer import fit, contour_points  # noqa: E402

Z = 12
OUT = os.path.join(L.ROOT, "docs", "defects", "exp_family_copy.json")
WRONG = 0.5


def run_geometry(page, wid, text):
    w = next((x for x in L.read_words(page)[0] if x["wid"] == wid), None)
    if w is None:
        return None
    letters, runs = B.align_runs(w)
    got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == text), None)
    if got is None:
        return None
    lig, idx = got
    polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
    return polys, [letters[i]["ch"] for i in idx]


def frame(polys):
    x0, y0, x1, y1 = L.bbox(polys)
    return (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)


def ras(polys, fr):
    return L.raster([list(p) for p in polys], *fr, Z)


def owner_map(rec, polys, n):
    """Per pixel of the run's own frame: the letter that owns it (-1 = no ink)."""
    fr = frame(polys)
    ink = ras(polys, fr)
    lab = np.full(ink.shape, -1, dtype=np.int16)
    for k in range(n):
        lab[ras(rec["owned"][str(k)], fr) & ink] = k
    # ink no owned piece covers (a seam pixel) goes to the nearest owner
    gap = ink & (lab < 0)
    if gap.any() and (lab >= 0).any():
        _, (ri, ci) = ndimage.distance_transform_edt(lab < 0, return_indices=True)
        lab[gap] = lab[ri[gap], ci[gap]]
    return lab, ink, fr


def copy_labels(src, dst):
    """The source's ownership carried onto the target's ink, and the fit residual."""
    T = fit(contour_points(src["polys"]), contour_points(dst["polys"]))
    sx, sy, tx, ty = T
    H, W = dst["ink"].shape
    yy, xx = np.nonzero(dst["ink"])
    fr = dst["fr"]
    px, py = fr[0] + (xx + .5) / Z, fr[1] + (yy + .5) / Z
    qx, qy = (px - tx) / sx, (py - ty) / sy          # target page point -> source page point
    sfr = src["fr"]
    cc = np.floor((qx - sfr[0]) * Z).astype(int)
    rr = np.floor((qy - sfr[1]) * Z).astype(int)
    slab = src["lab"]
    # nearest SOURCE ink pixel for every source-frame cell, so a point in a gap still gets an owner
    _, (ri, ci) = ndimage.distance_transform_edt(slab < 0, return_indices=True)
    cc = np.clip(cc, 0, slab.shape[1] - 1)
    rr = np.clip(rr, 0, slab.shape[0] - 1)
    inside = (qx >= sfr[0]) & (qy >= sfr[1])
    out = np.full((H, W), -1, dtype=np.int16)
    out[yy, xx] = slab[ri[rr, cc], ci[rr, cc]]
    # residual: how far the transformed source contour sits from the target contour
    sp = contour_points(src["polys"])
    cur = np.stack([sp[:, 0] * sx + tx, sp[:, 1] * sy + ty], 1)
    dp = contour_points(dst["polys"])
    d = np.hypot(cur[:, None, 0] - dp[None, :, 0], cur[:, None, 1] - dp[None, :, 1]).min(1)
    return out, {"median": float(np.median(d)), "p90": float(np.percentile(d, 90)),
                 "max": float(d.max()), "scale": [float(sx), float(sy)],
                 "outside": float(1 - inside.mean())}


def ious(lab, truth, ink, n):
    return [int(((lab == k) & (truth == k) & ink).sum()) /
            max(int((((lab == k) | (truth == k)) & ink).sum()), 1) for k in range(n)]


_RUNS = {}


def _load(key_rec):
    key, rec = key_rec
    g = run_geometry(*key)
    if g is None:
        return key, None
    polys, chars = g
    lab, ink, fr = owner_map(rec, polys, len(chars))
    return key, {"polys": polys, "chars": chars, "lab": lab, "ink": ink, "fr": fr}


def _pair(args):
    sk, tk = args
    src, dst = _RUNS[sk], _RUNS[tk]
    if len(src["chars"]) != len(dst["chars"]):
        return None
    lab, res = copy_labels(src, dst)
    return {"from": list(sk), "to": list(tk), "chars": dst["chars"],
            "iou": ious(lab, dst["lab"], dst["ink"], len(dst["chars"])), "fit": res}


def model_baseline(model_path, keys):
    """The model's own mask on each target, scored the same way."""
    import tools.build_letter_cuts as BC
    BC.MODEL = None
    BC._init_model(model_path)
    from tools import letter_model as LM
    out = {}
    for k in keys:
        r = _RUNS[k]
        labels, meta = LM.label_run_with_model(BC.MODEL, r["polys"], len(r["chars"]),
                                               letters=r["chars"])
        if labels is None:
            continue
        H, W = r["ink"].shape
        yy, xx = np.mgrid[0:H, 0:W]
        px, py = r["fr"][0] + (xx + .5) / Z, r["fr"][1] + (yy + .5) / Z
        cc = np.clip(((px - meta["x0"]) * meta["z"]).astype(int), 0, labels.shape[1] - 1)
        rr = np.clip(((py - meta["y0"]) * meta["z"]).astype(int), 0, labels.shape[0] - 1)
        out[k] = ious(labels[rr, cc].astype(np.int16), r["lab"], r["ink"], len(r["chars"]))
    return out


def report(d):
    pairs, base = d["pairs"], {tuple(json.loads(k)): v for k, v in d["baseline"].items()}
    print("%d copy pairs over %d families, %d target runs\n" % (
        len(pairs), len({p["chars"] and "".join(p["chars"]) for p in pairs}),
        len({tuple(p["to"]) for p in pairs})))
    rows = []
    for p in pairs:
        b = base.get(tuple(p["to"]))
        if b is None:
            continue
        rows.append((p["fit"]["p90"], p["iou"], b, p))
    rows.sort(key=lambda r: r[0])

    def line(name, sel):
        if not sel:
            return
        c = np.array([x for r in sel for x in r[1]])
        m = np.array([x for r in sel for x in r[2]])
        win = sum(1 for r in sel if np.mean(r[1]) > np.mean(r[2]) + 0.02)
        lose = sum(1 for r in sel if np.mean(r[1]) < np.mean(r[2]) - 0.02)
        print("%-26s %5d  copy %.3f/%.3f wrong %4d | model %.3f/%.3f wrong %4d | copy better %d, worse %d"
              % (name, len(sel), np.median(c), c.mean(), (c < WRONG).sum(),
                 np.median(m), m.mean(), (m < WRONG).sum(), win, lose))

    print("%-26s %5s  %-28s | %-28s" % ("pairs, by fit (p90 units)", "n", "copy median/mean, wrong",
                                         "model median/mean, wrong"))
    line("all", rows)
    for cut in (0.25, 0.5, 1.0, 2.0):
        line("fit p90 <= %.2fu" % cut, [r for r in rows if r[0] <= cut])
    # the deployable form: for each target, the copy from the best-fitting source only
    best = {}
    for r in rows:
        best.setdefault(tuple(r[3]["to"]), r)
    print()
    line("best source per target", list(best.values()))
    for cut in (0.25, 0.5, 1.0):
        line("  ... and fit p90 <= %.2fu" % cut, [r for r in best.values() if r[0] <= cut])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--model", default=".cache/letters/model_ft14.pt")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.report:
        report(json.load(open(OUT, encoding="utf-8")))
        return
    hand = [r for r in map(json.loads, open(B.HAND_CUTS_PATH, encoding="utf-8")) if r.get("owned")]
    fam = collections.defaultdict(list)
    for r in hand:
        fam[r["text"]].append(r)
    todo = [((r["page"], r["wid"], r["text"]), r) for v in fam.values() if len(v) > 1 for r in v]
    with ProcessPoolExecutor(a.jobs) as ex:
        for k, v in ex.map(_load, todo):
            if v is not None:
                _RUNS[k] = v
    print("loaded %d of %d runs" % (len(_RUNS), len(todo)))
    by = collections.defaultdict(list)
    for k in _RUNS:
        by[k[2]].append(k)
    jobs = [(s, t) for v in by.values() for s in v for t in v if s != t]
    with ProcessPoolExecutor(a.jobs) as ex:       # fork after _RUNS is filled: workers inherit it
        pairs = [p for p in ex.map(_pair, jobs, chunksize=4) if p]
    base = model_baseline(a.model, list(_RUNS))
    d = {"model": a.model, "pairs": pairs,
         "baseline": {json.dumps(list(k), ensure_ascii=False): v for k, v in base.items()}}
    json.dump(d, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    report(d)
    print("\nwrote", OUT)


if __name__ == "__main__":
    main()
