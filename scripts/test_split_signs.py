#!/usr/bin/env python3
"""python3 scripts/test_split_signs.py

Small pages with made-up words: the words of the Quran are tested on the archives, by verify_split.py.
"""
import collections, tempfile, unittest
from pathlib import Path

import restamp_bundle, split_signs, verify_split

LINE = {"kind": "sajdah_line", "side": "after", "sign": "\u06e4"}
SAJDAH = {"kind": "sajdah", "side": "after", "sign": "\u06e9"}
WAQF = {"kind": "waqf", "side": "after", "sign": "\u06da"}
DIVISION = {"kind": "division", "side": "before", "sign": "\u06de"}


def group(key, inside=""):
    return f'<g class="word" data-word-key="{key}" data-w="7" data-rasm-uthmani="x">{inside}</g>'


def path(mark, more=""):
    return f'<path{more} data-kind="mark" data-mark="{mark}" d="{mark}"/>'


def convert(svg, words, prefix=None):
    prefix = prefix or dict.fromkeys(words, 0)
    return split_signs.svg_page(svg, prefix, words, split_signs.sign_links(svg, prefix, words))


class OneLineOverSeveralWords(unittest.TestCase):
    svg = "<g>" + group("1:1:1") + group("1:1:2") + group("1:1:3") + "</g>" + path("sajdah_line") + path("sajdah_mark")
    words = {"1:1:1": ("ab", [LINE]), "1:1:2": ("cd", [LINE]), "1:1:3": ("ef", [LINE, SAJDAH])}

    def test_the_line_names_every_word_with_one_number(self):
        out = convert(self.svg, self.words)
        self.assertIn('<path data-sign="0" data-sign-word="1:1:1 1:1:2 1:1:3" data-kind="mark" data-mark="sajdah_line"', out)
        self.assertIn('<path data-sign="1" data-sign-word="1:1:3" data-kind="mark" data-mark="sajdah_mark"', out)

    def test_the_number_is_right_in_every_word(self):
        records = {k: {"signs": s} for k, (_, s) in self.words.items()}
        tag = '<path data-sign="0" data-sign-word="1:1:1 1:1:2 1:1:3" data-mark="sajdah_line"/>'
        self.assertEqual([ok for *_, ok in verify_split.check_signs(tag, None, records)], [True] * 3)
        records["1:1:2"]["signs"] = [WAQF, LINE]
        self.assertEqual([ok for *_, ok in verify_split.check_signs(tag, None, records)], [True, False, True])

    def test_a_line_whose_number_differs_between_words_stops(self):
        with self.assertRaises(SystemExit):
            convert(self.svg, {**self.words, "1:1:2": ("cd", [WAQF, LINE])})


class Offsets(unittest.TestCase):
    def test_a_rosette_in_the_word_moves_the_offsets(self):
        svg = group("1:1:1", path("hizb", ' data-at="0"') + '<g class="letter" data-text="a" data-at="2">'
                    + path("dot", ' data-at="2 3"') + "</g>" + path("waqf_x", ' data-at="4"'))
        out = convert(svg, {"1:1:1": ("ab", [DIVISION, WAQF])}, {"1:1:1": 2})
        self.assertIn('data-word-key="1:1:1" data-text="ab">', out)
        self.assertIn('<path data-sign="0" data-kind="mark" data-mark="hizb"', out)
        self.assertIn('<g class="letter" data-text="a" data-at="0"><path data-at="0 1"', out)
        self.assertIn('<path data-sign="1" data-kind="mark" data-mark="waqf_x"', out)

    def test_a_sign_without_a_drawing_stops(self):
        with self.assertRaises(SystemExit):
            convert(group("1:1:1"), {"1:1:1": ("ab", [WAQF])})


class Index(unittest.TestCase):
    def page(self, qpc, rasm):
        word = {"word_key": "1:1:1", "line": 1, "box": None, "search": "ab", "qpc": qpc, "rasm_uthmani": rasm, "w": 1}
        return split_signs.dump({"words": [word]})

    def test_the_fields(self):
        out = split_signs.index_page(self.page("ab\u06e4\u06e9", "AB\u06e9"), {"1:1:1": ("ab", [LINE, SAJDAH])})
        self.assertEqual(split_signs.json.loads(out)["words"], [
            {"word_key": "1:1:1", "line": 1, "box": None, "text": "ab", "text_standard": "AB", "search": "ab",
             "signs": [LINE, SAJDAH]}])

    def test_a_text_that_is_not_that_of_quran_text_stops(self):
        with self.assertRaises(SystemExit):
            split_signs.index_page(self.page("ab\u06e9", "AB\u06e9"), {"1:1:1": ("ab", [LINE, SAJDAH])})


class CorrectionsOfASplitArchive(unittest.TestCase):
    """restamp_bundle.py on an archive of 5.0.0: the corrections are in it, and nothing may change."""

    def correct(self, signs):
        page = {"schema_version": "3.0.0", "words": [{"word_key": "1:1:1", "text": "ab", "signs": signs}]}
        files = {"index/by-page/001.json": restamp_bundle.dump(page)}
        before = dict(files)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "corrections.tsv")
            path.write_text("word_key\tfield\tnow\twanted\n1:1:1\tqpc\tab\tab\u06e4\u06e9\n", encoding="utf-8")
            changed = restamp_bundle.correct(files, path)
        self.assertEqual((changed, files), (0, before))

    def test_a_correction_that_is_there_changes_nothing(self):
        self.correct([LINE, SAJDAH])

    def test_a_correction_that_is_not_there_stops(self):
        with self.assertRaises(SystemExit):
            self.correct([LINE])


if __name__ == "__main__":
    unittest.main()
