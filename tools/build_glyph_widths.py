#!/usr/bin/env python3
"""The advance width of every code point the KFGQPC text uses, cached as data.

    python3 tools/build_glyph_widths.py            # → .cache/glyph_widths.json

The goal is to link every glyph of the KFGQPC text to its exact shape, and the first question
that needs answering is which code points ARE glyphs that occupy space. The pipeline has been
answering it from a hand-built table of letters and harakat, kept in step with the text by
hand — which is how the tatweel came to be skipped outright despite being 670 units wide, and
why `ء`, `أ` and `ٱ` each needed their own case.

The font already knows. A code point with a non-zero advance is drawn and takes room; one with
a zero advance combines onto the glyph before it. That is not a convention someone chose, it
is what the typesetting does, and Abdullah's rule follows from it directly: "each non zero
width in the word should has in ink" (2026-09-14).

Cached rather than read live, because the font is not in the repository (the public history
was rewritten to remove it) and a 200-entry table is data the pipeline can carry.
"""
import json
import os
import sys
import unicodedata as ud

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

FONT = os.path.join(L.ROOT, "tools", "review-platform", "assets", "UthmanicHafs_V22.ttf")
OUT = os.path.join(L.ROOT, ".cache", "glyph_widths.json")


def main():
    from fontTools.ttLib import TTFont
    if not os.path.exists(FONT):
        sys.exit("font not found: %s\n(it is not in the public repo -- see docs/LETTERS.md)" % FONT)
    f = TTFont(FONT)
    cmap = f.getBestCmap()
    hmtx = f["hmtx"]
    upem = f["head"].unitsPerEm

    # every code point the mushaf's own texts contain, so the table covers what is used
    used = set()
    import glob
    for path in sorted(glob.glob(os.path.join(L.ROOT, ".cache", "words-qpc", "page-*.json"))):
        d = json.load(open(path, encoding="utf-8"))
        for v in (d.get("verses") or []):
            for w in v.get("words", []):
                for k in ("qpc_uthmani_hafs", "text_uthmani", "text"):
                    used.update(w.get(k) or "")
    used.discard(" ")

    out = {"upem": upem, "font": os.path.basename(FONT), "widths": {}}
    missing = []
    for ch in sorted(used):
        g = cmap.get(ord(ch))
        if g is None:
            missing.append(ch)
            continue
        out["widths"]["%04X" % ord(ch)] = hmtx[g][0]
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)

    body = sum(1 for v in out["widths"].values() if v > 0)
    print("%s: %d code points, %d with width, %d combining (upem %d)"
          % (OUT, len(out["widths"]), body, len(out["widths"]) - body, upem))
    if missing:
        print("not in the font's cmap (%d): %s"
              % (len(missing), " ".join("U+%04X" % ord(c) for c in missing[:12])))
    print("\nthe ones that decide a mapping:")
    for ch in "اٱأإءؤئـٰٔۥۦًٌٍَُِّْۢ":
        w = out["widths"].get("%04X" % ord(ch))
        if w is None:
            continue
        print("   %-3s U+%04X %-42s %5d  %s" % (ch, ord(ch), ud.name(ch, "?")[:42], w,
                                                "glyph" if w else "combines"))


if __name__ == "__main__":
    main()
