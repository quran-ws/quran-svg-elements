"""python3 -m unittest scripts/test_recut_letters.py"""
import gzip, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recut_letters as R

PAGE = ('<svg><g class="word" data-word-key="1:1:1">'
        '<g class="letter" data-index="0"><path data-kind="body" d="A" data-cut="1"/>'
        '<path data-kind="body" d="B" data-cut="1"/><path data-kind="mark" d="M"/></g>'
        '<g class="letter" data-index="1"><path data-kind="body" d="C" data-cut="1"/></g></g></svg>')


class Recut(unittest.TestCase):
    changes = [("1:1:1", 0, R.digest(["A", "B"]), ["AB"]), ("1:1:1", 1, R.digest(["C"]), ["D"])]

    def test_only_the_listed_outlines_change(self):
        page, changed = R.recut_page(PAGE, self.changes, "p")
        self.assertEqual(changed, 2)
        self.assertEqual(page, PAGE.replace('d="A"', 'd="AB"').replace(
            '<path data-kind="body" d="B" data-cut="1"/>', "").replace('d="C"', 'd="D"'))
        self.assertEqual(R.recut_page(page, self.changes, "p"), (page, 0))

    def test_another_outline_stops_the_run(self):
        with self.assertRaises(SystemExit):
            R.recut_page(PAGE.replace('d="C"', 'd="E"'), self.changes, "p")

    def test_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.tsv.gz"
            path.write_bytes(gzip.compress(b"page\tword_key\tletter\told\tpaths\n3\t1:1:1\t0\tff\tA|B\n"))
            self.assertEqual(R.read(path), {3: [("1:1:1", 0, "ff", ["A", "B"])]})


if __name__ == "__main__":
    unittest.main()
