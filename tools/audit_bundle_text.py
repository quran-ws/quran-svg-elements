#!/usr/bin/env python3
"""Every word of a SHIPPED bundle against its KFGQPC text: each letter and mark the text writes has its ink.

    python3 tools/audit_bundle_text.py <bundle-dir> [--jobs 8] [--json out.json] [--list]

Abdullah, 2026-10-23: "can we audit it against the text, so each word has its expected parts". The same
two-sided rules as tools/audit_glyph_link.py (whose `audit_word` this calls), run on the bundle's own
production pages instead of the letter build: the word's text is `qpc` in index/by-page/NNN.json, joined
to the page's word group by `word_key` (v1.1.2 vocabulary) or `data-wid` (branch vocabulary). One check
is added here, LETTER-TEXT MISMATCH: a letter group whose `data-text` is not the letter its `data-at`
points to in the qpc text (compared after folding the forms the two spellings write differently: alef
wasla/hamza seats, alef maqsura/ya, the tatweel, small letters).

The hizb sign ۞ is a glyph of the text (Abdullah, 2026-10-31): a bundle built with QSVG_BUNDLE_HIZB
writes it at the start of the marked word's qpc and links the rosette path to it with data-at. That
link answers the glyph, counted as `hizb-sign-linked` instead of `glyph-drawn-as-a-mark`.
"""
import argparse
import collections
import glob
import json
import os
import re
import sys
import unicodedata
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.audit_glyph_link import audit_word        # noqa: E402
from tools import letters_lib as L                   # noqa: E402

_WORD = re.compile(r'<g class="word"([^>]*)>')
_KEY = re.compile(r'data-(?:word-key|wid)="([^"]+)"')
_LET = re.compile(r'<g class="letter"([^>]*)>')
_HIZB_AT = re.compile(r'<path data-at="(\d+)"[^>]*data-mark="hizb"')
HIZB = "\u06de"
FOLD = {"ٱ": "ا", "أ": "ا", "إ": "ا", "آ": "ا", "ٲ": "ا", "ٳ": "ا", "ى": "ي", "ئ": "ي", "ۦ": "ي", "ؤ": "و", "ۥ": "و",
        "ة": "ه", "ۀ": "ه", "ٰ": "ا", "ـ": "", "ء": "ء"}


def fold(s):
    out = []
    for ch in s:
        if unicodedata.combining(ch) and ch != "ٰ":
            continue
        out.append(FOLD.get(ch, ch))
    return "".join(out)


