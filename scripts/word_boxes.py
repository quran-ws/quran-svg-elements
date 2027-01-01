#!/usr/bin/env python3
"""Measure the box of every word from its drawing.

The `box` of a word in index/by-page/ is the box of everything drawn in its `g.word`, in viewBox units
with two decimals. In a letter bundle that includes the rosette of a division (FORMAT.md 6 and 8).

    python3 scripts/word_boxes.py <bundle.tar.gz> [...]    compare the boxes of a bundle with its pages

`rebox()` writes the boxes again, and `problems()` lists those that are not the drawing's.
"""
import json, math, re, sys, tarfile
from concurrent.futures import ProcessPoolExecutor

TAG = re.compile(r"<(/?)(\w[\w:]*)((?:\s[^>]*?)?)(/?)>", re.S)
TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
STEP = re.compile(r"(\w+)\(([^)]*)\)")
SIZE = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Z": 0}
TOLERANCE = 0.011      # a box has two decimals


def attribute(attrs, name):
    found = re.search(rf'\s{name}="([^"]*)"', attrs)
    return found and found[1]


def turning(p0, p1, p2, p3):
    """The values a cubic curve reaches between its ends, on one axis."""
    low, high = min(p0, p3), max(p0, p3)
    if low <= p1 <= high and low <= p2 <= high:
        return ()
    a, b, c = p3 - 3 * p2 + 3 * p1 - p0, 2 * (p2 - 2 * p1 + p0), p1 - p0
    if abs(a) < 1e-12:
        ts = [-c / b] if b else []
    else:
        d = b * b - 4 * a * c
        ts = [(-b + s * math.sqrt(d)) / (2 * a) for s in (1, -1)] if d >= 0 else []
    return [(1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3
            for t in ts if 0 < t < 1]


def extent(d):
    """[x0, y0, x1, y1] of a path, in its own units. None for a path with no outline."""
    tokens, i, op = TOKEN.findall(d), 0, None
    xs, ys = [], []
    x = y = sx = sy = 0.0
    last = None                       # the second control point of the curve before this one
    while i < len(tokens):
        if tokens[i].isalpha():
            op = tokens[i]
            i += 1
        kind = (op or "?").upper()
        if kind not in SIZE:
            sys.exit(f"a path has the command {op!r}")
        n = SIZE[kind]
        v = [float(t) for t in tokens[i:i + n]]
        if len(v) != n:
            sys.exit("a path is cut short")
        i += n
        rel = op.islower()
        if kind == "Z":
            x, y, last, op = sx, sy, None, None
            continue
        if kind == "H":
            v = [v[0], 0.0 if rel else y]
        elif kind == "V":
            v = [0.0 if rel else x, v[0]]
        if rel:
            v = [n + (x if j % 2 == 0 else y) for j, n in enumerate(v)]
        if kind == "M":
            sx, sy, op, last = *v, "l" if rel else "L", None
        elif kind in "CS":
            if kind == "S":
                v = [2 * x - last[0], 2 * y - last[1], *v] if last else [x, y, *v]
            xs += turning(x, v[0], v[2], v[4])
            ys += turning(y, v[1], v[3], v[5])
            last = v[2:4]
        else:
            last = None
        if kind != "M":
            xs += (x, v[-2])
            ys += (y, v[-1])
        x, y = v[-2:]
    return [min(xs), min(ys), max(xs), max(ys)] if xs else None


def transform(text):
    """(scale x, scale y, move x, move y). The pages do not turn or slant a word."""
    a, d, e, f = 1.0, 1.0, 0.0, 0.0
    for name, args in STEP.findall(text or ""):
        n = [float(t) for t in TOKEN.findall(args)]
        if name == "matrix" and n[1] == n[2] == 0:
            step = n[0], n[3], n[4], n[5]
        elif name == "translate":
            step = 1.0, 1.0, n[0], n[1] if len(n) > 1 else 0.0
        elif name == "scale":
            step = n[0], n[-1], 0.0, 0.0
        else:
            sys.exit(f"the transform {text!r} is not a scale and a move")
        a, d, e, f = a * step[0], d * step[1], e + a * step[2], f + d * step[3]
    return a, d, e, f


def boxes(svg):
    """{word key: [x0, y0, x1, y1]} of a page, not rounded."""
    out, stack = {}, [((1.0, 1.0, 0.0, 0.0), None)]
    for close, name, attrs, alone in TAG.findall(svg):
        if close:
            stack.pop()
            continue
        (a, d, e, f), word = stack[-1]
        moved = attribute(attrs, "transform")
        if moved:
            p, q, r, s = transform(moved)
            a, d, e, f = a * p, d * q, e + a * r, f + d * s
        if name == "g" and attribute(attrs, "class") == "word":
            word = attribute(attrs, "data-word-key")
        if not alone:
            stack.append(((a, d, e, f), word))
        if word is None or name == "g":
            continue
        if name != "path":
            sys.exit(f"{word}: <{name}> is drawn in a word")
        own = extent(attribute(attrs, "d"))
        if own:
            x, y = sorted((a * own[0] + e, a * own[2] + e)), sorted((d * own[1] + f, d * own[3] + f))
            was = out.get(word, [math.inf, math.inf, -math.inf, -math.inf])
            out[word] = [min(was[0], x[0]), min(was[1], y[0]), max(was[2], x[1]), max(was[3], y[1])]
    return out


def compare(job):
    """[(word key, box of the index, box of the drawing)] of the words of a page that do not agree."""
    svg, index = job
    drawn, out = boxes(svg), []
    words = json.loads(index)["words"]
    for word in words:
        box, real = word["box"], drawn.pop(word["word_key"], None)
        if (box is None) != (real is None) or (box is not None and not (
                len(box) == 4 and all(abs(p - q) <= TOLERANCE for p, q in zip(box, real)))):
            out.append((word["word_key"], box, real and [round(v, 2) for v in real]))
    return out + [(key, None, [round(v, 2) for v in box]) for key, box in drawn.items()]


def problems(files):
    names = sorted(n for n in files if n.startswith("pages/"))
    jobs = [(files[n].decode(), files[f"index/by-page/{n[6:9]}.json"].decode()) for n in names]
    with ProcessPoolExecutor(6) as pool:
        return [(n[6:9], *row) for n, rows in zip(names, pool.map(compare, jobs, chunksize=8)) for row in rows]


def rebox(files):
    """Give the words whose box is not that of the drawing the box of the drawing. Returns how many."""
    todo = {}
    for page, key, box, real in problems(files):
        if box is None or real is None:
            sys.exit(f"{key}: a word without a drawing, or a drawing without a word")
        todo.setdefault(page, {})[key] = real
    for page, found in todo.items():
        name = f"index/by-page/{page}.json"
        text = files[name].decode()
        data = json.loads(text)
        for word in data["words"]:
            word["box"] = found.get(word["word_key"], word["box"])
        files[name] = (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                       + text[len(text.rstrip()):]).encode()
    return sum(map(len, todo.values()))


def main():
    bad = 0
    for path in sys.argv[1:]:
        with tarfile.open(path) as tar:
            files = {m.name.partition("/")[2]: tar.extractfile(m).read() for m in tar if m.isfile()}
        found = problems(files)
        bad += len(found)
        print(f"{path}: {len(found)} boxes are not those of the drawing")
        for row in found[:20]:
            print("  page {}, {}: {} in the index, {} on the page".format(*row))
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
