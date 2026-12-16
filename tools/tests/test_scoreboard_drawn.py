"""Unit tests for tools/scoreboard_drawn.page_drawn: the join of a page's cut record to its emit notes.

    python3 -m unittest tools.tests.test_scoreboard_drawn -v

Synthetic notes in every form tools/emit_letters.py writes for a copied run (grep `notes.append("copy-`
and `"body-realised:` there), in the order the emitter writes them: per run, the replay note
`<why>:<level>:<text>` first, then at most one outcome. The last test pins the parser to the
emitter's format strings, so a change to the emitter's note formats fails here before it silently
misfiles a run on the board.
"""
import collections
import os
import unittest

from tools import scoreboard_drawn as SD

HERE = os.path.dirname(os.path.abspath(__file__))
EMIT = os.path.join(os.path.dirname(HERE), "emit_letters.py")


def run(text, copied=None, drawn=False, n=2):
    m = {}
    if copied:
        m["copied"] = {"level": copied}
    if drawn:
        m["drawn"] = True
    return {"text": text, "letters": list(range(n)), "model": m}


def page(words):
    """words: {wid: (runs, notes)} -> (classes, checks)"""
    rec = {"words": {w: {"runs": rs} for w, (rs, _) in words.items()}}
    notes = {w: ns for w, (_, ns) in words.items()}
    return SD.page_drawn(rec, notes)


class Adopt11Forms(unittest.TestCase):
    """The six classes adopt11 has (QSVG_COPYBEST off): the replay note plus raster / nochords /
    unrealised outcomes, stale copies, copies with no note, his cuts, model runs, 1-letter runs."""

    def test_exact_raster_nochords_unrealised(self):
        d, chk = page({"w": ([run("لا", "text"), run("كم", "text"), run("به", "joint"), run("قبل", "joint", n=3)],
                             ["copy-applied:text:لا",
                              "copy-applied:text:كم", "copy-realised:raster:كم",
                              "copy-applied:joint:به", "copy-realised:raster-nochords:به",
                              "copy-applied:joint:قبل", "copy-unrealised:قبل"])})
        self.assertEqual(d[("w", 0)], SD.EXACT)
        self.assertEqual(d[("w", 1)], SD.RASTER)
        self.assertEqual(d[("w", 2)], SD.NOCHORDS)
        self.assertEqual(d[("w", 3)], SD.UNREAL)
        self.assertEqual(chk["replay:copy-applied"], 4)
        self.assertEqual(chk["copy level:text"], 2)
        self.assertEqual(chk["copy level:joint"], 2)
        self.assertNotIn("outcome note with no copy", chk)
        self.assertNotIn("copied run with no replay note", chk)

    def test_stale_unapplied_missing(self):
        d, chk = page({"w": ([run("نز", "skeleton"), run("فى", "text"), run("هم", "text")],
                             ["copy-stale:skeleton:نز", "copy-unapplied:text:فى"])})
        self.assertEqual(d[("w", 0)], SD.UNAPPLIED)
        self.assertEqual(d[("w", 1)], SD.UNAPPLIED)
        self.assertEqual(d[("w", 2)], SD.UNAPPLIED)
        self.assertEqual(chk["copied run with no replay note"], 1)
        self.assertEqual(chk["replay:copy-stale"], 1)
        self.assertEqual(chk["replay:copy-unapplied"], 1)

    def test_joint_partial(self):
        d, _ = page({"w": ([run("فى", "joint-partial"), run("لا", "joint-partial"), run("به", "joint-partial")],
                           ["copy-applied:joint-partial:فى",
                            "copy-applied:joint-partial:لا", "copy-realised:raster:لا",
                            "copy-applied:joint-partial:به", "copy-unrealised:به"])})
        self.assertEqual(d[("w", 0)], SD.PARTIAL)
        self.assertEqual(d[("w", 1)], SD.PARTIAL, "a realised joint-partial copy stays joint-partial")
        self.assertEqual(d[("w", 2)], SD.UNREAL, "an unrealised joint-partial copy is model ink")

    def test_his_model_and_one_letter(self):
        d, chk = page({"w": ([run("يد", drawn=True), run("هم"), run("ب", n=1), run("لا", "text", drawn=True)],
                             ["copy-applied:text:لا"])})
        self.assertEqual(d[("w", 0)], SD.HIS)
        self.assertEqual(d[("w", 1)], SD.MODEL)
        self.assertNotIn(("w", 2), d, "1-letter runs are not multi-letter runs")
        self.assertEqual(d[("w", 3)], SD.HIS, "his drawing outranks a copy on the same run")
        # the replay note of a drawn+copied run has no copied run to match (drawn wins in the emitter too)
        self.assertEqual(chk["replay note with no copied run"], 1)

    def test_outcome_with_no_copy(self):
        d, chk = page({"w": ([run("هم")], ["copy-realised:raster:هم", "copy-unrealised:هم"])})
        self.assertEqual(d[("w", 0)], SD.MODEL)
        self.assertEqual(chk["outcome note with no copy"], 2)


