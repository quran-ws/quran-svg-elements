#!/usr/bin/env python3
"""Every KFGQPC word text SHAPED into glyphs, cached as data.

    python3 tools/build_glyph_map.py              # -> .cache/glyph_map.json

"our goal is simply to map the KFGQPC Word text to the SVG, so every glyph or text element is
linked to its exact visual shape", and "you need to match KFGQPC character-for-character"
(Abdullah, 2026-09-14). That needs an answer to a question the pipeline had been answering by
hand: given a word's KFGQPC spelling, which characters are GLYPHS standing on the line, which
are marks riding on them, and which pairs the script draws as one shape.

The hand-built table in `letters_lib` answers it with cases -- a set of hamza carriers, a set
of non-joiners, a HARAKA dict, a tatweel skipped outright despite being drawn. Every case was
added after something went wrong, and the table cannot cover what nobody has hit yet.

The font answers it exactly, and it is the Printing Complex's own font for this text. Shaping
runs the script's real rules: which characters merge into a ligature, which combine, and how
wide each result is. Three things fall out of it that the table gets wrong:

  * The raw cmap advance is NOT the answer, and reading it that way is how this started. The
    sukun circle U+06DF measures 1,442 units in `hmtx` -- two thirds of an em, wider than a
    waw -- because that is the width of the isolated glyph nobody ever draws. SHAPED in a
    word, it advances 0, because GSUB has already swapped it for the mark form. Every waqf
    sign is the same. So the authority is the shaped advance, not the table of raw ones, and
    `.cache/glyph_widths.json` is a prior where this is a measurement.
  * The dagger alef advances 0. It is drawn -- it is a visible stroke of ink -- but it does
    not stand on the line, it rides on the glyph before it. Ink and advance are different
    questions and only the second one is what "glyph" means here.
  * A lam followed by an alef is ONE glyph. In ٱلۡأٓخِرِ the shaper merges characters 1-4 into
    a single 1,235-unit lam-alef, which is why the uthmani-keyed decomposition counts six
    letters there and the KFGQPC text has five.

Cached rather than shaped live because the font is private (`publish.deny`) and the public
pipeline needs the mapping as data. 21,497 distinct word texts, shaped once.

Format: {"upem", "font", "words": {text: [[cluster, advance, glyph name]...]}}. A glyph's
cluster is the index of the FIRST character it covers; it covers up to the next cluster.
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

FONT = os.path.join(L.ROOT, "tools", "review-platform", "assets", "UthmanicHafs_V22.ttf")
OUT = os.path.join(L.ROOT, ".cache", "glyph_map.json")


def texts():
    """Every KFGQPC word text in the mushaf, from the word source and from the build."""
    out = set()
    for path in sorted(glob.glob(os.path.join(L.ROOT, ".cache", "words-qpc", "page-*.json"))):
        d = json.load(open(path, encoding="utf-8"))
        for v in (d.get("verses") or []):
            for w in v.get("words", []):
                t = w.get("qpc_uthmani_hafs")
                if t:
                    out.add(t)
    # and whatever the emitted words actually carry, so the map covers what is consumed
    import re
    for path in sorted(glob.glob(os.path.join(L.WORDS_SVG, "*.svg"))):
        out.update(re.findall(r'data-qpc="([^"]*)"', open(path, encoding="utf-8").read()))
    out.discard("")
    return sorted(out)


def shaper():
    """(shape, gids, upem) — shape(text) -> [(cluster, advance, glyph name)…] in visual order."""
    import uharfbuzz as hb
    if not os.path.exists(FONT):
        sys.exit("font not found: %s (it is private -- see publish.deny)" % FONT)
    face = hb.Face(open(FONT, "rb").read())
    font = hb.Font(face)

    def shape(text):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        # MONOTONE_CHARACTERS keeps one cluster per character except where glyphs genuinely
        # merge, which is exactly the signal wanted: a merged cluster IS a ligature.
        buf.cluster_level = hb.BufferClusterLevel.MONOTONE_CHARACTERS
        hb.shape(font, buf)
        return [(i.cluster, p.x_advance, font.glyph_to_string(i.codepoint))
                for i, p in zip(buf.glyph_infos, buf.glyph_positions)]

    def gids(text):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        buf.cluster_level = hb.BufferClusterLevel.MONOTONE_CHARACTERS
        hb.shape(font, buf)
        return [(i.cluster, i.codepoint) for i in buf.glyph_infos]

    return shape, gids, face.upem


def joining(gids, chars):
    """{character: [joins to the next, joins to the previous]} — asked of the font.

    Which letters connect is the other half of "what does the script draw", and the pipeline
    has it as a hand-kept string of thirteen non-joiners. The font can be asked instead, and
    the question is exact: shape the character alone, then with a joining letter after it and
    before it, and see whether it changes form. A dual-joining letter takes four shapes, a
    right-joining one two, a non-joining one always the same.

    It disagrees with the table in two places and is right in both. A bare ء is NOT in the
    table's non-joiner set -- `letters_of` never needed it there, because it filed a bare
    hamza as a mark -- so reading the table straight joins ءَامَنَ's hamza to its alef and
    predicts two runs where the ink draws three: 241 words, every one of them ءَا or شَيۡء.
    And ى is dual-joining, which the table denies; word-final it makes no difference, which
    is the only place this text writes it.
    """
    out = {}
    for ch in chars:
        iso = [g for _c, g in gids(ch)]
        nxt = [g for c, g in gids(ch + "\u0628") if c == 0]
        prv = [g for c, g in gids("\u0628" + ch) if c == 1]
        # an empty probe means the two merged into one glyph -- the strongest join there is
        out[ch] = [not nxt or nxt != iso, not prv or prv != iso]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    shape, gids, upem = shaper()
    all_texts = texts()
    words = {}
    for t in all_texts:
        words[t] = [[c, adv, name] for c, adv, name in shape(t)]
    # every character that ever stands on the line, so the joining table covers what is used
    body = sorted({t[c] for t, gs in words.items()
                   for c in {g[0] for g in gs} if t[c] != " "
                   and sum(a for cc, a, _n in gs if cc == c) > 0})
    json.dump({"upem": upem, "font": os.path.basename(FONT), "words": words,
               "joining": joining(gids, body)},
              open(a.out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    chars = sum(len(t) for t in all_texts)
    glyphs = sum(len(v) for v in words.values())
    body = sum(1 for v in words.values() for g in v if g[1] > 0)
    lig = sum(1 for t, v in words.items()
              if len(set(g[0] for g in v)) < len(t.replace(" ", "")))
    print("%s: %s word texts, %s characters -> %s glyphs (%s standing on the line)"
          % (a.out, "{:,}".format(len(words)), "{:,}".format(chars),
             "{:,}".format(glyphs), "{:,}".format(body)))
    print("word texts where the shaper merges characters into one glyph: %s"
          % "{:,}".format(lig))


if __name__ == "__main__":
    main()
