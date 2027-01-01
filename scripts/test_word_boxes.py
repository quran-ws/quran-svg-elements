"""Tests of word_boxes.py: python3 scripts/test_word_boxes.py"""
import json, unittest

import word_boxes as W


def page(d, moved="translate(10 20) scale(2)"):
    return f'<svg><g transform="{moved}"><g class="word" data-word-key="1:1:1"><path d="{d}"/></g><path d="M-99 -99L99 99"/></g></svg>'


def bundle(box, d="M0 0L5 5"):
    return {"pages/001.svg": page(d).encode(),
            "index/by-page/001.json": (W.json.dumps({"words": [{"box": box, "word_key": "1:1:1"}]},
                                                    sort_keys=True, separators=(",", ":")) + "\n").encode()}


class WordBoxes(unittest.TestCase):
    def extent(self, d, want):
        for a, b in zip(W.extent(d), want):
            self.assertAlmostEqual(a, b, 6)

    def test_lines_and_curves(self):
        self.extent("M1 2h3v4l-5-1z", (-1, 2, 4, 6))
        self.extent("m1 2 3 4z m1 1l9 0", (1, 2, 11, 6))             # a new path starts where the last one started
        self.extent("M0 0C0 10 10 10 10 0", (0, 0, 10, 7.5))         # the curve, not its control points
        self.extent("M0 0c0 10 10 10 10 0s10-10 10 0", (0, -7.5, 20, 7.5))
        self.assertIsNone(W.extent("M5 5"))

    def test_only_the_word_is_measured_and_it_is_moved(self):
        self.assertEqual(W.boxes(page("M0 0L5 5")), {"1:1:1": [10, 20, 20, 30]})
        self.assertEqual(W.boxes(page("M0 0L5 5", "matrix(1 0 0 -1 0 50)")), {"1:1:1": [0, 45, 5, 50]})
        with self.assertRaisesRegex(SystemExit, "not a scale and a move"):
            W.boxes(page("M0 0L5 5", "rotate(3)"))

    def test_a_wrong_box_is_found_and_put_right(self):
        self.assertEqual(W.problems(bundle([10, 20, 20, 30])), [])
        for i in range(4):
            box = [10, 20, 20, 30]
            box[i] += 0.02
            files = bundle(box)
            self.assertEqual(len(W.problems(files)), 1)
            self.assertEqual(W.rebox(files), 1)
            self.assertEqual(json.loads(files["index/by-page/001.json"])["words"][0]["box"], [10, 20, 20, 30])
            self.assertEqual(files["pages/001.svg"], bundle(box)["pages/001.svg"])

    def test_a_box_that_is_not_four_numbers_is_found(self):
        for box in ([10, 20, 20], [], [10, 20, 20, float("nan")], [10, 20, 20, 30, 40], None):
            self.assertEqual(len(W.problems(bundle(box))), 1, box)

    def test_a_word_without_a_drawing_stops(self):
        with self.assertRaisesRegex(SystemExit, "without a drawing"):
            W.rebox(bundle([0, 0, 1, 1], "M5 5"))


if __name__ == "__main__":
    unittest.main()
