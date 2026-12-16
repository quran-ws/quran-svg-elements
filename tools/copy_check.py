#!/usr/bin/env python3
"""Is a copied run DRAWN as copied? And where did every run's ownership come from?

    QSVG_LETTERS_TAG=copy1 python3 tools/copy_check.py 1 604 --jobs 6

"Recorded as copied" (the cut record carries `model.copied`) and "drawn as copied" (the emitted
ink of every letter matches the copy's ownership) are two facts. On 2026-10-05 they were found to
differ: the emitter re-derived the label map from the model and applied only his hand cuts, so 97
of 131 copies that disagreed with the model shipped the model's ink while the record said copied.

For every run recorded as copied, the copy is REPLAYED from its provenance (`family_copy.replay`,
the same function the emitter uses) on a Z=12 frame of the run, and each emitted letter's body ink
is compared with it: IoU per letter. A run is drawn as copied when every letter is >= DRAWN.
Also counts, over every multi-letter run of the arm, where its ownership came from: his cut, a
copy (by level) or the model; and the emitter's copy notes (applied / stale / unapplied).

Writes .cache/copy_check/<tag>.json. CPU only; no model is loaded.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

os.environ["QSVG_DEVICE"] = "cpu"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np                                    # noqa: E402
from tools import letters_lib as L                    # noqa: E402
from tools import family_copy as FC                   # noqa: E402

Z = 12
DRAWN = 0.9
# QSVG_CHECK_INTENT=1 (default off, 2026-11-04): score a copy against what the emitter MEANT to draw. adopt21's gate
# read 7+4 -> 279 copies under IoU 0.5; on the same code all but 34 of them are not a copy drawn wrongly:
#   * 156 runs COPY_RULECHECK replaced on purpose (note `copy-rulecheck-model`): the model's cut shipped, not the
#     copy; status `copy-replaced`, counted on their own and kept out of the scored rows;
#   * 89 runs whose emitter declined the DTW split (`copy-dtw-declined:...`) and drew the plain carry: replay
#     replayed the DTW labels the emitter refused (their ink is byte-identical to adopt20's; the Nov 1 copy_dtw change
#     48a15bd8 moved the DTW labels, the check of adopt20 on Oct 31 predates it). Replayed here without the DTW;
#   * the rest carry a fix switch's note (meem-vec, teeth-fix, loop-fix, island-fix, ...): a fix moved copied ink on
#     purpose; scored, and counted apart as `under_0.5_fix` so the eye can judge them.
INTENT = os.environ.get("QSVG_CHECK_INTENT", "0") == "1"
FIX_NOTES = ("meem-vec:", "teeth-fix:", "tall-fix:", "head-fix:", "skin-fix:", "loop-fix:", "island-fix:",
             "kashida-prev-exact:", "meem-ring-recut:", "ring-recut:")


_GROUP = None


def _emitted(page):
    """{wid: {data-index: (data-run, unsplit, [body polys])}} from this arm's SVG (as
    exp_audit_vs_truth._emitted, which cannot be imported here: it re-tags the process)."""
    import re
    global _GROUP
    _GROUP = _GROUP or re.compile(r'<g class="letter"([^>]*)>(.*?)</g>', re.S)
    path_rx = re.compile(r'<path ([^>]*?)/>', re.S)
    words, _ = L.read_words(page, svg_dir=L.LETTERS_SVG)
    out = {}
    for w in words:
        d = {}
        for m in _GROUP.finditer(w["inner"]):
            at = L.parse_attrs(m.group(1))
            polys = []
            for p in path_rx.findall(m.group(2)):
                pa = L.parse_attrs(p)
                if pa.get("data-kind") == "body" and pa.get("d"):
                    polys += L.flatten(pa["d"])
            d[int(at.get("data-index", -1))] = (at.get("data-run", ""), at.get("data-unsplit") == "1", polys)
        out[w["wid"]] = d
    return out


def page_check(page):
    from tools import build_letter_labels as B
    rec = json.load(open(os.path.join(L.CUTS_DIR, "%03d.json" % page), encoding="utf-8"))
    prov = collections.Counter()
    rows = []
    em = None
    words = None
    unreal = None             # (wid, text) the emitter could not realise: shipped as the model
    wnotes = {}
    for wid, w in rec["words"].items():
        for ri, r in enumerate(w["runs"]):
            if len(r["letters"]) < 2:
                continue
            m = r.get("model") or {}
            if m.get("drawn"):
                prov["his cut"] += 1
            elif m.get("copied"):
                prov[(m["copied"].get("level") or "copy?")] += 1
            else:
                prov["model"] += 1
            if "copy-refused" in (r.get("notes") or []):
                prov["copy-refused"] += 1
            # the baseline: his OWN cuts go through the same cutter, so how often they are drawn
            # as he cut them is what a copy can be expected to reach
            his = FC.records().get((page, wid, r["text"])) if m.get("drawn") else None
            if not m.get("copied") and his is None:
                continue
            if em is None:
                em = _emitted(page)
                words = {x["wid"]: x for x in L.read_words(page)[0]}
            if m.get("copied") and unreal is None:
                npth = os.path.join(L.LETTERS_SVG, "%03d.notes.json" % page)
                nd = json.load(open(npth, encoding="utf-8")) if os.path.exists(npth) else {}
                unreal = {(w_, x.split(":", 1)[1]) for w_, v in nd.items() for x in v if x.startswith("copy-unrealised:")}
                wnotes = nd
            row = {"page": page, "wid": wid, "text": r["text"],
                   "level": m["copied"].get("level") if m.get("copied") else "his cut"}
            rows.append(row)
            if m.get("copied") and (wid, r["text"]) in unreal:
                row["status"] = "copy-unrealised"      # fell back to the model: not drawn as copied, by design
                continue
            mine = [x for x in (wnotes.get(wid) or []) if x.endswith(":" + r["text"])] if (INTENT and m.get("copied")) else []
            if any(x.startswith("copy-rulecheck-model") for x in mine):
                row["status"] = "copy-replaced"        # COPY_RULECHECK shipped the model's cut on purpose
                continue
            if mine:
                row["fix"] = sorted({x.split(":")[0] for x in mine if x.startswith(FIX_NOTES)})
            declined = any(x.startswith("copy-dtw-declined:") for x in mine)
            letters, runs = B.align_runs(words[wid])
            got = next(((k, lig, idx) for k, (lig, idx) in enumerate(runs or [])
                        if lig["text"] == r["text"] and list(idx) == list(r["letters"])), None)
            if got is None:
                row["status"] = "no-run"
                continue
            k, lig, idx = got
            rp = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
            n = len(idx)
            x0, y0, x1, y1 = L.bbox(rp)
            fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
            ink = L.raster([list(p) for p in rp], *fr, Z)
            meta = {"x0": fr[0], "y0": fr[1], "z": Z, "ink": ink}
            if his is not None:
                lab_c, why = np.full(ink.shape, -1, dtype=np.int64), None
                for kk in range(n):
                    mm = L.raster([list(q) for q in his["owned"].get(str(kk), [])], *fr, Z) \
                        if his["owned"].get(str(kk)) else np.zeros(ink.shape, dtype=bool)
                    h, w_ = min(mm.shape[0], ink.shape[0]), min(mm.shape[1], ink.shape[1])
                    m2 = np.zeros(ink.shape, dtype=bool)
                    m2[:h, :w_] = mm[:h, :w_]
                    lab_c[m2 & ink] = kk
                if (lab_c >= 0).any() and (ink & (lab_c < 0)).any():
                    from scipy import ndimage
                    _, (ir, ic) = ndimage.distance_transform_edt(lab_c < 0, return_indices=True)
                    gap = ink & (lab_c < 0)
                    lab_c[gap] = lab_c[ir[gap], ic[gap]]
            else:
                lab_c, why = FC.replay(m["copied"], page, wid, r["text"], rp, n, meta)
                if INTENT and declined and lab_c is not None:
                    # the emitter declined the DTW split and drew the plain carry: score against that
                    lab_c = FC.apply(m["copied"], n, meta)
                    why = None if lab_c is not None else "copy-unapplied"
            if lab_c is None:
                row["status"] = why
                continue
            e = em.get(wid) or {}
            if not e:                      # the emitter left the whole word as one group (word flags)
                row["status"] = "word-unsplit"
                continue
            if any(i not in e for i in idx) or any(e[i][1] for i in idx) or any(e[i][0] != str(k) for i in idx):
                row["status"] = "run-unsplit"
                continue
            lab_e = np.full(ink.shape, -1, dtype=np.int16)
            for kk, i in enumerate(idx):
                if e[i][2]:
                    mm = L.raster([list(p) for p in e[i][2]], *fr, Z)
                    h, w_ = min(mm.shape[0], ink.shape[0]), min(mm.shape[1], ink.shape[1])
                    m2 = np.zeros(ink.shape, dtype=bool)
                    m2[:h, :w_] = mm[:h, :w_]
                    lab_e[m2 & ink & (lab_e < 0)] = kk
            iou = [float(((lab_e == kk) & (lab_c == kk) & ink).sum()) /
                   max(1, int((((lab_e == kk) | (lab_c == kk)) & ink).sum())) for kk in range(n)]
            row["iou"] = [round(v, 4) for v in iou]
            row["run"], row["min"] = k, round(min(iou), 4)
            row["status"] = "scored"
    notes = collections.Counter()
    npth = os.path.join(L.LETTERS_SVG, "%03d.notes.json" % page)
    if not os.path.exists(npth):
        notes["notes-file-missing"] += 1            # an emit without notes: nothing above can be trusted
    else:
        for v in json.load(open(npth, encoding="utf-8")).values():
            for x in v:
                if x.startswith(("copy-applied", "copy-stale", "copy-unapplied")):
                    notes[":".join(x.split(":")[:2])] += 1
                elif x.startswith("rotation-"):
                    notes[x.split(":")[0] + (":owned" if x.endswith("owned") else "")] += 1
    return {"page": page, "prov": dict(prov), "rows": rows, "notes": dict(notes)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    pages = list(range(a.first, (a.last or a.first) + 1))
    prov, notes, rows = collections.Counter(), collections.Counter(), []
    # a fresh pool per chunk of QSVG_CHECK_TASKS x jobs pages (default 20): family_copy's caches grow with every page,
    # and a pool that kept its workers for all 604 pages was killed at 20G (adopt20, adopt21: rc 143). Not
    # max_tasks_per_child: on Python 3.12 the pool deadlocked replacing its workers (adopt21, 2026-11-03/04: idle 17 h
    # and again after 2 h, no worker left, the main process waiting). The result does not depend on the chunking
    # (map keeps page order; every page is checked on its own).
    step = max(1, int(os.environ.get("QSVG_CHECK_TASKS", "20") or 20) * a.jobs)
    for k in range(0, len(pages), step):
        with ProcessPoolExecutor(min(a.jobs, len(pages[k:k + step]))) as ex:
            for r in ex.map(page_check, pages[k:k + step]):
                prov.update(r["prov"])
                notes.update(r["notes"])
                rows += r["rows"]
        print("checked p%d-p%d" % (pages[k], pages[min(k + step, len(pages)) - 1]), file=sys.stderr, flush=True)
    his = [r for r in rows if r["level"] == "his cut"]
    rows = [r for r in rows if r["level"] != "his cut"]
    st = collections.Counter(r["status"] for r in rows)
    scored = [r for r in rows if r["status"] == "scored"]
    mins = [min(r["iou"]) for r in scored]
    drawn = sum(1 for v in mins if v >= DRAWN)
    by_level = {}
    for lv in FC.LEVELS + (FC.PARTIAL, "his cut"):
        sel = his if lv == "his cut" else rows
        s = [min(r["iou"]) for r in sel if r["level"] == lv and r["status"] == "scored"]
        by_level[lv] = {"recorded": sum(1 for r in sel if r["level"] == lv), "scored": len(s),
                        "drawn": sum(1 for v in s if v >= DRAWN),
                        "min_iou": round(min(s), 4) if s else None,
                        "under_0.9": sum(1 for v in s if v < DRAWN), "under_0.5": sum(1 for v in s if v < 0.5)}
        if INTENT and lv != "his cut":
            by_level[lv]["replaced"] = sum(1 for r in sel if r["level"] == lv and r["status"] == "copy-replaced")
            by_level[lv]["under_0.5_fix"] = sum(1 for r in sel if r["level"] == lv and r["status"] == "scored"
                                                and r.get("fix") and min(r["iou"]) < 0.5)
    tot = sum(v for k, v in prov.items() if k != "copy-refused")
    out = {"arm": L.BUILD_TAG or "default", "pages": [pages[0], pages[-1]], "runs": tot,
           "provenance": dict(prov), "recorded_as_copied": len(rows), "status": dict(st),
           "drawn_as_copied": drawn, "min_iou": round(min(mins), 4) if mins else None,
           "under_0.9": sum(1 for v in mins if v < DRAWN), "by_level": by_level, "notes": dict(notes),
           "worst": sorted(scored, key=lambda r: min(r["iou"]))[:25],
           "rows": rows + his}
    d = os.path.join(L.ROOT, ".cache", "copy_check")
    os.makedirs(d, exist_ok=True)
    json.dump(out, open(os.path.join(d, "%s.json" % out["arm"]), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("arm %s, pages %d-%d: %d multi-letter runs" % (out["arm"], pages[0], pages[-1], tot))
    print("runs by provenance:", ", ".join("%s %d" % (k, prov.get(k, 0)) for k in
                                           ("his cut", "text", "skeleton", "joint", FC.PARTIAL, "model", "copy-refused")))
    print("recorded as copied %d | drawn as copied (every letter IoU >= %.1f) %d | status %s"
          % (len(rows), DRAWN, drawn, dict(st)))
    print("emitted vs copy, per letter: min IoU %s, runs under %.1f: %d" % (out["min_iou"], DRAWN, out["under_0.9"]))
    for lv, v in by_level.items():
        print("  %-9s %s" % (lv, json.dumps(v)))
    print("emitter notes:", dict(notes))
    # A copy the emitter could not replay ships the MODEL's ink under a record that says copied:
    # that must be said out loud, not left as one count among many (CLAUDE.md, 2026-09-18).
    bad = {k: v for k, v in notes.items() if k.startswith(("copy-stale", "copy-unapplied"))}
    if bad or out["under_0.9"]:
        print("WARNING: copies not drawn as copied -- %s, %d runs under IoU %.1f"
              % (bad or "no stale/unapplied notes", out["under_0.9"], DRAWN), file=sys.stderr)
    for r in out["worst"][:8]:
        print("  p%d %s %s %s %s" % (r["page"], r["wid"], r["text"], r["level"], r["iou"]))


if __name__ == "__main__":
    main()
