"""Tests of redraw.py: python3 scripts/test_redraw.py"""
import gzip, tempfile, unittest
from pathlib import Path

import redraw

PAGE = '<svg><g transform="a" class="m"><path d="M0 0z"/></g><path d="M1 1z" data-mark="small_waw"/></svg>'
WAW, NEW = '<path d="M1 1z" data-mark="small_waw"/>', '<path d="M2 2z" data-mark="small_waw"/>'


class Redraw(unittest.TestCase):
    def page(self, rows, svg=PAGE):
        return redraw.redraw_page(svg, {redraw.key(a): b for a, b in rows}, "p")

    def test_only_the_element_changes(self):
        self.assertEqual(self.page([(WAW, NEW)]), (PAGE.replace("M1 1z", "M2 2z"), 1))

    def test_an_element_drawn_again_already_stays(self):
        page, _ = self.page([(WAW, NEW)])
        self.assertEqual(self.page([(WAW, NEW)], page), (page, 0))

    def test_an_element_that_is_not_there_stops(self):
        with self.assertRaisesRegex(SystemExit, "0 times"):
            self.page([(WAW.replace("M1", "M9"), NEW)])

    def test_an_element_that_is_there_twice_stops(self):
        for more in (WAW, NEW):
            with self.assertRaisesRegex(SystemExit, "2 times"):
                self.page([(WAW, NEW)], PAGE + more)

    def test_a_change_of_anything_but_the_drawing_stops(self):
        for bad in (NEW.replace("small_waw", "small_yeh"), NEW + "<g>", NEW.replace(" d=", " id=\"x\" d="),
                    NEW.replace(" d=", " transform=\"a\" d="), NEW.replace(' d="M2 2z"', ""), NEW.replace("M2 2z", "")):
            with self.assertRaisesRegex(SystemExit, "more than the drawing"):
                self.page([(WAW, bad)])

    def test_the_level_and_the_pages(self):
        ring = '<g transform="a" class="m">'
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.tsv.gz"
            path.write_bytes(gzip.compress(("page\tlevel\twas\telement\n"
                f"1\tboth\t{redraw.key(WAW)}\t{NEW}\n1\tletters\t{redraw.key(ring)}\t{ring.replace('a', 'b', 1)}\n").encode()))
            self.assertEqual({k: len(v) for k, v in redraw.read(path, "words").items()}, {1: 1})
            self.assertEqual({k: len(v) for k, v in redraw.read(path, "letters").items()}, {1: 2})
            path.write_bytes(gzip.compress(("page\tlevel\twas\telement\n"
                f"1\twords\t{redraw.key(WAW)}\t{NEW}\n").encode()))
            self.assertEqual((redraw.read(path, "letters"), len(redraw.read(path, "words"))), ({}, 1))
            with self.assertRaisesRegex(SystemExit, "is not in the bundle"):
                redraw.redraw({}, path, "words")
            files = {"pages/001.svg": PAGE.encode()}
            self.assertEqual(redraw.redraw(files, path, "words"), (1, 1))
            self.assertEqual(files["pages/001.svg"].decode(), PAGE.replace("M1 1z", "M2 2z"))


if __name__ == "__main__":
    unittest.main()