class CopyBestForms(unittest.TestCase):
    """QSVG_COPYBEST (tools/emit_letters.py `_realise_copy`): `copy-realised:best-<how>:<run>:<min iou>:<text>`
    ships the best attempt; `copy-unrealised->model:<run>:<best|none>:<text>` replaces the run's
    withdrawn `copy-applied` note and means the model drew it."""

    def test_best_each_how(self):
        d, chk = page({"w": ([run("لا", "text"), run("كم", "joint"), run("به", "skeleton")],
                             ["copy-applied:text:لا", "copy-realised:best-exact:0:0.912:لا",
                              "copy-applied:joint:كم", "copy-realised:best-raster:1:0.850:كم",
                              "copy-applied:skeleton:به", "copy-realised:best-raster-nochords:2:0.999:به"])})
        self.assertEqual(d[("w", 0)], "copy realised:best-exact")
        self.assertEqual(d[("w", 1)], "copy realised:best-raster")
        self.assertEqual(d[("w", 2)], "copy realised:best-raster-nochords")
        for k in range(3):
            self.assertEqual(SD.ink_of(d[("w", k)]), "copy")
        self.assertNotIn("run index differs from the order match", chk)

    def test_below_bar_is_model_ink(self):
        d, chk = page({"w": ([run("لا", "text"), run("كم", "joint")],
                             ["copy-unrealised->model:0:0.700:لا", "copy-unrealised->model:1:none:كم"])})
        self.assertEqual(d[("w", 0)], SD.UNREAL_BAR)
        self.assertEqual(d[("w", 1)], SD.UNREAL_BAR)
        self.assertEqual(SD.ink_of(SD.UNREAL_BAR), "model")
        self.assertEqual(chk["replay:copy-unrealised->model"], 2)
        self.assertNotIn("copied run with no replay note", chk)
        self.assertNotIn("run index differs from the order match", chk)

    def test_repeated_text_in_run_order(self):
        # two copies of the same text: the first ships best-raster, the second falls below the bar
        d, chk = page({"w": ([run("لا", "text"), run("لا", "text")],
                             ["copy-applied:text:لا", "copy-realised:best-raster:0:0.900:لا",
                              "copy-unrealised->model:1:0.700:لا"])})
        self.assertEqual(d[("w", 0)], "copy realised:best-raster")
        self.assertEqual(d[("w", 1)], SD.UNREAL_BAR)
        self.assertNotIn("run index differs from the order match", chk)
        # the other way round: the first falls below the bar, the second is exact (no outcome note)
        d, chk = page({"w": ([run("لا", "text"), run("لا", "text")],
                             ["copy-unrealised->model:0:none:لا", "copy-applied:text:لا"])})
        self.assertEqual(d[("w", 0)], SD.UNREAL_BAR)
        self.assertEqual(d[("w", 1)], SD.EXACT)
        self.assertNotIn("run index differs from the order match", chk)

    def test_run_index_is_checked_not_used(self):
        d, chk = page({"w": ([run("لا", "text"), run("كم", "text")],
                             ["copy-applied:text:لا", "copy-realised:best-exact:7:0.900:لا",
                              "copy-unrealised->model:9:0.500:كم"])})
        self.assertEqual(d[("w", 0)], "copy realised:best-exact")
        self.assertEqual(d[("w", 1)], SD.UNREAL_BAR)
        self.assertEqual(chk["run index differs from the order match"], 2)

    def test_last_outcome_stands_and_new_how(self):
        d, _ = page({"w": ([run("لله", "text", n=3)],
                           ["copy-applied:text:لله", "copy-unrealised:لله", "copy-realised:newhow:لله"])})
        self.assertEqual(d[("w", 0)], "copy realised:newhow")
        self.assertEqual(SD.ink_of("copy realised:newhow"), "copy")


