# Getting the files

```sh
# one page and its words, from the CDN
curl --compressed -O https://cdn.quran.ws/svg/elements/v5.0.0/hafs-kfgqpc-1441/words/pages/001.svg
curl --compressed -O https://cdn.quran.ws/svg/elements/v5.0.0/hafs-kfgqpc-1441/words/index/by-page/001.json

# one whole mushaf at one level, from the release
gh release download v5.0.0 -R quran-ws/quran-svg-elements -p 'quran-svg-elements-hafs-kfgqpc-1441-words.tar.gz*'
sha256sum -c quran-svg-elements-hafs-kfgqpc-1441-words.tar.gz.sha256
tar xzf quran-svg-elements-hafs-kfgqpc-1441-words.tar.gz
```

| File in a bundle | What it holds |
|---|---|
| `pages/001.svg` | a page |
| `index/by-page/001.json` | the words of the page: text forms, line and box |
| `index/words.json`, `index/pages.json`, `index/surahs.json`, `index/divisions.json` | the indexes of the whole mushaf |
| `schema/FORMAT.md`, `schema/*.json` | the format, the mark names and the JSON Schemas |

## From the CDN

Releases are mirrored to `cdn.quran.ws` under versioned URLs:

```
https://cdn.quran.ws/svg/elements/v5.0.0/manifest.json
https://cdn.quran.ws/svg/elements/v5.0.0/<mushaf>/<level>/manifest.json
https://cdn.quran.ws/svg/elements/v5.0.0/<mushaf>/<level>/pages/001.svg
https://cdn.quran.ws/svg/elements/v5.0.0/<mushaf>/<level>/index/by-page/001.json
```

The version's `manifest.json` names the mushafs under `editions`. Each level's
`manifest.json` lists each file with its size and sha256.
`https://cdn.quran.ws/svg/elements/latest.json` names the current version. A version folder is
written once and never changed, so every file is served `Cache-Control: immutable`. The CDN
compresses with zstd, brotli or gzip for each client. The GitHub release is the canonical copy.

v3.0.0 changed the names and the paths. The URLs of earlier versions still work:
[old and new paths](shipping/RELEASE-v3.0.0.md#old-and-new-paths).
