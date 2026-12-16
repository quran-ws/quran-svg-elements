#!/usr/bin/env python3
"""Give each letter of a STACKED pair its own ink back, by exchanging the two labels.

    python3 tools/fix_stacked.py                 # write the plan
    python3 tools/fix_stacked.py --report        # what it would touch, and against what evidence

WHAT IT FIXES. `audit_letter_geometry`'s `stacked` check finds adjacent letters of one run
drawn one ABOVE the other rather than along the line — the ي and خ of p4 2:20:3 يَخۡطَفُ, parted
by a chord 89.6 degrees off vertical. Where the second letter is a ح-body (ح ج خ — one shape,
three dottings) and the FIRST letter is drawn on top, the two labels are exchanged: the build's
ح holds the ل's ink and the build's ل holds the ح's.

WHY A SWAP IS THE WHOLE FIX. Abdullah cut twelve of these by hand with the mode sealed
(`docs/defects/cut-by-hand-hfam`, 12/12). On seven of the eight he re-cut in the stacked mode,
his `d` is the build's `d` with the SIGN FLIPPED and the magnitude unchanged — same ink, same
boundary, labels exchanged. On the four controls his `d` equals the build's to the second
decimal. p023 لخير is the one exception in twelve, where the boundary is wrong too.

So the correction is label-only and pixel-identical by construction: it permutes the emitted
groups and never touches a curve. It rides the plan mechanism `QSVG_ROTFIX` already uses, and
for the reason recorded there — a plan that NAMES the groups it moves (`li`) fails visibly when
it goes stale, where a positional one was an invisible no-op for three days.

WHAT IT DOES NOT TOUCH. The `لى`/`فى` stacked families (909 pairs) are a different shape — a
final ى sweeping back under the letter before it — and no hand cut has adjudicated them. And
`p370 26:61:3 لجمعا` is stacked and CORRECT, so a rule keyed on the geometry alone will touch
it wrongly; it is listed by `--report` and is the bound on this claim.
"""
import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                      # noqa: E402

FLAGS = os.path.join(L.ROOT, "docs", "defects", "letter_geometry.json")
OUT = os.path.join(L.ROOT, ".cache", "letters", "stacked_fix.json")
H_BODY = set("حجخ")
KNOWN = ("docs/defects/lh_transposed.json", "docs/defects/lj_transposed.json")


def rows():
    """The stacked pairs this plan claims: a ح-body second, its neighbour drawn on top."""
    out = []
    for r in json.load(open(FLAGS, encoding="utf-8")):
        if r.get("check") != "stacked":
            continue
        a, b = r["pair"][0], r["pair"][1]
        if b not in H_BODY or r.get("above") != a:
            continue
        if r.get("after_idx") is None or r.get("run") is None:
            continue
        out.append(r)
    return out


def plan(rs):
    """One record per run: `li` names the two groups, `perm` exchanges them."""
    by = collections.defaultdict(list)
    for r in rs:
        by[(r["page"], r["wid"], r["run"])].append(r)
    out = []
    for (page, wid, run), group in sorted(by.items()):
        for r in group:
            ia, ib = int(r["after_idx"]), int(r["idx"])
            out.append({"page": page, "wid": wid, "run": str(run), "pair": r["pair"],
                        "li": [ia, ib], "perm": [1, 0],
                        "cov": r.get("cov"), "yfrac": r.get("yfrac")})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    rs = rows()
    p = plan(rs)
    known = set()
    for f in KNOWN:
        path = os.path.join(L.ROOT, f)
        if os.path.exists(path):
            known |= {(x["page"], x["wid"]) for x in json.load(open(path, encoding="utf-8"))}
    mine = {(x["page"], x["wid"]) for x in p}
    print("%d runs to swap, %d words, %d pages" % (len(p), len(mine), len({x["page"] for x in p})))
    print("known transposed by hand: %d — this plan holds %d of them (%.1f%%), and misses %d"
          % (len(known), len(known & mine), 100 * len(known & mine) / max(len(known), 1),
             len(known - mine)))
    print("pairs:", ", ".join("%s %d" % (k, v) for k, v in
                              collections.Counter(x["pair"] for x in p).most_common(14)))
    bound = [x for x in p if x["page"] == 370 and x["wid"] == "26:61:3"]
    print("the known counterexample p370 26:61:3 لجمعا is %sin this plan"
          % ("" if bound else "NOT "))
    if a.report:
        return
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"runs": p}, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("wrote", OUT)
    print("the emitter reads it when QSVG_STACKFIX=1; nothing is adopted until the gates run")


if __name__ == "__main__":
    main()
