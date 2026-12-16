#!/usr/bin/env python3
"""Is the same run split the same way every time it is drawn?

    python3 tools/audit_letter_splits.py                       # summary, worst families first
    python3 tools/audit_letter_splits.py --family كا           # one family in detail
    python3 tools/audit_letter_splits.py --json docs/defects/letter_splits.json

Every audit this project has counts something: letters against the text, marks against the
budget, area against a norm. All of them pass a run whose letters are present, owned and
the right size -- and say nothing about whether the BOUNDARY between them is in the same
place as in the other nine hundred runs of the same shape. That is the defect Abdullah saw
by eye on a coloured page: "the line split is not uniform in the results".

So: for every run text drawn often enough to have a norm, take each letter's share of the
run's ink and ask whether the shares agree. Three things come out of it, in order of how
much they prove:

  1. A family whose share distribution has an EMPTY BAND is split two or more different
     ways. It is tempting to call that a proof that one of them is wrong. IT IS NOT, and كا
     is the case that showed it: the kaf holds 0.30-0.36 of the ink in 86 runs and 0.63-0.76
     in 391, with nothing in between, on a glyph whose bbox dimensions agree to two decimals
     -- and when Abdullah was shown twelve of them split nine ways each and asked to pick, he
     kept BOTH, at 0.304 and 0.664 (2026-09-13, reported.json item 46). The gap separates two
     things that really are different. So a gap says "ask", not "fix": it locates the
     question, and only a person or a second signal answers it.
  2. A family with one mode but a long tail: the outliers are candidates, not proofs.
  3. A family that is genuinely two glyphs. The print sets a stretched form to justify a
     line -- كا is 10.8 wide by 14.2 tall in one form and 23.7 by 11.6 in the other -- and
     their shares differ for a real reason, so a gap is not always a defect. This first
     version does NOT separate them: read a flagged family against the glyph before
     believing it. Splitting by run width is the next step and is why the width is carried.
"""
import argparse
import json
import os
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

MIN_FAMILY = 20          # below this there is no norm to measure against
GAP = 0.10               # an empty band this wide in the share splits a family in two


def collect(first, last):
    """(run text, width class) → [(share vector, page, wid, run width)…] from the cut records."""
    out = defaultdict(list)
    for p in range(first, last + 1):
        f = os.path.join(L.CUTS_DIR, "%03d.json" % p)
        if not os.path.exists(f):
            continue
        rec = json.load(open(f, encoding="utf-8"))
        for wid, w in rec["words"].items():
            for r in w["runs"]:
                m = r.get("model") or {}
                sh = m.get("share")
                if not sh or len(sh) < 2:
                    continue
                out[r["text"]].append((list(sh), p, wid))
    return out


def modes(vals, gap=GAP):
    """Split a sorted 1-D sample wherever it leaves a gap of `gap` with nothing in it.

    An empty band is the whole point: a spread is one answer measured imprecisely, a gap is
    two different answers. Returns [(lo, hi, count)…] in order.
    """
    v = np.sort(np.asarray(vals))
    if not len(v):
        return []
    cuts = np.nonzero(np.diff(v) > gap)[0]
    out, start = [], 0
    for c in list(cuts) + [len(v) - 1]:
        out.append((float(v[start]), float(v[c]), int(c - start + 1)))
        start = c + 1
    return out


def report(fams, args):
    rows = []
    for text, items in fams.items():
        if len(items) < MIN_FAMILY:
            continue
        n = len(items[0][0])
        if any(len(sh) != n for sh, p, w in items):
            continue                                  # a family cut into different counts
        for k in range(n - 1):                        # the boundary after letter k
            vals = [sh[k] for sh, p, w in items]
            ms = modes(vals)
            if len(ms) < 2:
                continue
            ms.sort(key=lambda m: -m[2])
            main, rest = ms[0], ms[1:]
            odd = sum(m[2] for m in rest)
            rows.append({
                "run": text, "after_letter": k, "instances": len(items),
                "main_mode": [round(main[0], 3), round(main[1], 3)], "main_count": main[2],
                "other_modes": [[round(a, 3), round(b, 3), c] for a, b, c in rest],
                "in_the_minority": odd,
                "gap": round(min(abs(main[0] - b) if b < main[0] else abs(a - main[1])
                                 for a, b, c in rest), 3),
                "examples": [[p, w, round(sh[k], 3)] for sh, p, w in items
                             if any(a <= sh[k] <= b for a, b, c in rest)][:8],
            })
    rows.sort(key=lambda r: -r["in_the_minority"])
    tot = sum(r["in_the_minority"] for r in rows)
    print("families measured: %d with %d instances or more" %
          (len([t for t, i in fams.items() if len(i) >= MIN_FAMILY]), MIN_FAMILY))
    print("boundaries cut more than one way: %d, covering %s runs in the minority\n" %
          (len(rows), "{:,}".format(tot)))
    print("%-12s %-6s %-9s %-24s %-8s %s" % ("run", "after", "instances", "main mode", "minority", "gap"))
    for r in rows[:args.top]:
        print("%-12s %-6d %-9d %-24s %-8d %.3f" %
              (r["run"], r["after_letter"], r["instances"],
               "%.3f-%.3f (%d)" % (r["main_mode"][0], r["main_mode"][1], r["main_count"]),
               r["in_the_minority"], r["gap"]))
    if args.family:
        print("\n--- %s ---" % args.family)
        for r in rows:
            if r["run"] != args.family:
                continue
            print("boundary after letter %d: main %.3f-%.3f (%d runs), other modes %s"
                  % (r["after_letter"], r["main_mode"][0], r["main_mode"][1], r["main_count"],
                     r["other_modes"]))
            for p, w, v in r["examples"]:
                print("   p%-4d %-12s share %.3f" % (p, w, v))
    if args.json:
        json.dump(rows, open(args.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\nwrote %s" % args.json)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int, nargs="?", default=1)
    ap.add_argument("last", type=int, nargs="?", default=604)
    ap.add_argument("--family", help="print every minority instance of one run text")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--json")
    args = ap.parse_args()
    report(collect(args.first, args.last), args)


if __name__ == "__main__":
    main()
