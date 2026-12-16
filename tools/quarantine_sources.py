"""Quarantine a copy SOURCE at the copy LEVEL where the judge flags its copies far above the norm.

    env -u QSVG_ROOT python3 tools/quarantine_sources.py --arm adopt5 --out adopt6
        -> .cache/family_copy/sources-adopt6.json  (the arm's own freeze plus a `quarantine` map)

The freeze of the next build is derived from the previous build's judge. The output is the previous
arm's freeze (`.cache/letters/merge-<arm>/sources.json`) unchanged in `verdicts`, plus

    "quarantine": {"page|wid|text": {"levels": ["skeleton"], "why": {...numbers...}}}

which `family_copy._index` reads: the source is withheld from the listed levels and stays a source at
every other. It is applied by `build_letters_pipeline.sh --sources <file>` -- no new switch.

WHY A LEVEL AND NOT THE SOURCE (measured on adopt5, 2026-10-13). The copies of one source fail at
one level and not at the others. The six sources with the most v3-flagged copies, per level
[copies, v3-flagged]:

    p304 18:106:7  skeleton 69/31   text 13/2   joint 89/0
    p153 7:26:1    skeleton 10/3    text 19/8   joint 220/0
    p357 24:55:27  skeleton 16/6    text 1/1    joint 148/0
    p179 8:19:15   skeleton 10/3    text 3/1    joint 473/0
    p300 18:58:6   skeleton 5/5     text 686/0  joint 7/0
    p469 40:21:5   text 5/2

p300's 686 text copies are clean while all five of its skeleton copies are flagged; no source has a
joint level above 2%. Withholding the whole source would throw away clean copies.

THE BASE RATE per level on adopt5 (v3 = dot-side, size, letters:size, chain, starved):
    text 58/49,754 = 0.12%   skeleton 59/5,154 = 1.14%   joint 11/17,361 = 0.06%   joint-partial 4/24

THE HISTOGRAM of the per-source v3 rate (sources with >= 5 copies at that level):

    rate          text   skeleton   joint
    0              376     139       444
    (0, .02)         9       0        74
    [.02,.04)        1       1         0
    [.04,.06)        2       3         0
    [.06,.08)        1       1         0
    [.08,.10)        2       0         0
    [.10,.15)        4       1         0
    [.15,.20)        1       0         0
    [.20,.25)        2       0         0      <- text: two sources at 1/5
    [.25,.30)        0       0         0      <- EMPTY in both whole-run levels
    [.30,.40)        0       3         0
    [.40,.50)        2       1         0
    [.50,1]          0       1         0

The empty band is [.20, .40) for text at >= 10 copies and [.15, .30) for skeleton at either size;
[.25, .30) is empty in both at >= 5 copies. MIN_RATE sits inside it. The joint level has no tail at
all and joint-partial has four sources at 1-2 flags each with no band (its base rate is 17%), so only
the whole-run levels -- where one source decides the whole run -- are quarantined. A joint copy is
voted by several sources; a fault there is not one source's.

CAUTION. The judge that selects the quarantine is the judge that will score the next build, so a fall
in v3 on the quarantined runs is partly the selection. Eye check 1 in `.cache/reports/adopt5.md`
found 3 of 5 p304 skeleton copies wrong and the copies of p153 (text), p357, p179 it checked correct
(the size rule misfires on a short ن/ت before ى). The quarantined runs must be judged by the 10-rule
judge and by eye as well, not by v3 alone.
"""
import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

V3_RULES = ("dot-side", "size", "letters:size", "chain", "starved")       # = scoreboard.JUDGE_V3_RULES
J10_RULES = ("dot-side", "mark-orphan", "swallowed", "reversal", "size", "nodes", "letters:size",
             "pieces", "chain", "starved")                                  # = scoreboard.JUDGE_RULES
LEVELS = ("text", "skeleton")      # the whole-run levels; see the histogram above
MIN_COPIES = 5                     # copies of the source at that level
MIN_RATE = 0.25                    # v3-flagged share of them; inside the empty band [.25, .30)


def measure(arm):
    """{source key: {level: [copies, v3-flagged, 10-rule-flagged, [run keys]]}}, and per-level base."""
    sb = json.load(open(os.path.join(ROOT, "docs/defects/scoreboard-%s.json" % arm), encoding="utf-8"))
    fl = {(p, w, ri): set(r) for p, w, ri, t, r in sb["arms"][arm]["flagged_runs"]}
    src = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0, 0, []]))
    base = collections.defaultdict(lambda: [0, 0, 0])
    runs = {}
    for p in range(1, 605):
        d = json.load(open(os.path.join(ROOT, ".cache/letters/cuts-%s/%03d.json" % (arm, p)), encoding="utf-8"))
        for wid, w in d["words"].items():
            for ri, r in enumerate(w["runs"]):
                m = r.get("model") or {}
                c = m.get("copied")
                if m.get("drawn") or not isinstance(c, dict):
                    continue
                f = fl.get((p, wid, ri), set())
                v3, j10 = bool(f & set(V3_RULES)), bool(f & set(J10_RULES))
                lv = c.get("level")
                b = base[lv]
                b[0] += 1; b[1] += v3; b[2] += j10
                runs[(p, wid, ri)] = {"text": r["text"], "level": lv, "from": [tuple(x) for x in c["from"]],
                                      "fit": c.get("fit"), "flags": sorted(f)}
                for s in c.get("from", []):
                    a = src[tuple(s)][lv]
                    a[0] += 1; a[1] += v3; a[2] += j10; a[3].append((p, wid, ri))
    return src, base, runs


