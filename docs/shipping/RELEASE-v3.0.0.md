# quran-svg-elements 3.0.0

**A breaking release: names and paths change. The drawing does not.**

Every mushaf is named `<riwayah>-kfqc-<year>`, and all mushafs ship the same files in the
same format, so code written for one works with the others.

| mushaf | was | archives |
|---|---|---|
| `hafs-kfqc-1441` | `hafs-kfgqpc` | `quran-svg-elements-hafs-kfqc-1441-words.tar.gz`, `…-letters.tar.gz` |
| `hafs-kfqc-1405` | `hafs-1405` | `quran-svg-elements-hafs-kfqc-1405-words.tar.gz`, `…-letters.tar.gz` |

Each archive has its own `.sha256`, and unpacks to `quran-svg-elements-<mushaf>/`. The two
levels of one mushaf use the same folder name. Unpack them in different places.

## Old and new paths

In the CDN paths, `<v>` is `v2.0.0` to `v2.1.0` on the left and `v3.0.0` on the right.
The old versions stay on the CDN as they are. `latest.json` names v3.0.0.

| old path | new path |
|---|---|
| `svg/elements/<v>/words/pages/001.svg` | `svg/elements/<v>/hafs-kfqc-1441/words/pages/001.svg` |
| `svg/elements/<v>/words/index/…` | `svg/elements/<v>/hafs-kfqc-1441/words/index/…` |
| `svg/elements/<v>/words/manifest.json` | `svg/elements/<v>/hafs-kfqc-1441/words/manifest.json` |
| `svg/elements/<v>/letters/…` | `svg/elements/<v>/hafs-kfqc-1441/letters/…` |
| `svg/elements/<v>/hafs-1405/words/…` | `svg/elements/<v>/hafs-kfqc-1405/words/…` |
| `svg/elements/<v>/hafs-1405/letters/…` | `svg/elements/<v>/hafs-kfqc-1405/letters/…` |
| `quran-svg-elements-hafs-kfgqpc-words.tar.gz` | `quran-svg-elements-hafs-kfqc-1441-words.tar.gz` |
| `quran-svg-elements-hafs-kfgqpc-letters.tar.gz` | `quran-svg-elements-hafs-kfqc-1441-letters.tar.gz` |
| `quran-svg-elements-hafs-1405-words.tar.gz` | `quran-svg-elements-hafs-kfqc-1405-words.tar.gz` |
| `quran-svg-elements-hafs-1405-letters.tar.gz` | `quran-svg-elements-hafs-kfqc-1405-letters.tar.gz` |

`<v>/manifest.json` no longer has `edition` and `levels` at the top. Read
`editions.<mushaf>.levels.<level>.manifest`.

## In the files

- `data-mushaf` is `hafs-kfqc-1441` or `hafs-kfqc-1405`. `data-edition` is unchanged.
- `hafs-kfqc-1405` now has `ayah:x` and `ayah:y` on its markers, `w` in `words.json`, and
  letter counts in its letter bundle, like `hafs-kfqc-1441`. Its pages lose `data-weight`.
  `fill-rule` stays `nonzero` there: the traced outlines need it.
- `VERSION.json` has the same keys in both, with `author`, `url` and `id`. `compression` is
  gone. The letter build record of 1441H moved to [`docs/PROVENANCE.md`](../PROVENANCE.md).
- Both mushafs have the same schemas, `schema/FORMAT.md`, `LICENSE` and `NOTICE.md`.

[`FORMAT.md`](FORMAT.md#the-mushafs) lists where the prints differ.

## The drawing

The path data of all 604 pages, in both mushafs and at both levels, is that of 2.1.0. Each
page rendered at four times its size is pixel for pixel the page of 2.1.0.

The schema versions are unchanged: 1.0.0 for the word level, 2.0.0 for the letter level.
