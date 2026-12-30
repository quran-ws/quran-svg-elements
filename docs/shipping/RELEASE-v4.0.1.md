# quran-svg-elements 4.0.1

A correction of the text in the index of `hafs-kfgqpc-1405`. The drawing, names, paths and formats
do not change.

- In `index/by-page/`, the `qpc` text of 39 words had lost its sajdah signs: the line over the words
  of the sajdah (U+06E4) and the sign of its place (U+06E9). Both levels have them now. Example:
  7:206:11.
- The 39 words are the ones that carry these signs in `hafs-kfgqpc-1441` and in
  [quran-text](https://github.com/quran-ws/quran-text) 1.0.0, sign for sign. The list is
  `tools/bundles/hafs-kfgqpc-1405.corrections.tsv`.
- The archives of `hafs-kfgqpc-1441` are those of v4.0.0 but for the version inside.
- The records that `scripts/restamp_bundle.py` reads are now in the repository, in `tools/bundles/`.
  They were missing from the v4.0.0 tag.

Versions on the CDN never change, so v4.0.0 keeps the old text.
