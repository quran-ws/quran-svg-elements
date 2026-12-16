#!/usr/bin/env python3
"""Several letter models scored on hand cuts NONE of them was trained on, per letter.

    python3 tools/score_models_heldout.py ft14=.cache/letters/model_ft14.pt ft16=.cache/letters/model_ft16.pt
    python3 tools/score_models_heldout.py ... --after 2026-09-25T20:55 --out docs/defects/model_heldout.json

`score_against_hand.py` scores one model against every hand cut, including the ones it was
trained on at 10x weight, so it flatters whichever model saw the most of them. The held-out
set here is the cut-page runs whose FIRST save is later than the newest model compared, so
every model meets them cold. --after must be at or after the last model finished training.

Reported the way ft15 was refused (2026-09-21): a median that rises can hide a letter that
falls, so the verdict is per LETTER, and a letter taking the wrong ink outright (IoU < 0.5)
is counted on its own.
"""
import argparse
import collections
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                  # noqa: E402
from tools import build_letter_labels as B          # noqa: E402
import tools.build_letter_cuts as BC                # noqa: E402
from tools.score_against_hand import rasterise, Z   # noqa: E402

SAVES = os.path.join(L.ROOT, "docs", "defects", "volunteers", "saves.jsonl")
WRONG = 0.5


def held_out(after):
    """{(page, wid, text)} of cut-page runs first saved after `after`."""
    first = {}
    for line in open(SAVES, encoding="utf-8"):
        r = json.loads(line)
        if r.get("drew") is not None:
            first.setdefault(r["f"], r["t"])
    fresh = {f for f, t in first.items() if t > after}
    out = set()
    for r in map(json.loads, open(B.HAND_CUTS_PATH, encoding="utf-8")):
        if not r.get("owned") or r.get("src") != "cut-sheet":
            continue
        f = "p%03d_%s_%s.svg" % (r["page"], r["wid"].replace(":", "-"), r["text"])
        if f in fresh:
            out.add((r["page"], r["wid"], r["text"]))
    return out


def score(model_path, recs):
    """[(page, wid, text, chars, [iou per letter])] for one model."""
    BC.MODEL = None
    BC._init_model(model_path)
    from tools import letter_model as LM
    rows = []
    for r in recs:
        page, wid, text = r["page"], r["wid"], r["text"]
        w = next((x for x in L.read_words(page)[0] if x["wid"] == wid), None)
        if w is None:
            continue
        letters, runs = B.align_runs(w)
        got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == text), None)
        if got is None:
            continue
        lig, idx = got
        polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
        chars = [letters[i]["ch"] for i in idx]
        labels, meta = LM.label_run_with_model(BC.MODEL, polys, len(idx), letters=chars)
        if labels is None:
            continue
        x0, y0, x1, y1 = L.bbox(polys)
        fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
        run_m = rasterise(polys, fr)
        H, W = run_m.shape
        yy, xx = np.mgrid[0:H, 0:W]
        px, py = fr[0] + (xx + .5) / Z, fr[1] + (yy + .5) / Z
        cc = np.clip(((px - meta["x0"]) * meta["z"]).astype(int), 0, labels.shape[1] - 1)
        rr = np.clip(((py - meta["y0"]) * meta["z"]).astype(int), 0, labels.shape[0] - 1)
        lab = labels[rr, cc]
        ious = []
        for k in range(len(idx)):
            truth = rasterise(r["owned"][str(k)], fr) & run_m
            build = (lab == k) & run_m
            ious.append(int((truth & build).sum()) / max(int((truth | build).sum()), 1))
        rows.append((page, wid, text, chars, ious))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("models", nargs="+", help="name=path.pt")
    ap.add_argument("--after", default="2026-09-25T20:55",
                    help="first-save cutoff; must be after the newest model finished training")
    ap.add_argument("--out")
    a = ap.parse_args()
    keys = held_out(a.after)
    recs = [r for r in map(json.loads, open(B.HAND_CUTS_PATH, encoding="utf-8"))
            if (r["page"], r["wid"], r.get("text")) in keys]
    print("held-out runs (first saved after %s): %d" % (a.after, len(recs)))

    res = {}
    for spec in a.models:
        name, path = spec.split("=", 1)
        res[name] = {(p, w, t): (c, i) for p, w, t, c, i in score(path, recs)}
    common = set.intersection(*(set(v) for v in res.values()))
    names = [s.split("=", 1)[0] for s in a.models]

    print("\n%d runs, %d letters scored by every model\n" % (
        len(common), sum(len(res[names[0]][k][1]) for k in common)))
    print("%-8s %8s %8s %8s %8s" % ("model", "median", "mean", "worst", "wrong"))
    summary = {}
    for n in names:
        v = np.array([x for k in common for x in res[n][k][1]])
        summary[n] = {"median": float(np.median(v)), "mean": float(v.mean()),
                      "worst": float(v.min()), "wrong": int((v < WRONG).sum())}
        print("%-8s %8.3f %8.3f %8.3f %8d" % (n, np.median(v), v.mean(), v.min(),
                                               (v < WRONG).sum()))

    per = collections.defaultdict(lambda: collections.defaultdict(list))
    for k in common:
        for n in names:
            chars, ious = res[n][k]
            for ch, x in zip(chars, ious):
                per[ch][n].append(x)
    print("\nper letter: mean IoU (letters scored)   * = best, ! = worse than %s by > 0.02" % names[0])
    print("%-4s %5s  " % ("", "n") + "  ".join("%8s" % n for n in names))
    letters = {}
    for ch in sorted(per, key=lambda c: -len(per[c][names[0]])):
        m = {n: float(np.mean(per[ch][n])) for n in names}
        best = max(m.values())
        cells = []
        for n in names:
            tag = "*" if m[n] == best else ("!" if m[n] < m[names[0]] - 0.02 else " ")
            cells.append("%7.3f%s" % (m[n], tag))
        letters[ch] = {"n": len(per[ch][names[0]]), **m}
        print("%-4s %5d  " % (ch, len(per[ch][names[0]])) + "  ".join(cells))

    if a.out:
        json.dump({"after": a.after, "runs": len(common), "summary": summary, "letters": letters,
                   "per_run": {"%d|%s|%s" % k: {n: res[n][k][1] for n in names} for k in common}},
                  open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\nwrote", a.out)


if __name__ == "__main__":
    main()
