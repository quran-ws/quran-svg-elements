#!/usr/bin/env python3
"""The loose joint gate: a second joint-copy pass, kept only where the audits stay silent.

    python3 tools/merge_loose_joints.py init   --strict T_q --loose T_p --out T [--pages 1-604]
    python3 tools/merge_loose_joints.py revert --strict T_q --out T --scoreboard docs/defects/scoreboard-T.json
    python3 tools/merge_loose_joints.py revert --strict T_q --out T --from-list .cache/letters/merge-adopt1/reverted.json

WHAT. The joint copy (`family_copy`, level "joint") accepts a joint at `sym <= 0.25u`: in the
leave-one-out over his 348 cuts that gate gave 0 wrong letters of 188 cross-family, and shams passed
10 of 2,660 placements. At 0.5u it reaches far more runs but shams pass 170 of 2,660 -- not a gate on
its own. So the build is made twice, strict (0.25) and loose (0.5); `init` takes the loose build's
JOINT copy for every run the strict build left to the model, and nothing else.

WHY THE REVERT. A loose copy is kept only if the letter audits do not object to it. After the merged
arm is emitted and scored, every loose run that tier A+B fires on (TIER_AB below) goes back to the
strict build's record and its page is re-emitted. The audits are priors, not truth, so a revert
costs at most a copy that was right; keeping a flagged loose copy could ship wrong ink.

MEASURED (adopt1, 2026-10-06, GPU --jobs 1, all 604 pages): 6,516 loose joint runs taken, 410
reverted (tier A+B fired), 6,106 kept, 276 pages re-emitted. Arm copy2 -> adopt1 numbers are in
`.cache/reports/adopt1.md` and `docs/LETTERS-STATE.md`.

Records go to `.cache/letters/merge-<out>/` (loose.json, reverted.json, pages.txt).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

TIER_AB = {"dot-side", "letters:size", "reversal", "rotation", "size", "swallowed", "mark-orphan"}


def cuts(tag):
    return os.path.join(L.ROOT, ".cache", "letters", "cuts-" + tag)


def work(tag):
    d = os.path.join(L.ROOT, ".cache", "letters", "merge-" + tag)
    os.makedirs(d, exist_ok=True)
    return d


def load(tag, p):
    return json.load(open(os.path.join(cuts(tag), "%03d.json" % p), encoding="utf-8"))


def save(tag, p, rec):
    os.makedirs(cuts(tag), exist_ok=True)
    json.dump(rec, open(os.path.join(cuts(tag), "%03d.json" % p), "w", encoding="utf-8"), ensure_ascii=False)


def pages_of(s):
    a, _, b = s.partition("-")
    return range(int(a), int(b or a) + 1)


def init(a):
    loose = []
    for p in pages_of(a.pages):
        s, q = load(a.strict, p), load(a.loose, p)
        for wid, w in s["words"].items():
            wq = q["words"].get(wid)
            for ri, r in enumerate(w["runs"]):
                m = r.get("model") or {}
                if len(r["letters"]) < 2 or m.get("drawn") or m.get("copied") or not wq or ri >= len(wq["runs"]):
                    continue
                x = wq["runs"][ri]
                mx = x.get("model") or {}
                if x["text"] == r["text"] and x["letters"] == r["letters"] and (mx.get("copied") or {}).get("level") == "joint":
                    w["runs"][ri] = x
                    loose.append([p, wid, ri, x["text"], mx["copied"]["fit"]])
        save(a.out, p, s)
    json.dump(loose, open(os.path.join(work(a.out), "loose.json"), "w"), ensure_ascii=False)
    print("loose-joint runs taken:", len(loose))


def revert(a):
    loose = json.load(open(os.path.join(work(a.out), "loose.json")))
    if a.from_list:            # a decision already made on the whole mushaf (a page-subset rerun)
        flagged = {(p, w, ri): set(rs) for p, w, ri, _t, _f, rs in json.load(open(a.from_list))}
    else:
        S = json.load(open(a.scoreboard, encoding="utf-8"))["arms"][a.out]
        flagged = {(p, w, ri): set(rs) & TIER_AB for p, w, ri, _t, rs in S["flagged_runs"] if set(rs) & TIER_AB}
    rev, pages = [], set()
    for p, w, ri, t, fit in loose:
        if (p, w, ri) in flagged:
            o, s = load(a.out, p), load(a.strict, p)
            o["words"][w]["runs"][ri] = s["words"][w]["runs"][ri]
            save(a.out, p, o)
            rev.append([p, w, ri, t, fit, sorted(flagged[(p, w, ri)])])
            pages.add(p)
    json.dump(rev, open(os.path.join(work(a.out), "reverted.json"), "w"), ensure_ascii=False)
    open(os.path.join(work(a.out), "pages.txt"), "w").write("\n".join(map(str, sorted(pages))))
    print("loose %d, reverted %d (flagged A+B), kept %d, pages to re-emit %d"
          % (len(loose), len(rev), len(loose) - len(rev), len(pages)))


# ---------------------------------------------------------------------------- carry (2026-10-22)
# `carry --prev P --out T` (pipeline: --carry-from P; default OFF, nothing calls it otherwise). Keeps the
# previous shipped build's copy on a run the new build would draw with MODEL ink.
#
# WHY (.cache/reports/dropped-copies_2026-10-21.md). adopt11 -> adopt12 changed nothing in the copy code
# and added 70 hand records, and 159 runs that adopt11 drew as copies are model ink in adopt12. Measured on
# all 159 with family_copy.find_joint re-run under each freeze: the joint level tries only the
# JOINT_TPL = 12 templates nearest in span, so a new record whose template is nearer in span pushes out
# the one template that passed the gate (p39 حيهم, p410 جيتهم: context (BM, OM), 1 of 12 passing in
# adopt11, 0 of 12 in adopt12), or changes the places so the joint order (`_dp`) has no solution (p242
# لفتينه); adding sources can REMOVE a copy. Also: the loose revert takes back a byte-identical copy
# when the arm's own family norms move (p522 خطبكم: same record, `reversal` fires in adopt12 only), and a
# changed vote set can leave a copy the emitter cannot realise (p140 لنجو).
#
# WHAT. A run is carried when (1) the two records are the same run (text, letters, eid), (2) the new build
# draws model ink there: no hand cut, and no copy or a copy the first emit did not realise (its notes,
# read by scoreboard_drawn.page_drawn), (3) the previous build DREW copy ink there (its own records and
# notes), and (4) every source of the previous provenance is still a source in THIS build's freeze at that
# level (eligible, not quarantined) with the same digest -- the same check the emitter's replay makes. The
# previous run record replaces the new one whole, marked `notes: carried:<P>`; its pages are added to
# pages.txt for the re-emit. A run meeting (1)-(3) but not (4) is listed as refused, with the source that
# failed. Carry runs AFTER revert, so a carried copy is not reverted again: it passed the previous build's
# revert under that build's norms. Records go to merge-<out>/carried.json.
def _prev_svg(tag):
    return os.path.join(L.ROOT, ".cache", "letters-svg-" + tag, "hafs-kfqc")


def _notes(tag, p):
    f = os.path.join(_prev_svg(tag), "%03d.notes.json" % p)
    return json.load(open(f, encoding="utf-8")) if os.path.exists(f) else None


def carry(a):
    from tools import family_copy as FC
    from tools import scoreboard_drawn as SD
    if not FC.FROZEN:
        raise SystemExit("carry: QSVG_COPY_SOURCES is not set; the sources must be checked against THIS build's freeze")
    rev = set()
    rp = os.path.join(work(a.out), "reverted.json")
    if os.path.exists(rp):
        rev = {(p, w, ri) for p, w, ri, *_ in json.load(open(rp))}
    pages = [int(x) for x in a.page_list.split(",")] if a.page_list else list(pages_of(a.pages))
    carried, refused, touched = [], [], set()
    for p in pages:
        P, O = load(a.prev, p), load(a.out, p)
        np_, no = _notes(a.prev, p), _notes(a.out, p)
        if np_ is None or no is None:
            refused.append([p, None, None, None, "no notes for p%d in %s" % (p, a.prev if np_ is None else a.out)])
            continue
        dp, _ = SD.page_drawn(P, np_)
        dn, _ = SD.page_drawn(O, no)
        changed = False
        for (wid, ri), cls_new in sorted(dn.items()):
            cls_prev = dp.get((wid, ri))
            if cls_prev is None or SD.ink_of(cls_prev) != "copy" or SD.ink_of(cls_new) != "model":
                continue
            rn, rpv = O["words"][wid]["runs"][ri], P["words"][wid]["runs"][ri]
            if (rn["text"], rn["letters"], rn.get("eid")) != (rpv["text"], rpv["letters"], rpv.get("eid")):
                refused.append([p, wid, ri, rn["text"], "not the same run in the two builds"])
                continue
            if (rn.get("model") or {}).get("drawn"):
                continue
            prov = (rpv.get("model") or {}).get("copied") or {}
            lev = prov.get("level")
            bad = None
            for ks, dg in (prov.get("digest") or {}).items():
                key = FC._unk(ks)
                ok, why = FC.eligibility(key)
                s = FC.source(key) if ok else None
                if not ok:
                    bad = "source %s not eligible in this freeze (%s)" % (ks, why)
                elif lev in FC.quarantined(key):
                    bad = "source %s quarantined at level %s in this freeze" % (ks, lev)
                elif s is None or s["digest"] != dg:
                    bad = "source %s digest differs (re-cut or renamed)" % ks
                if bad:
                    break
            if not prov.get("digest"):
                bad = "previous record carries no provenance digest"
            # the same x-squeeze refusal the find step applies (family_copy.SX_MIN, QSVG_COPY_SXMIN; 0 = off).
            # QSVG_COPY_WHOLE needs the canvas: the emitter's replay (family_copy.apply) applies it.
            sxs = [v["T"][0] for jt in prov.get("joints", []) for v in jt.get("votes", [])] + \
                  [T[0] for T in (prov.get("T") or [])]
            if not bad and FC.SX_MIN and any(sx < FC.SX_MIN for sx in sxs):
                bad = "a placement squeezes its source below QSVG_COPY_SXMIN=%g" % FC.SX_MIN
            if bad:
                refused.append([p, wid, ri, rn["text"], bad])
                continue
            new = json.loads(json.dumps(rpv))
            new.setdefault("notes", []).append("carried:%s" % a.prev)
            O["words"][wid]["runs"][ri] = new
            carried.append([p, wid, ri, rn["text"], cls_prev, cls_new, lev, prov.get("fit"),
                            "reverted by this build" if (p, wid, ri) in rev else ""])
            changed = True
        if changed:
            save(a.out, p, O)
            touched.add(p)
    json.dump({"prev": a.prev, "carried": carried, "refused": refused},
              open(os.path.join(work(a.out), "carried.json"), "w"), ensure_ascii=False, indent=0)
    pt = os.path.join(work(a.out), "pages.txt")
    old = {int(x) for x in open(pt).read().split()} if os.path.exists(pt) else set()
    open(pt, "w").write("\n".join(map(str, sorted(old | touched))))
    print("carry from %s: %d runs carried on %d pages, %d refused; pages to re-emit now %d"
          % (a.prev, len(carried), len(touched), len(refused), len(old | touched)))
    for r in refused:
        print("  refused p%s %s %s %s: %s" % tuple(r))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=("init", "revert", "carry"))
    ap.add_argument("--strict")
    ap.add_argument("--loose")
    ap.add_argument("--out", required=True)
    ap.add_argument("--pages", default="1-604")
    ap.add_argument("--page-list", help="carry: these pages, comma-separated (a --pages build)")
    ap.add_argument("--prev", help="carry: the previous shipped build's tag (its cuts-<tag> and letters-svg-<tag>)")
    ap.add_argument("--scoreboard")
    ap.add_argument("--from-list")
    a = ap.parse_args()
    if a.step in ("init", "revert") and not a.strict:
        ap.error("--strict is required for %s" % a.step)
    if a.step == "carry" and not a.prev:
        ap.error("--prev is required for carry")
    {"init": init, "revert": revert, "carry": carry}[a.step](a)


if __name__ == "__main__":
    main()
