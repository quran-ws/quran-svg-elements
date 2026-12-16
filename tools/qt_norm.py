"""quran-text (the KFGQPC UthmanicHafs v3 release, its own code points) -> the conventions
assign_words' tables are built around.

quran-text keeps the release unnormalised: every mark stands after the letter or the tatweel seat
it belongs to, in the order the release writes it. So nothing about ownership or order is
recovered here; these are code-point conventions only, each one counted over the 77,432 words
(qt/probe2.py, 2026-11-19). After this, and with assign_words._dk_norm applied to both sides,
the result is the same STRING as the DigitalKhatt budget text on every word but two, and both
are words the v3 font draws with a glyph of its own: 17:7:12, whose glyph shows a small waw and
a maddah that no code point writes, and 2:72:4, where the release writes the hamza as the
letter U+0621 and the glyph seats it over the dagger alif as DigitalKhatt's mark U+0654 does.
Those words take their budget from DigitalKhatt (assign_words._dktext).

One rule is not encoding alone: at 14 words the release writes the hamza BELOW its ya or waw
(U+0655) and DigitalKhatt above (U+0654). Both compose to the same letter here, as _dk_norm
does on the other side, so the hamza count is unchanged and the side is not recorded."""
import re
_M = '\u064b-\u065f\u0670\u06d6-\u06ed\u08f0-\u08f3'
_CL = re.compile('[^%s][%s]*' % (_M, _M))
SUKUN, MADDA, HAMZA, TATWEEL, FATHA = '\u0652', '\u0653', '\u0654', '\u0640', '\u064e'
_COMPOSE = {'\u064a': '\u0626', '\u0649': '\u0626', '\u0648': '\u0624'}


def text(t):
    # sukun is U+06E1 and the silent circle U+0652 in the release; U+0652 and U+06DF in the tables
    t = t.replace(SUKUN, '\x00').replace('\u06e1', SUKUN).replace('\x00', '\u06df')
    # hamza + alif, written U+0623 U+0653 (277 words): the hamza on a seat, then the alif
    t = t.replace('\u0623' + MADDA, TATWEEL + HAMZA + FATHA + '\u0627')
    out = []
    for cl in _CL.findall(t):
        base, ms = cl[0], cl[1:]
        if base == TATWEEL and not ms:
            continue                    # a kashida that seats nothing is typography (2:97:5)
        for hz in ('\u0655', HAMZA):     # hamza written as a mark on its seat letter (15 words)
            if hz in ms and base in _COMPOSE:
                base, ms = _COMPOSE[base], ms.replace(hz, '', 1)
        out.append(base + ms)
    return ''.join(out)


def load(h):
    """quran-text's mushaf file -> ([{w, t, marks:[{kind, side, sign}]}], [{sura, n, words}]).

    The file is columnar: `words` is the release's own code points, one string per position, with
    the signs (waqf, the sajdah line, the hizb rosette) in `marks` as [position, type] and the
    numbers derived from `numbering`."""
    if h["words"] and isinstance(h["words"][0], dict):
        raise SystemExit("qt_norm: this is the 2026-09-01 quran-text file, which had dropped the "
                         "tatweel seats; read data/mushaf/hafs.json from the current release")
    num = h["numbering"]
    miss = set(num["missing"])
    joined = {d["position"]: d["numbers"] for d in num["written_joined"]}
    ws, k = [], 1
    for i, t in enumerate(h["words"]):
        while k in miss:
            k += 1
        if i in joined:
            w, k = joined[i][0], joined[i][-1] + 1
        else:
            w, k = k, k + 1
        ws.append({"w": w, "t": t, "marks": []})
    for pos, ty in h["marks"]:
        ws[pos]["marks"].append(h["mark_types"][ty])
    ayat, starts = [], h["ayah_starts"] + [len(ws)]
    for su in h["surahs"]:
        for n in range(su["ayah_count"]):
            j = su["first_ayah"] + n
            ayat.append({"sura": su["number"], "n": n + 1,
                         "words": [ws[starts[j]]["w"], ws[starts[j + 1] - 1]["w"]]})
    return ws, ayat


def _attach(t, w, skip=()):
    for m in w.get("marks", []):
        if m["kind"] in skip:
            continue
        t = (m["sign"] + t) if m["side"] == "before" else (t + m["sign"])
    return t


def raw(w):
    """The word exactly as quran-text has it, its own signs joined back on."""
    return _attach(w['t'], w)


def logic(w):
    """raw() for the passes that read the KFGQPC-encoded string (`qpc`), with two changes.

    The sajdah line is left out, as in word(). And hamza + alif, which the release writes
    U+0623 U+0653, is rewritten with the hamza on a tatweel: the surplus-mark pass counts every
    U+0653 in this string as a maddah to find in the ink, and that one is the alif of the
    hamza, not a maddah drawn over a letter (measured 2026-11-18: left as written it raises 20
    maddah flags). This string is NOT the one the switch-off build passes there: that is the
    cached quran.com KFGQPC text, an older release, which differs from this one in encoding on
    about 6,900 words (open tanween code points on 6,633 of them)."""
    t = _attach(w['t'], w, skip=("sajdah_line",))
    return t.replace('\u0623' + MADDA, TATWEEL + FATHA + HAMZA + '\u0627')


def word(w):
    # The sajdah line (U+06E4, quran-text's own mark kind `sajdah_line`) is drawn over the words
    # of a prostration. It spans words, so like the hizb rosette it is page furniture and not one
    # word's mark: it stays in raw(), and is kept out of the text the mark budgets are counted
    # from, where the tables read U+06E4 as a maddah.
    return _attach(text(w['t']), w, skip=("sajdah_line",))
