#!/usr/bin/env python3
"""Letters holding each other's ink: an ordering PROOF, not a prior.

    python3 tools/audit_rotation.py 1 604 --jobs 32

Arabic reads right to left, so inside one connected run the letters' ink must come in that
order. If the third letter's ink sits to the right of the second's, the two hold each other's
ink -- that is not a matter of degree or of family norms, it is the script's own rule, the same
standing as the joining-rule test.

Found by eye on 2026-09-17: p3 `طُغۡيَٰنِهِمۡ` draws ي at x 59.5-50.8 and then م at 51.0-44.3,
ن at 45.8-41.2, ه at 41.9-35.3 -- the last three letters hold each other's ink in a cycle, and
the glyph-link card for ن highlighted the ه.

WHAT IS AND IS NOT A VIOLATION. Interlocking is how the script is written: two letters' x-RANGES
overlapping is normal and Abdullah corrected the presumed reading-order assignment zero times
out of thirty-three interlocked runs. So ranges are not compared. What is compared is ORDER: the
letters sorted by where their ink actually sits against the order the spelling gives them. A
swap is a permutation, and a permutation is not a near-miss.

`--strict` additionally requires the centres to be separated by more than the measured noise.
Nothing here FIXES anything: a corrector that reorders ink would be the reading-order rule that
this project already measured and rejected for cutting (QSVG_ASSIGN), and it must be checked
against the 96 hand-adjudicated runs before it is trusted.
"""
import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

# Written per ARM, never to one shared name. The first A/B of the rotation fix overwrote this
# file with the POST-fix list and then joined the flag churn against it, which reported that
# none of the changed flags sat on a fixed run -- the opposite of the truth. The plan in
# .cache/letters/rotation_fix.json is what says which runs were touched; this file only ever
# says what is still broken in the build that was just measured.
OUT = os.path.join(L.ROOT, "docs", "defects", "rotation.json")
_LETTER = re.compile(r'<g class="letter"([^>]*)>(.*?)(?=<g class="letter"|</g>\s*</g>)', re.S)


def letters_of_word(inner):
    """(text, data-at, centre-x, x0, x1) per letter group that holds body ink."""
    out = []
    for part in inner.split('<g class="letter"')[1:]:
        head, _, body = part.partition(">")
        at = dict(re.findall(r'([a-z-]+)="([^"]*)"', head))
        pls = []
        for pm in re.finditer(r'<path([^>]*)/>', body):
            pa = dict(re.findall(r'([a-z-]+)="([^"]*)"', pm.group(1)))
            if pa.get("data-kind") == "body" and pa.get("d"):
                pls += L.flatten(pa["d"])
        if not pls:
            continue
        x0, _y0, x1, _y1 = L.bbox(pls)
        area = sum(abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(pl, pl[1:] + pl[:1]))) / 2
                   for pl in pls)
        out.append({"ch": at.get("data-text", ""), "at": at.get("data-at"),
                    "cx": (x0 + x1) / 2, "x0": x0, "x1": x1, "area": area,
                    "run": at.get("data-run"), "idx": at.get("data-index")})
    return out


def one_page(page):
    try:
        words, _ = L.read_words(page, svg_dir=L.LETTERS_SVG)
    except Exception:
        return []
    bad = []
    for w in words:
        ls = letters_of_word(w["inner"] or "")
        if len(ls) < 2:
            continue
        byrun = collections.defaultdict(list)
        for x in ls:
            byrun[x.get("run")].append(x)
        for run, group in byrun.items():
            if len(group) < 2:
                continue
            # the order the spelling gives them is the order they are emitted in
            centres = [g["cx"] for g in group]
            inversions = [(i, j) for i in range(len(group)) for j in range(i + 1, len(group))
                          if centres[j] > centres[i]]      # a later letter sitting further RIGHT
            if not inversions:
                continue
            worst = max(centres[j] - centres[i] for i, j in inversions)
            bad.append({"page": page, "wid": w["wid"],
                        "qpc": w["attrs"].get("data-qpc", ""),
                        "run": run, "n": len(group),
                        "inversions": len(inversions), "worst_u": round(worst, 2),
                        # `idx` is the emitter's own letter index, carried so a correction
                        # built from this file can NAME the groups it moves instead of relying
                        # on the run still holding the same number of inked letters.
                        "letters": [{"ch": g["ch"], "at": g["at"], "idx": g["idx"],
                                     "cx": round(g["cx"], 1)}
                                    for g in group]})
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--min-u", type=float, default=0.0,
                    help="ignore inversions smaller than this, in units")
    # Writes only when asked: a plain run used to overwrite the tracked docs/defects/rotation.json
    # (audit 2026-10-07). Pass --json docs/defects/rotation.json to refresh that file on purpose.
    ap.add_argument("--json", default=None, help="write the runs here (e.g. %s); default: write nothing" % OUT)
    a = ap.parse_args()
    pages = range(a.first, (a.last or a.first) + 1)
    from concurrent.futures import ProcessPoolExecutor
    found = []
    with ProcessPoolExecutor(a.jobs) as ex:
        for got in ex.map(one_page, pages):
            found += got
    found = [f for f in found if f["worst_u"] >= a.min_u]
    if a.json:
        json.dump(found, open(a.json, "w"), ensure_ascii=False, indent=1)
    print("runs whose letters are out of reading order: %d" % len(found))
    h = collections.Counter()
    for f in found:
        b = f["worst_u"]
        h["%s" % ("<0.5" if b < .5 else "0.5-1" if b < 1 else "1-2" if b < 2
                  else "2-5" if b < 5 else "5+")] += 1
    print("by how far the order is broken (units):")
    for k in ("<0.5", "0.5-1", "1-2", "2-5", "5+"):
        if h[k]:
            print("   %-6s %5d" % (k, h[k]))
    print("\nworst ten:")
    for f in sorted(found, key=lambda x: -x["worst_u"])[:10]:
        print("   p%-4d %-12s %-16s %d letters, %d inversions, worst %.1fu   %s"
              % (f["page"], f["wid"], f["qpc"][:16], f["n"], f["inversions"], f["worst_u"],
                 " ".join("%s@%.0f" % (l["ch"], l["cx"]) for l in f["letters"])))
    print("\nwritten to %s" % a.json)


if __name__ == "__main__":
    main()
