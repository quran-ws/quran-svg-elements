#!/usr/bin/env python3
"""Which KFGQPC character draws which mark, asked of the mushaf.

    python3 tools/build_mark_label_map.py        # -> .cache/qpc_mark_labels.json

Every mark in the emitted SVG carries a family name -- `fatha`, `sifr-mustadir`, `wasl-awla` --
and to link it to the KFGQPC text you need to know which character produces it. The pipeline
has that table for UTHMANI, and it is wrong for KFGQPC in the place it matters most: the two
texts swap two code points. Uthmani writes U+0652 for a sukun and U+06DF for the silent circle;
KFGQPC writes U+06E1 for the sukun and U+0652 for the circle. Read the uthmani table against
the KFGQPC text and 3,988 words get the wrong name for a mark they draw perfectly.

Two derivations, because neither answers the whole question, and each is exactly right about
the half the other gets wrong.

  THE TEXT gives the FAMILY. Both spellings describe the same word, so align them letter by
  letter, pair the marks of a letter where the two agree on how many there are, and read off
  the name the pipeline already has for the uthmani character. Every pairing is a direct
  observation with nothing else it could be -- 100% agreement on thirteen of the sixteen
  characters that have enough of it. What it cannot do is tell two members of one family apart:
  the uthmani table calls U+06DF and U+06E0 both `small-circle` and every waqf sign `waqf`, so
  a pairing through it can only return the family.

  THE INK splits the family. Count the words where a character's count equals a mark label's
  count; the true label agrees in nearly all of them. What this cannot do on its own is handle
  a mark that shares its word: a fatha's count matches some `dot` count in one word in six, and
  U+0652's matches a `damma` in three quarters of its words, because كَفَرُواْ has both. So it
  is read only where it is clean.

The rule: take the ink's name where its evidence is unambiguous -- the counts agree in 95% of
the character's words, over at least 20 of them -- and the text's family otherwise. That is
what settles the two characters this table exists for. KFGQPC swaps two code points against
uthmani (U+06E1 for the sukun, U+0652 for the silent circle), so reading the uthmani table
straight gives 3,841 marks the wrong name; and of the two circles the ink alone knows that
U+0652 is the round one and U+06E0 the upright.

A character with too little of either falls back to the HARAKA table and is recorded
`"proven": false` -- not enough to call, and saying so is the point.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

OUT = os.path.join(L.ROOT, ".cache", "qpc_mark_labels.json")
MIN_SEEN = 20             # pairings, or words, before either derivation is believed
MIN_AGREE = 0.90          # of the pairings, for the text to name the family
INK_AGREE = 0.95          # of the character's words, for the ink to name the mark
INK_SURE = 5              # ...or a perfect agreement over this many, for the rare signs


def _page(page):
    """(text pairings, ink co-occurrences) for one page.

    The pairings are [(KFGQPC mark character, the uthmani name for it)…]; the co-occurrences
    are [({character: count}, {ink label: count})…] per word.
    """
    words, _ = L.read_words(page)
    body = L.body_code_points()
    pairs, cooc = [], []
    for w in words:
        q, u = w["attrs"].get("data-qpc"), w.get("uthmani")
        if not q:
            continue
        cc = collections.Counter(c for c in q if c not in body and c != " ")
        if cc:
            lc = collections.Counter(p["mark"] for p in w["paths"]
                                     if p["kind"] == "mark" and p["mark"])
            cooc.append((dict(cc), dict(lc)))
        if not u:
            continue
        try:
            ul = L.letters_of(u)
        except ValueError:
            continue
        for a, b in zip(ul, L.align_to_qpc(ul, q)):
            if b is None:
                continue
            # only where the two spellings agree on how many marks this letter carries, so
            # the k-th is the k-th and nothing has to be guessed
            qm = [q[i] for i in b.get("mark_at") or () if q[i] not in body]
            if len(qm) != len(a["marks"]):
                continue
            pairs += list(zip(qm, a["marks"]))
    return pairs, cooc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    paired = collections.defaultdict(collections.Counter)
    seen = collections.Counter()
    agree = collections.defaultdict(collections.Counter)
    with ProcessPoolExecutor(a.jobs) as ex:
        for prs, cooc in ex.map(_page, range(1, 605)):
            for ch, lab in prs:
                paired[ch][lab] += 1
            for cc, lc in cooc:
                seen.update(cc)
                for ch, n in cc.items():
                    for lab, m in lc.items():
                        if m == n:
                            agree[ch][lab] += 1

    table = {}
    for ch in sorted(seen, key=lambda c: -seen[c]):
        n = seen[ch]
        ilab, ik = (agree[ch].most_common(1) or [(None, 0)])[0]
        ink_ok = bool(ilab and (n >= MIN_SEEN and ik >= INK_AGREE * n
                                or n >= INK_SURE and ik == n))
        pc = paired.get(ch) or collections.Counter()
        pn = sum(pc.values())
        plab, pk = pc.most_common(1)[0] if pn else (None, 0)
        text_ok = bool(plab and pn >= MIN_SEEN and pk >= MIN_AGREE * pn)
        if ink_ok:
            lab, why = ilab, "ink"
        elif text_ok:
            lab, why = plab, "text"
        else:
            fall = L.HARAKA.get(ch, (None,))[0]
            lab, why = L._EMIT_NAME.get(fall, fall) or ilab, "haraka"
        table["%04X" % ord(ch)] = {
            "label": lab, "from": why, "proven": ink_ok or text_ok,
            "words": n, "ink": ilab, "ink_agree": round(ik / n, 4) if n else 0.0,
            "pairings": pn, "text": plab, "text_agree": round(pk / pn, 4) if pn else 0.0}

    json.dump(table, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    proven = sum(1 for v in table.values() if v["proven"])
    print("%s: %d characters, %d settled (%d by the ink, %d by the text)"
          % (a.out, len(table), proven,
             sum(1 for v in table.values() if v["from"] == "ink"),
             sum(1 for v in table.values() if v["from"] == "text")))
    print("\n%-4s %-7s %7s %-15s %7s %-15s  %s"
          % ("", "U+", "words", "ink says", "pairs", "text says", "label"))
    for k, v in sorted(table.items(), key=lambda kv: -kv[1]["words"]):
        print("%-4s U+%-5s %7d %-15s %7d %-15s  %-16s %s"
              % (chr(int(k, 16)), k, v["words"],
                 "%s %.0f%%" % (v["ink"] or "-", 100 * v["ink_agree"]),
                 v["pairings"], "%s %.0f%%" % (v["text"] or "-", 100 * v["text_agree"]),
                 v["label"] or "-",
                 {"ink": "", "text": "", "haraka": "(fallback)"}[v["from"]]))


if __name__ == "__main__":
    main()
