# quran-svg-elements 5.0.2

**The letters of `hafs-kfgqpc-1405`: 13 outlines lose a line that enclosed no ink.**

5.0.1 joined the two pieces of some letters into one. In 13 letters a part of the old cut stayed in
the joined outline: the outline went into the letter along a line and came back on the same line.
A filled letter does not show it, but a drawn outline does, and so does a program that measures the
edges of a cut.

| page | word | letter (`data-index`) |
|---|---|---|
| 19 | 2:123:11 | ن (1) |
| 20 | 2:129:7 | ه (3) |
| 37 | 2:233:39 | ه (2) |
| 155 | 7:40:6 | ه (2) |
| 189 | 9:20:9 | ه (5) |
| 206 | 9:120:16 | ه (5) |
| 380 | 27:37:10 | ن (1) |
| 384 | 27:88:3 | ب (3) |
| 439 | 35:42:4 | ه (5) |
| 502 | 45:33:11 | ه (3) |
| 511 | 48:5:7 | ه (3) |
| 536 | 56:53:2 | ن (1) |
| 579 | 76:19:2 | ه (3) |

What changes:

- only the `d` of one body outline in each of these letters: the line out and back is gone, and
  every other point stays;
- every page and `VERSION.json` name v5.0.2.

Nothing else changes: not the word pages, not `hafs-kfgqpc-1441`, and no text, mark, index or count.

`scripts/restamp_bundle.py` makes the archives from those of 5.0.0, with the corrected list
`tools/bundles/hafs-kfgqpc-1405.recut.tsv.gz`. It now stops if an outline in that list goes out and
comes back on one line.