class BodyRealised(unittest.TestCase):
    """`_realise_by_body` (QSVG_BODYREAL on an anchor-forced run, QSVG_BODYREAL2 on any multi-body run
    with a stated ownership) draws the run from the copy's labels body by body and leaves only
    `body-realised:<text>:<home>`: no replay note. That ink is the copy's, not the model's."""

    def test_copy_realised_by_body(self):
        d, chk = page({"w": ([run("ننجيك", "joint", n=5)], ["body-realised:ننجيك:00011"])})
        self.assertEqual(d[("w", 0)], "copy realised:body")
        self.assertEqual(SD.ink_of(d[("w", 0)]), "copy")
        self.assertNotIn("copied run with no replay note", chk)

    def test_his_run_by_body_stays_his(self):
        d, chk = page({"w": ([run("لربه", drawn=True, n=4), run("كم", "text")],
                             ["body-realised:لربه:0011", "copy-applied:text:كم"])})
        self.assertEqual(d[("w", 0)], SD.HIS)
        self.assertEqual(d[("w", 1)], SD.EXACT)

    def test_body_unrealised_is_not_an_outcome(self):
        d, chk = page({"w": ([run("لربه", "joint", n=4)],
                             ["body-unrealised:لربه:e21:0.62", "copy-applied:joint:لربه"])})
        self.assertEqual(d[("w", 0)], SD.EXACT)


class Totals(unittest.TestCase):
    def test_ink_totals_and_realisation(self):
        c = collections.Counter({SD.HIS: 2, SD.EXACT: 5, SD.RASTER: 1, SD.NOCHORDS: 1, SD.PARTIAL: 1,
                                 SD.UNREAL: 3, SD.UNREAL_BAR: 2, SD.UNAPPLIED: 1, SD.MODEL: 4,
                                 "copy realised:best-raster": 2, "copy realised:body": 1})
        t = SD.ink_totals(c)
        self.assertEqual((t["his"], t["copy"], t["model"]), (2, 11, 10))
        r = SD.realisation(c)
        self.assertEqual(r["recorded"], sum(c.values()) - c[SD.HIS] - c[SD.MODEL])
        self.assertEqual(list(r["other"]), ["copy realised:best-raster", "copy realised:body", SD.UNREAL_BAR],
                         "copy ink first, then the model classes")
        self.assertEqual(r["unrealised"], 3)
        self.assertEqual(r["not applied"], 1)


class EmitterFormats(unittest.TestCase):
    """The parser's assumptions, pinned to the emitter's own source."""

    def test_formats_in_emit_letters(self):
        with open(EMIT, encoding="utf-8") as f:
            src = f.read()
        for s in ('"%s:%s:%s" % (_why or "copy-applied", copied.get("level"), text)',
                  '"copy-realised:%s:%s" % (how, text)',
                  '"copy-realised:best-%s:%s:%.3f:%s" % (best[1], ri, best[0], text)',
                  '"copy-unrealised->model:%s:%s:%s"',
                  '"copy-unrealised:%s" % text',
                  '"body-realised:%s:%s" % (lig["text"], "".join(str(home[k]) for k in range(n)))',
                  'notes[j].startswith("copy-applied:") and notes[j].endswith(":" + text)'):
            self.assertIn(s, src, "tools/emit_letters.py no longer writes %s; update scoreboard_drawn.page_drawn" % s)


if __name__ == "__main__":
    unittest.main()
