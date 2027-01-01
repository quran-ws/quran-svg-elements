# quran-svg-elements 5.0.2

**`hafs-kfgqpc-1405`: the ayah markers, the surah names and the small waws are drawn as the print has
them, 15 letter outlines are corrected, and two words are added under a sajdah line.**
`hafs-kfgqpc-1441` does not change, except that its pages and `VERSION.json` name v5.0.2. No text or
count changes in either mushaf.

## Ayah markers: pages 3 to 604

The print has two sizes of marker: full, and small (0.863 of full). Every marker now has exactly the
size of its class. 4,957 markers on 602 pages change: 3,137 in size, and 3,698 that move to the place
they have in the print, 4 of them only as far as there is room. 138 markers whose place could not be settled stay where they were. The ornament, the numeral and the two points `ayah:x` and `ayah:y` move together.
The numeral keeps its size.

## Surah names: surahs 3 to 114

The 112 names have the size and the place of the print. They are 1.077 times as large as before, and
the name of surah 16 is 1.193 times as large. The names on pages 1 and 2 keep their size, so **the
surah names now come in two sizes, as in the print.** A program that reuses one drawing of a name
must take that into account.

## Small waws

The 1,257 small waws on 482 pages (`data-mark="small_waw"`) have new outlines. The eye was a round
hole, and some bodies were uneven. The form now comes from the clear copies in the print, and each one
keeps its own place, slant and size.

## Sajdah lines: two words added

The line covers three words on page 379 and two on page 589. `27:25:3` and `84:21:5` were left out.
Each now has `sajdah_line` in its `signs`, and its key is in the `data-sign-word` of the line. The
drawing does not change. The words under every line are now those that quran-text reads from the print:
28 in `hafs-kfgqpc-1405` and 26 in `hafs-kfgqpc-1441`.

## Word boxes

The `box` of 1,073 words in `index/by-page/` is measured again, in both bundles. 1,070 of them have a
small waw with a new outline. The largest change is 0.5 units.

## Letters: three outlines

In the letter bundle, one outline is corrected on each of pages 155 (7:40:6, ه), 180 (8:30:16, ن)
and 264 (15:43:4, م). On pages 180 and 264 a small tick that the cut between two letters left is gone.
On page 155 one segment is only written in another form, and the letter is also in the table below.

## Letters: 13 outlines lose a line that enclosed no ink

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

Only the `d` of one body outline changes in each of these letters: the line out and back is gone, and
every other point stays.

## How it is built

`scripts/restamp_bundle.py` makes the archives from those of 5.0.0, with these lists:

- `tools/bundles/hafs-kfgqpc-1405.recut.tsv.gz`: the cuts between letters. The build stops if an
  outline in that list goes out and comes back on one line.
- `tools/bundles/hafs-kfgqpc-1405.redraw.tsv.gz`: the markers, the surah names, the small waws and
  the three outlines. `scripts/redraw.py` applies it. The build stops if an element is not there
  exactly once, or if anything but its drawing would change.
- `tools/bundles/<mushaf>.sajdah_line.tsv`: the words under each sajdah line, from the record of
  the print in quran-text. `scripts/sajdah_line.py` adds the words that are left out, and the build
  stops if the index or a page differs from the list.

`scripts/word_boxes.py` then measures the box of every word from its drawing. The build stops if a
box in the index is more than 0.01 units away from it. Both scripts also check a finished archive.
