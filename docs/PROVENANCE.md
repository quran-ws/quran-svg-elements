# Where each muṣḥaf came from, and how it was made

| mushaf | source | made by |
|---|---|---|
| `hafs-kfgqpc-1441` | the Complex's vector files, 1441H | [decomposition](#from-the-complexs-files) |
| `hafs-kfgqpc-1405` | a paper copy, scanned for this project | [tracing](#from-a-printed-copy) |

"The Complex" is the King Fahd Glorious Qur'an Printing Complex in Madinah.

The `dc:identifier` inside a page names the mushaf, the level and the release of the file.

## From the Complex's files

The Complex published the 1441H edition as Adobe Illustrator files, one for each page. The
shapes of the letters are the Complex's own.

| source archive | size | SHA-256 |
|---|---|---|
| `1441-AI-hafs.zip` | 466,430,736 B (444.82 MB) | `280c5d71ca16aaeeb3a343be1b92c76fa6df71d0671e202c026fde12402d9eef` |

The page artwork comes from [quran-svg](https://github.com/quran-ws/quran-svg), which converts
those files to SVG; its
[provenance](https://github.com/quran-ws/quran-svg/blob/main/docs/PROVENANCE.md) says how. Then,
with [the build code](#the-build-code) in this repository:

1. the ink of each page was divided into lines, ayahs, words and marks, and each mark was named;
2. the words, their numbering and their text were taken from a
   [quran-text](https://github.com/quran-ws/quran-text) release;
3. the letter level was made from DigitalKhatt's `medinamushafanalyzer` (commit `056191f`,
   letter build `dk-analyzer-056191f`), joined onto these words;
4. the pages were compared with the artwork pixel by pixel.

Facts of the build of these pages:

| | |
|---|---|
| build date | 2026-12-16 |
| artwork commit | `b4155f07e4aea087d2c458069acff9f7c7e749f6`, with the per-line rewrite of `tools/add_line_structure.py` |
| pipeline commit | `3979b1cc18cba47649751639243228dacbce4aa5` |
| letter build input, SHA-256 | `9207cf695273bf68683d29d61aee6ce9f3396b0415d7b78035b3b40a8f0003cf` |

Every letter page was proven against the word page of the same build: the words, the ink
outside the words, the uncut paths verbatim, and the cut pieces within 1/8 unit of their source.

### The build code

The code that built these pages is on the
[`release-pipeline`](https://github.com/quran-ws/quran-svg-elements/tree/release-pipeline) branch:
`tools/build_release.sh`. The `pipeline_commit` that `VERSION.json` names is not public; commit
`9679cea` of that branch has the same build code. The pages of 5.0.0 have the same drawings
as that build, 2.0.1; the releases between them changed names, texts and indexes.

`tools/` on `main` is the older word pipeline, which built 1.x. A rebuild also needs inputs that are
not on the `release-pipeline` branch. The header and the input checks of `tools/build_release.sh`
name the main ones. The word source is in quran-text, the DigitalKhatt databases are on `main` in
`.cache/digitalkhatt/`, and some inputs, such as the tables made from a font, are not public.

## From a printed copy

`hafs-kfgqpc-1405` is the Madinah mushaf in the writing of the 1405H edition: the mushaf written
by the calligrapher Uthman Taha, which the review committee approved for printing on
1 Jumada al-Ula 1405H. It is not among the page files that the
Complex published for the 1441H edition, so Quran.ws traced it:

1. a paper copy printed by the Complex in 1414H was scanned for this project; the scans are not
   published;
2. the outlines of the letters and marks were traced from the scan as curves, and faults of
   the print, such as ink spread, broken edges and filled openings, were repaired;
3. each word was tied to its text in
   [quran-text](https://github.com/quran-ws/quran-text) (commit
   `cbd9ac5ea9b129cc6dc99f4e0cf49845675caff7`), and the letters and signs on the page were
   checked against that text;
4. the ayah markers were redrawn in black, and the page frame, the page number, the running
   heads and the frames around surah names were dropped;
5. in the basmalah of 110 surahs, the end of the ra of ٱلرَّحْمَٰنِ is the one printed in
   surah 4;
6. every page was brought to the same ink, the weight of the print;
7. the letter level starts from the cuts of `medinamushafanalyzer` (commit `056191f`).
   Quran.ws carried them onto these outlines, moved many of them to fit this print, and
   corrected cases by eye. In 5.0.1 it moved the cut before 2,209 haa written in the open
   form, so that the haa has its whole stroke ([5.0.1](shipping/RELEASE-v5.0.1.md)).

The outlines are not the Complex's files, and the Complex did not make or review them.

A computer compared all 604 pages with the scanned print. It finds letters and marks that are
missing, added or hollow; to test it, one fault of each kind was put on every page, and it found
them all. It does not see differences in stroke width or edges finer than about 0.2 mm.

## The common format of 3.0.0

The pages of 2.1.0 were packaged again with the new names and one set of documents, schemas and
index fields. No path was drawn again: the path data of every page is that of 2.1.0.
[What changed](shipping/RELEASE-v3.0.0.md).

## The signs repaired in 3.0.1

In the paper copy of `hafs-kfgqpc-1405`, ink had filled small gaps in some signs, and the outlines
followed it. 3.0.1 draws 996 signs again, on both levels: 457 hamzahs, 182 shaddahs, 156 pairs of
dots, 126 groups of three dots, 53 tanwin al-damm signs, 15 small meems, 5 small waws, one sukun and
one `hamzat_al_wasl`. Each takes the outline of a sound sign of the same print, near it in size and
shape, at the same place; where a hamzah touches its letter, the join is kept as printed.
No other outline changes. The boxes of the words in `index/by-page/` follow the new outlines; the
largest change is 0.47 units of the page.