def rule(src):
    """[(source key, level, copies, v3, 10-rule)] the rule quarantines."""
    out = []
    for k, d in src.items():
        for lv in LEVELS:
            if lv in d:
                n, f, g, _ = d[lv]
                if n >= MIN_COPIES and f / n >= MIN_RATE:
                    out.append((k, lv, n, f, g))
    return sorted(out, key=lambda x: (-x[3], x[0]))


def fallback(quar_runs, runs):
    """Which level each quarantined run could fall to under the reduced freeze: the levels whose
    index still holds a candidate (the fit gates are only known from the build)."""
    from tools import family_copy as FC
    from tools import letter_skeleton as SK
    by_text, by_skel, by_ctx = FC._index()
    out = collections.Counter()
    per = {}
    for key in quar_runs:
        r = runs[key]
        page, wid, _ = key
        text = r["text"]
        nxt = []
        if r["level"] == "text" and [k for k in by_text.get(text, ()) if (k[0], k[1]) != (page, wid)]:
            nxt.append("text")
        sk = SK.skel_key_or_none(text)
        if sk is not None and [k for k in by_skel.get(sk, ()) if k[2] != text and (k[0], k[1]) != (page, wid)]:
            nxt.append("skeleton")
        ctxs = SK.joint_contexts(text) or []
        if ctxs and all([x for x in by_ctx.get(c, ()) if (x[0][0], x[0][1]) != (page, wid)] for c in ctxs):
            nxt.append("joint")
        per[key] = nxt
        out[nxt[0] if nxt else "model (or joint-partial)"] += 1
    return out, per


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--arm", required=True, help="the previous build, e.g. adopt5")
    ap.add_argument("--out", required=True, help="the next arm's name; writes .cache/family_copy/sources-<out>.json")
    ap.add_argument("--freeze", help="the freeze to reduce (default .cache/letters/merge-<arm>/sources.json)")
    a = ap.parse_args()
    freeze_in = a.freeze or os.path.join(ROOT, ".cache/letters/merge-%s/sources.json" % a.arm)
    fz = json.load(open(freeze_in, encoding="utf-8"))
    src, base, runs = measure(a.arm)
    print("base rate per level on %s [copies, v3, 10-rule]:" % a.arm)
    for lv, b in sorted(base.items()):
        print("  %-14s %6d %4d (%.2f%%) %5d (%.1f%%)" % (lv, b[0], b[1], 100 * b[1] / b[0], b[2], 100 * b[2] / b[0]))
    q = rule(src)
    print("\nquarantined (level, copies >= %d, v3 share >= %.2f): %d" % (MIN_COPIES, MIN_RATE, len(q)))
    quar = {}
    quar_runs = []
    for k, lv, n, f, g in q:
        others = {l2: v[:3] for l2, v in src[k].items() if l2 != lv}
        print("  p%-3d %-10s %-10s %-9s copies %3d  v3 %3d (%.0f%%)  10-rule %3d   other levels %s" % (
            k[0], k[1], k[2], lv, n, f, 100 * f / n, g, others))
        e = quar.setdefault("%d|%s|%s" % k, {"levels": [], "why": {}})
        e["levels"].append(lv)
        e["why"][lv] = {"copies": n, "v3": f, "j10": g}
        quar_runs += src[k][lv][3]
        if fz["verdicts"].get("%d|%s|%s" % k, "missing") is not None:
            print("    NOTE: not a source in %s (%s)" % (freeze_in, fz["verdicts"].get("%d|%s|%s" % k, "missing")))
    out = dict(fz)
    out["quarantine"] = quar
    out["quarantine_rule"] = {"from_arm": a.arm, "levels": list(LEVELS), "min_copies": MIN_COPIES,
                              "min_rate": MIN_RATE, "judge": list(V3_RULES)}
    os.makedirs(os.path.join(ROOT, ".cache/family_copy"), exist_ok=True)
    path = os.path.join(ROOT, ".cache/family_copy/sources-%s.json" % a.out)
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    nf3 = sum(1 for k in quar_runs if set(runs[k]["flags"]) & set(V3_RULES))
    nf10 = sum(1 for k in quar_runs if set(runs[k]["flags"]) & set(J10_RULES))
    print("\nruns copied from a quarantined (source, level): %d, of which v3-flagged %d, 10-rule-flagged %d"
          % (len(quar_runs), nf3, nf10))
    os.environ["QSVG_COPY_SOURCES"] = path
    os.environ.setdefault("QSVG_HANDCUTS", os.path.join(ROOT, fz["hand_cuts"]))
    from tools import family_copy as FC
    FC.FROZEN = path
    FC.reset()
    fb, per = fallback(quar_runs, runs)
    print("they would fall to (first level whose index still holds a candidate; the fit gates decide "
          "in the build): %s" % dict(fb))
    json.dump({"quarantined_runs": [[*k, runs[k]["text"], runs[k]["level"], [list(s) for s in runs[k]["from"]],
                                     runs[k]["fit"], runs[k]["flags"], per[k]] for k in sorted(quar_runs)]},
              open(path.replace(".json", ".runs.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("wrote %s (+ .runs.json)" % os.path.relpath(path, ROOT))


if __name__ == "__main__":
    main()
