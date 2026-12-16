"""Page furniture the viewBox clips: dropped from the production profile (issue #46).

One page in the mushaf, p17, carries ink outside both #content and #ayah_markers:
the printed page number (two paths, page y 575..595 on a 550-tall page) and two
running heads (page y -69..-12). `assign_words.tag_page_furniture` names those
groups `page-number` / `running-head`. Rendered as specified they draw nothing,
because every one of their points lies outside `viewBox="0 0 345 550"`.

They were shipped through v2.0.0 so that no ink was dropped silently (FORMAT.md
§10.5). A reader that lays the page out again does not clip at the viewBox: the
quran engine moves lines apart, and p17's number then lands inside the text,
between lines 13 and 14 (quran-ws/quran-svg-elements#46). So the production
profile drops them, and the dev profile keeps them, which is where the contour
conservation proof in tools/audit_pixels.py runs.

Shared by the word emitter's production branch and its text-transform twin,
tools/bundle_letters.to_production, so the two stay byte-identical.
QSVG_OFFPAGE=0 keeps them, for A/B.
"""
import os
import re

# The groups exactly as tag_page_furniture writes them: one translate, paths only.
_FURNITURE = re.compile(
    r'<g class="(?:page-number|running-head)" transform="translate\([^)]*\)">'
    r'(?:(?!</?g\b).)*</g>', re.S)


def drop_page_furniture(svg):
    if os.environ.get("QSVG_OFFPAGE", "1") != "1":
        return svg
    return _FURNITURE.sub("", svg)
