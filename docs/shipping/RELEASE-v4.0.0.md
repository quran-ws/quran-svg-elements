# quran-svg-elements 4.0.0

**A breaking release: the names of the mushafs change, and with them the paths.**

The names are now those of [quran-text](https://github.com/quran-ws/quran-text), so one name
finds the pages, the elements and the text of a mushaf.

| mushaf | in v3 |
|---|---|
| `hafs-kfgqpc-1441` | `hafs-kfqc-1441` |
| `hafs-kfgqpc-1405` | `hafs-kfqc-1405` |

- The name changes in the CDN paths, the archives and their top folder, `data-mushaf` on every
  page, `edition` in every index, and `dc:identifier`.
- `mushaf.json` is new, in every archive and in every `<mushaf>/<level>/` folder of the CDN. It
  gives the names of the mushaf in Arabic and English, its riwayah, publisher, year and what that
  year rests on, its counts, its source and the version. `VERSION.json` has the same names,
  publisher and year, and the CDN's version manifest carries the record as `editions.<mushaf>.mushaf`.
- The drawing and the text of `hafs-kfgqpc-1441` are those of v3.0.1, byte for byte but for the
  name and the version. `scripts/restamp_bundle.py` made its archives and stops on any other difference.
- The schema versions are unchanged: 1.0.0 for the word level, 2.0.0 for the letter level.

Older versions stay on the CDN with their old names.
