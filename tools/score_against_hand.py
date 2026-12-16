#!/usr/bin/env python3
"""How far the build is from the runs Abdullah cut in Inkscape.

    python3 tools/score_against_hand.py                       # the shipped build
    python3 tools/score_against_hand.py --model .cache/letters/model_ft11.pt

"my cuts here are very accurate, treat them as the truth we need to match" (2026-09-14).

So these are not another prior to weigh against the others — they are the target. Every other
measure this project has compares the build to something derived from the build's own
assumptions: the text says how many letters, the tajweed layer says roughly where, the split
audit says whether a family agrees with itself. A run divided by hand in a node editor says
which ink is which letter, full stop, and a disagreement means the BUILD is wrong.

Reported per letter, as intersection over union against the hand cut, plus the vertical reach
of each letter side by side — the measure that exposed the كا transposition, where the model
gave the kaf 0.41 of the run's height and the hand gives it 1.00.
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402
from tools import build_letter_labels as B  # noqa: E402
import tools.build_letter_cuts as BC        # noqa: E402

Z = 12


def rasterise(polys, fr):
    return L.raster([list(p) for p in polys], *fr, Z)


def reach(mask):
    rows = np.nonzero(mask.any(1))[0]
    return (rows.max() - rows.min() + 1) if len(rows) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=".cache/letters/model_ft11.pt")
    ap.add_argument("--src", default=None,
                    help="only runs with this provenance ('inkscape' or 'cut-sheet'). "
                         "Omitted, every exact-ownership run is scored and the summary is "
                         "also broken down by source.")
    ap.add_argument("--quiet", action="store_true", help="summary only, no per-run lines")
    a = ap.parse_args()
    BC._init_model(a.model)
    from tools import letter_model as LM

    hand = [json.loads(l) for l in open(B.HAND_CUTS_PATH, encoding="utf-8") if l.strip()]
    hand = [r for r in hand if r.get("owned")]
    if a.src:
        hand = [r for r in hand if r.get("src") == a.src]
    if not hand:
        print("no hand-cut runs yet — see tools/export_run_svgs.py")
        return
    rows = []
    for r in hand:
        page, wid, text = r["page"], r["wid"], r["text"]
        words, _ = L.read_words(page)
        w = next((x for x in words if x["wid"] == wid), None)
        if w is None:
            continue
        letters, runs = B.align_runs(w)
        got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == text), None)
        if got is None:
            continue
        lig, idx = got
        polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
        chars = [letters[i]["ch"] for i in idx]
        n = len(idx)
        labels, meta = LM.label_run_with_model(BC.MODEL, polys, n, letters=chars)
        if labels is None:
            continue
        x0, y0, x1, y1 = L.bbox(polys)
        fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
        run_m = rasterise(polys, fr)
        H, W = run_m.shape
        mz, mx0, my0 = meta["z"], meta["x0"], meta["y0"]
        ious, reaches = [], []
        for k in range(n):
            truth = rasterise([p for p in r["owned"][str(k)]], fr) & run_m
            # the build's mask, resampled into the same frame
            yy, xx = np.mgrid[0:H, 0:W]
            px, py = fr[0] + (xx + .5) / Z, fr[1] + (yy + .5) / Z
            cc = np.clip(((px - mx0) * mz).astype(int), 0, labels.shape[1] - 1)
            rr = np.clip(((py - my0) * mz).astype(int), 0, labels.shape[0] - 1)
            build = (labels[rr, cc] == k) & run_m
            inter = int((truth & build).sum())
            union = int((truth | build).sum())
            ious.append(inter / max(union, 1))
            reaches.append((reach(truth) / max(reach(run_m), 1), reach(build) / max(reach(run_m), 1)))
        rows.append((page, wid, text, chars, ious, reaches, r.get("src")))

    print("%-6s %-12s %-7s  %s" % ("page", "wid", "run", "per letter: IoU   reach hand/build"))
    all_iou = []
    for page, wid, text, chars, ious, reaches, _src in rows:
        bits = "  ".join("%s %.2f (%.2f/%.2f)" % (chars[k], ious[k], reaches[k][0], reaches[k][1])
                         for k in range(len(ious)))
        all_iou += ious
        if not a.quiet:
            print("p%-5d %-12s %-7s  %s" % (page, wid, text, bits))
    a_ = np.array(all_iou)
    print("\n%d runs, %d letters | agreement with the hand cut: median %.3f  worst %.3f"
          % (len(rows), len(a_), np.median(a_), a_.min()))
    print("a letter at 1.00 is the build reproducing the hand cut exactly; near 0 is the "
          "wrong ink entirely.")
    # The sources are not the same evidence and must never be pooled into one number
    # without also being shown apart: 'inkscape' is geometry he drew in a node editor,
    # 'cut-sheet' is geometry re-derived from the ink around a crossing he set. Six runs
    # of one letter pair carried every model decision in this project until 2026-09-20,
    # so the six stay visible as their own row however many others arrive.
    if not a.src:
        by = {}
        for _pg, _w, _t, _c, ious, _r, src in rows:
            by.setdefault(src or "untagged", []).append(ious)
        for src, groups in sorted(by.items()):
            flat = np.array([v for g in groups for v in g])
            print("  %-12s %3d runs %4d letters  median %.3f  worst %.3f"
                  % (src, len(groups), len(flat), np.median(flat), flat.min()))


if __name__ == "__main__":
    main()
