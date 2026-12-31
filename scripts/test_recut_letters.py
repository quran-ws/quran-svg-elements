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
            path.write_bytes(gzip.compress(b"page\tword_key\tletter\told\tpaths\n3\t1:1:1\t0\tff\tM0 0h9v9z|M0 0v9h9z\n"))
            self.assertEqual(R.read(path), {3: [("1:1:1", 0, "ff", ["M0 0h9v9z", "M0 0v9h9z"])]})

    def test_a_spur_stops_the_run(self):
        square = "M0 0l10 0 0 10-10 0z"
        self.assertEqual(R.spurs(square), [])
        self.assertEqual(R.spurs("M0 0c3 0 6 1 9 1l0 9c-3 0-6-1-9-1z"), [])
        # out by 3 and back: as lines, as curves that do not close by 0.01, and as curves in three pieces
        for spur in ("l2 2-2-2", "c1 1 1.5 1.5 2 2-.5-.5-1-1-2-1.99", "c1 1 1.5 1.5 2 2-.3-.3-.7-.7-1-1-.3-.3-.7-.7-1-1"):
            self.assertEqual(len(R.spurs(f"M0 0l10 0{spur}l0 10-10 0z")), 1, spur)
        # at the start point: from the tip, from the middle of the way back, and with z as the way back
        for spur in ("M12 2L10 0 10 10 0 10 0 0 10 0z", "M11 1L10 0 10 10 0 10 0 0 10 0 12 2z", "M10 0L10 10 0 10 0 0 10 0 12 2z",
                     "M10 0L10 10 0 10 0 0 10 0 12 2M50 50h9v9z"):
            self.assertEqual(len(R.spurs(spur)), 1, spur)
        self.assertEqual(R.spurs("M1e1 0l0 1e1-10 0 0-10 1e-5 0z"), [])
        self.assertEqual(R.spurs("M0 0l10 0l.2 .2-.2-.2l0 10-10 0z"), [])     # too short to matter
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.tsv.gz"
            path.write_bytes(gzip.compress(b"page\tword_key\tletter\told\tpaths\n3\t1:1:1\t0\tff\tM0 0l10 0 2 2-2-2 0 10z\n"))
            with self.assertRaises(SystemExit):
                R.read(path)

    def test_the_lists_of_this_repository(self):
        for path in (Path(__file__).resolve().parents[1] / "tools" / "bundles").glob("*.recut.tsv.gz"):
            self.assertTrue(R.read(path))


if __name__ == "__main__":
    unittest.main()