def page(args):
    root, p = args
    svg = open(os.path.join(root, "pages", "%03d.svg" % p), encoding="utf-8").read()
    idx = json.load(open(os.path.join(root, "index", "by-page", "%03d.json" % p), encoding="utf-8"))
    qpc = {w.get("word_key") or w.get("wid"): w.get("qpc") for w in idx.get("words", [])}
    starts = [(m.start(), m.end(), _KEY.search(m.group(1))) for m in _WORD.finditer(svg)]
    counts, detail = collections.Counter(), collections.defaultdict(list)
    nwords = nglyph = 0
    body = L.body_code_points()
    seen = set()
    for i, (s, e, km) in enumerate(starts):
        if not km:
            counts["word-without-key"] += 1
            continue
        key = km.group(1)
        seen.add(key)
        inner = svg[e:starts[i + 1][0] if i + 1 < len(starts) else len(svg)]
        q = qpc.get(key)
        nwords += 1
        if not q:
            counts["no-text"] += 1
            detail["no-text"].append(key)
            continue
        nglyph += sum(1 for ch in q if ch in body and ch != " ")
        res = audit_word({"wid": key, "attrs": {"data-qpc": q}, "inner": inner})
        # a tatweel joined to the letter before it is by design (his rule, 2026-10-23): that group's
        # offsets are not "sharing ink"
        tat = set()
        for m in _LET.finditer(inner):
            at = re.search(r'data-at="([\d ]+)"', m.group(1))
            ats = [int(x) for x in at.group(1).split()] if at else []
            if len(ats) > 1 and any(i < len(q) and q[i] == "\u0640" for i in ats) \
                    and sum(1 for i in ats if i < len(q) and q[i] != "\u0640") <= 1:
                tat.update(ats)
        if tat and "glyph-sharing-ink" in res:
            keep = [x for x in res["glyph-sharing-ink"] if int(x.split("@")[1].split()[0]) not in tat]
            res["tatweel-with-previous-letter"] = [x for x in res["glyph-sharing-ink"] if x not in keep]
            if keep:
                res["glyph-sharing-ink"] = keep
            else:
                del res["glyph-sharing-ink"]
        # the hizb sign ۞ is a glyph of the word's text whose ink is the rosette, a mark path
        # (bundle_letters.hizb_link, Abdullah 2026-10-31): linked, it is that glyph's ink
        hz = {int(x.group(1)) for x in _HIZB_AT.finditer(inner)}
        if hz and "glyph-drawn-as-a-mark" in res:
            keep = [x for x in res["glyph-drawn-as-a-mark"]
                    if not (x.startswith(HIZB + "@") and int(x.split("@")[1].split()[0]) in hz)]
            res["hizb-sign-linked"] = [x for x in res["glyph-drawn-as-a-mark"] if x not in keep]
            if keep:
                res["glyph-drawn-as-a-mark"] = keep
            else:
                del res["glyph-drawn-as-a-mark"]
        for m in _LET.finditer(inner):
            a = m.group(1)
            at = re.search(r'data-at="([\d ]+)"', a)
            tx = re.search(r'data-text="([^"]*)"', a)
            if not at or not tx:
                continue
            want = fold("".join(q[int(x)] for x in at.group(1).split() if int(x) < len(q)))
            got = fold(tx.group(1))
            if want != got:
                res.setdefault("letter-text-mismatch", []).append("%s at %s (text %s)" % (tx.group(1), at.group(1), want))
        for k, v in res.items():
            counts[k] += len(v)
            if len(detail[k]) < 6:
                detail[k].append("%s %s: %s" % (key, q, "; ".join(v[:4])))
    missing = [k for k in qpc if k not in seen]
    if missing:
        counts["word-in-index-not-on-page"] += len(missing)
        detail["word-in-index-not-on-page"] += missing[:6]
    return p, nwords, nglyph, dict(counts), dict(detail)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--json")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    pages = sorted(int(os.path.basename(f)[:3]) for f in glob.glob(os.path.join(a.bundle, "pages", "[0-9][0-9][0-9].svg")))
    tot, words, glyphs, ex = collections.Counter(), 0, 0, collections.defaultdict(list)
    per = {}
    with ProcessPoolExecutor(a.jobs) as P:
        for p, nw, ng, c, d in P.map(page, [(a.bundle, p) for p in pages]):
            words += nw; glyphs += ng; tot.update(c); per[p] = c
            for k, v in d.items():
                ex[k] += ["p%03d %s" % (p, x) for x in v]
    print("pages %d  words %d  letters the text writes %d" % (len(pages), words, glyphs))
    order = ["glyph-without-ink", "glyph-drawn-as-a-mark", "glyph-sharing-ink", "mark-without-ink",
             "ink-without-a-glyph", "two-glyphs-one-ink", "letter-text-mismatch", "no-text",
             "word-in-index-not-on-page", "word-without-key", "tatweel-with-previous-letter",
             "hizb-sign-linked"]
    for k in order + sorted(set(tot) - set(order)):
        print("  %-28s %7d   words affected on %d pages" % (k, tot.get(k, 0), sum(1 for c in per.values() if c.get(k))))
    if a.list:
        for k in order:
            for x in ex.get(k, [])[:15]:
                print("   %s | %s" % (k, x))
    if a.json:
        json.dump({"pages": len(pages), "words": words, "glyphs": glyphs, "totals": dict(tot),
                   "per_page": {str(p): c for p, c in per.items() if c}, "examples": {k: v[:200] for k, v in ex.items()}},
                  open(a.json, "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
