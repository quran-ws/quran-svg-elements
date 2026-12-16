"""The dotless skeleton of a run: which letters are drawn with the SAME body.

    from tools import letter_skeleton as SK
    SK.skel_key("بنا")      # ('BI', 'BM', 'AF')

Dots are separate marks in this pipeline (`kind="mark"`), so the body ink of بنا, نيا and نبا is
one drawing: a tooth, a tooth, a final alef. A hand cut of one of them carries to the others
(`family_copy`, level "skeleton"), and a joint between two classes carries between runs of
different letters (`family_copy`, level "joint").

`refdb._SAME_RASM` and `letters_lib._SAME` fold spelling variants of ONE letter (ى/ي, ة/ه, hamza
carriers); they do not say which letters differ only by their dots. This module is the one place
that does, with the reason for every class. Moved here from `exp_skeleton_copy.py` (2026-10-05),
where it was measured: same skeleton, different text, fit p90 <= 0.25u, 0 wrong of 198 letters.

Letters arrive as `letters_of` writes them: hamza carriers already reduced to their seat
(أ إ آ ٱ -> ا, ؤ -> و, ئ -> ي), because the hamza, madda or wasla is a mark.
"""
from tools import letters_lib as L

# Initial and medial forms. One class = one BODY drawing; the dots are never part of the run.
IM_CLASSES = (
    ("بتثنيى", "B",  "initial/medial: one tooth; the five differ only by dots (ى is dual-joining "
                     "and drawn dotless; medial ى is the same tooth)"),
    ("جحخ", "H",     "the same hooked body; dots only"),
    ("سش", "S",      "the same three-tooth body; dots only"),
    ("صض", "C",      "the same loop body; dots only"),
    ("طظ", "T",      "the same loop-and-stem body; dots only"),
    ("عغ", "E",      "the same head; dots only"),
    ("فق", "F",      "initial/medial: the same loop on the line; ف one dot, ق two"),
    ("ك", "K", "no dotless twin"), ("ل", "L", "no dotless twin"), ("م", "M", "no dotless twin"),
    ("هة", "O",      "ة is ه with two dots; it is only ever final"),
    ("ا", "A",       "alef (its hamza/madda/wasla is a mark)"),
    ("دذ", "D",      "dots only"), ("رز", "R", "dots only"), ("و", "W", "ؤ already folded to و"),
    ("ء", "Q",       "bare hamza drawn on the line"),
)
# Final and isolated forms differ where the tail differs, not only the dots.
FX_OVERRIDES = (
    ("بتث", "B",     "final/isolated: the flat bowl; dots only"),
    ("ن", "N",       "final/isolated ن is a deep round bowl, NOT the flat bowl of ب"),
    ("يى", "Y",      "final ي is drawn dotless in this print (letters_lib), the same tail as ى"),
    ("ف", "F",       "final ف: flat tail"),
    ("ق", "Qf",      "final ق: deep round bowl, NOT ف's flat tail"),
)
SKELETON_IM = {ch: c for g, c, _ in IM_CLASSES for ch in g}
SKELETON_FX = dict(SKELETON_IM)
SKELETON_FX.update({ch: c for g, c, _ in FX_OVERRIDES for ch in g})
# ء does not join either side (font probe, `letters_lib.joining`); NONJOIN is the pipeline's table
NONJOIN = set(L.NONJOIN) | {"ء"}


def forms(text):
    """Positional form of each letter of one run: I(nitial) M(edial) F(inal) X (isolated)."""
    n, out = len(text), []
    for i, ch in enumerate(text):
        p = i > 0 and text[i - 1] not in NONJOIN
        q = i < n - 1 and ch not in NONJOIN
        out.append("XIFM"[int(p) * 2 + int(q)])
    return out


def skel_letters(text):
    """[(class+form)…] for one run text, e.g. بنا -> ['BI', 'BM', 'AF']. KeyError on a letter
    no class names."""
    return ["%s%s" % ((SKELETON_IM if f in "IM" else SKELETON_FX)[ch], f)
            for ch, f in zip(text, forms(text))]


def skel_key(text):
    return tuple(skel_letters(text))


def skel_key_or_none(text):
    try:
        return skel_key(text)
    except KeyError:
        return None


def joint_contexts(text):
    """[(class+form of letter k, of letter k+1) for each joint k], or None."""
    try:
        s = skel_letters(text)
    except KeyError:
        return None
    return [(s[k], s[k + 1]) for k in range(len(s) - 1)]
