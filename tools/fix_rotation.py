#!/usr/bin/env python3
"""Give each letter back its own ink, where the reading order PROVES they were swapped.

    python3 tools/fix_rotation.py --report          # what it would change, and nothing else
    python3 tools/fix_rotation.py --check           # against the 96 runs Abdullah adjudicated
    python3 tools/fix_rotation.py --apply 1 604     # write overrides the emitter reads

WHAT IT DOES AND DOES NOT TOUCH. It moves no curve and cuts nothing: the ink stays exactly where
the artwork draws it, and only the LABEL on each piece changes -- which `<g class="letter">` a
path belongs to. So it is pixel-identical by construction, the same way `QSVG_ASSIGN` was, and
the raster gate is still run because "by construction" has been wrong before.

WHY THIS IS NOT THE RULE THAT WAS REJECTED. `QSVG_ASSIGN` handed every run's pieces to letters in
reading order wherever the counts allowed, and measured worse: the gate's size row rose 215 to
267, uniformly. That rule fired on runs where nothing was wrong. This one fires only where the
ORDER IS BROKEN -- a later letter's ink sitting to the right of an earlier letter's, which the
script forbids -- and it restores the order rather than imposing one.

THE THRESHOLD IS MEASURED, NOT CHOSEN. Over 604 pages the inversion depth has a floor of noise
from interlocking (letters whose centres differ by a fraction of a unit, which is how the script
is written) and the real defects sit far above it. p3 طُغۡيَٰنِهِمۡ, found by eye, is 9.1u where
the noise on the same page is 0.1-0.5u.

BEFORE ANY OF IT IS ADOPTED it is checked against `docs/defects/assign_verdicts.jsonl` -- 96 runs
whose piece-to-letter mapping Abdullah settled by hand. A corrector that contradicts him there is
wrong whatever the audits say.
"""
import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                  # noqa: E402
from tools.audit_rotation import letters_of_word    # noqa: E402

ROT = os.path.join(L.ROOT, "docs", "defects", "rotation.json")
OUT = os.path.join(L.ROOT, ".cache", "letters", "rotation_fix.json")
VERDICTS = os.path.join(L.ROOT, "docs", "defects", "assign_verdicts.jsonl")


def plan(min_u):
    """[(page, wid, run, [(from_index, to_index)…])] — the permutation that restores the order."""
    rows = json.load(open(ROT, encoding="utf-8"))
    out = []
    for r in rows:
        if r["worst_u"] < min_u:
            continue
        ls = r["letters"]
        order = sorted(range(len(ls)), key=lambda i: -ls[i]["cx"])   # right to left
        if order == list(range(len(ls))):
            continue
        # `li` names the LETTER INDEX of each group this plan moves, so the emitter permutes
        # exactly those and nothing else. Without it the plan was positional and the emitter
        # could only apply it by checking that the run still held the same NUMBER of inked
        # letters -- which silently stopped being true. Measured 2026-09-18: all 426 plans were
        # being skipped and `rotation-fixed` appears 0 times in 604 pages, because letters like
        # the dagger alef of طُغۡيَٰنِهِمۡ now emit as their own group and the counts no longer
        # lined up. A plan that names what it moves cannot go stale in silence: an index that is
        # gone is a visible mismatch, not an invisible no-op.
        li = [l.get("idx") for l in ls]
        out.append({"page": r["page"], "wid": r["wid"], "run": r["run"],
                    "qpc": r["qpc"], "worst_u": r["worst_u"],
                    "letters": [l["ch"] for l in ls],
                    "li": [int(x) for x in li] if all(x is not None for x in li) else None,
                    "perm": order,
                    "moves": [(i, order.index(i)) for i in range(len(ls)) if order.index(i) != i]})
    return out


def check_against_hand(p):
    """Does the corrector contradict a run Abdullah settled by hand?"""
    if not os.path.exists(VERDICTS):
        return None
    hand = set()
    for line in open(VERDICTS, encoding="utf-8"):
        if line.strip():
            v = json.loads(line)
            hand.add((v.get("page"), v.get("wid")))
    touched = [x for x in p if (x["page"], x["wid"]) in hand]
    return hand, touched


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--apply", nargs=2, type=int, metavar=("FIRST", "LAST"))
    ap.add_argument("--min-u", type=float, default=2.0,
                    help="how far the order must be broken before it counts; the default sits "
                         "above the interlocking noise measured on p3 (0.1-0.5u)")
    a = ap.parse_args()
    if not os.path.exists(ROT):
        return print("run tools/audit_rotation.py 1 604 --json %s first" % ROT)
    p = plan(a.min_u)
    print("runs whose order is broken by >= %.1fu: %d" % (a.min_u, len(p)))
    byn = collections.Counter(len(x["letters"]) for x in p)
    print("by run length:", dict(sorted(byn.items())))
    seqs = collections.Counter("".join(x["letters"]) for x in p)
    print("commonest letter sequences:", seqs.most_common(6))
    got = check_against_hand(p)
    if got:
        hand, touched = got
        print("\nagainst the %d runs Abdullah adjudicated by hand: this corrector touches %d"
              % (len(hand), len(touched)))
        for t in touched[:10]:
            print("   p%-4d %-12s %s   perm %s" % (t["page"], t["wid"], t["qpc"][:14], t["perm"]))
        if not touched:
            print("   none — it contradicts nothing he settled, and confirms nothing either")
    if a.report or a.check:
        for x in sorted(p, key=lambda x: -x["worst_u"])[:12]:
            print("   p%-4d %-12s %-16s %s  worst %.1fu  moves %s"
                  % (x["page"], x["wid"], x["qpc"][:16], "".join(x["letters"]), x["worst_u"],
                     x["moves"]))
    if a.apply:
        sel = [x for x in p if a.apply[0] <= x["page"] <= a.apply[1]]
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        json.dump({"min_u": a.min_u, "runs": sel}, open(OUT, "w"), ensure_ascii=False)
        print("\nwrote %d corrections to %s" % (len(sel), OUT))
        print("the emitter reads it when QSVG_ROTFIX=1; nothing is adopted until the gates run")


if __name__ == "__main__":
    main()
