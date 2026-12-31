# quran-svg-elements 5.0.1

**The letters of `hafs-kfgqpc-1405`: a haa now has its whole stroke.**

In the open form of the medial haa (the form with a V above the line and a tail below, as in
فِيهَا and مِنۡهُم) the cut with the letter before it lay at the bottom of the haa's descending
stroke. So the letter before the haa owned a part of the haa. The cut is now just after the top of
that letter.

| | |
|---|---|
| haa corrected | 2,209, in 2,201 words on 534 pages |
| letters with a changed outline | 5,555 |
| before the haa | ي 751, ن 704, ب 281, ت 215, ش 133, س 74, ض 31, ئ 9, ث 4, ع 2, ص 2, ل 1, ح 1, م 1 |

Where the letter before the haa is a tooth (ب ت ث ن ي ئ) joined to the letter before it, the cut
between those two letters also moved, to the bottom of the hollow between them.

What changes:

- only the `d` of body outlines in the letter pages of those words;
- in 1,490 of those letters, two body paths became one path;
- the ink of each word, the letters and their order, `data-index`, `data-text`, `data-at`, the
  marks, the indexes and the counts do not change;
- the word pages do not change, and `hafs-kfgqpc-1441` does not change: its haa has another form;
- every page and `VERSION.json` name v5.0.1, and `schema/FORMAT.md` and `NOTICE.md` are those of
  this repository.

A program that keeps the outlines of letters must read the 534 pages again.

`scripts/restamp_bundle.py` makes the archives from those of 5.0.0. The new outlines are in
`tools/bundles/hafs-kfgqpc-1405.recut.tsv.gz`.
The outlines in that list are page outlines, under the licence of the pages (CC BY 4.0, and
`NOTICE.md`), not under the MIT licence of `tools/`.
