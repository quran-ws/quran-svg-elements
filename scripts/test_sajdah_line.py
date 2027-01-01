"""Tests of sajdah_line.py: python3 scripts/test_sajdah_line.py"""
import json, unittest

import sajdah_line as S

RECORD = [("001", "5:2:1"), ("001", "5:2:2"), ("001", "5:2:3")]


def bundle(keys="5:2:1 5:2:2", signs=("5:2:1", "5:2:2")):
    words = [{"word_key": f"5:2:{i}", **({"signs": [dict(S.SIGN)]} if f"5:2:{i}" in signs else {})} for i in (1, 2, 3, 4)]
    return {"pages/001.svg": f'<svg><path data-sign="0" data-sign-word="{keys}" data-mark="sajdah_line" d="M1 2"/></svg>'.encode(),
            "index/by-page/001.json": (json.dumps({"words": words}) + "\n").encode()}


class SajdahLine(unittest.TestCase):
    def test_a_word_left_out_is_named(self):
        files = bundle()
        self.assertEqual(len(S.problems(files, RECORD)), 2)
        self.assertEqual(S.name_words(files, RECORD), 1)
        self.assertEqual(S.problems(files, RECORD), [])
        self.assertEqual(files["pages/001.svg"], bundle("5:2:1 5:2:2 5:2:3")["pages/001.svg"])
        self.assertEqual(S.name_words(files, RECORD), 0)

    def test_a_word_before_the_others_comes_first(self):
        files = bundle("5:2:2 5:2:3", ("5:2:2", "5:2:3"))
        S.name_words(files, RECORD)
        self.assertEqual(S.problems(files, RECORD), [])

    def test_faults_are_found(self):
        all3 = ("5:2:1", "5:2:2", "5:2:3")
        good = " ".join(all3)
        self.assertEqual(S.problems(bundle(good, all3), RECORD), [])
        for keys, signs in ((good, all3[:2]), (good + " 5:2:4", all3 + ("5:2:4",)), ("5:2:1 5:2:2", all3),
                            ("5:2:2 5:2:1 5:2:3", all3), (good + " 5:2:3", all3)):
            self.assertTrue(S.problems(bundle(keys, signs), RECORD), (keys, signs))

    def test_what_cannot_be_told_stops(self):
        with self.assertRaisesRegex(SystemExit, "is not on page"):
            S.name_words(bundle(), [("001", "5:3:1")])
        with self.assertRaisesRegex(SystemExit, "cannot tell"):
            S.name_words(bundle("6:1:1"), RECORD)


if __name__ == "__main__":
    unittest.main()
