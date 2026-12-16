#!/usr/bin/env python3
"""The build manifest and the skip list of one letter build (`tools/build_letters_pipeline.sh`).

    python3 tools/pipeline_manifest.py init   W --tag T [--pages P] --jobs 1 --model M --sources-from S
                                                [--handcuts-from H] [--caller-env FILE] [--argv ...]
    python3 tools/pipeline_manifest.py step   W NAME start|end [--rc N]
    python3 tools/pipeline_manifest.py finish W
    python3 tools/pipeline_manifest.py skips  W          # skipped.freeze.json + skipped.cut.json -> skipped.json

A 7-hour build is only reproducible if what it read is written down where it ran. Before this,
the arm folder held md5s of tools/*.py and the hand-cut snapshot and nothing else: not the model
(one untracked copy), not the word build, not the size table the emit read (review 2026-10-20,
item 11). `init` hashes every input at the start, `finish` hashes them again at the end and
says which moved, and hashes the outputs, so two builds can be compared by their manifests.

Read-only on everything but W/manifest.json and W/skipped.json. Steps of the concurrent cut
passes write from two processes at once, so every write takes a lock and replaces the file
atomically.
"""
import argparse
import datetime
import fcntl
import glob
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LET = os.path.join(ROOT, ".cache", "letters")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def rel(p):
    return os.path.relpath(os.path.abspath(p), ROOT)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def md5(path):
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def filed(path):
    """{path, sha256} of a file, or {path, missing: true}. Symlinks are followed and named."""
    if path is None:
        return None
    out = {"path": rel(path)}
    if os.path.islink(path):
        out["target"] = os.path.realpath(path)
    if not os.path.isfile(path):
        out["missing"] = True
        return out
    out["sha256"] = sha256(path)
    out["bytes"] = os.path.getsize(path)
    return out


def tree(d, pattern):
    """A digest over every file of `d` matching `pattern`: sha256 of 'name sha256' lines, sorted."""
    files = sorted(glob.glob(os.path.join(d, pattern)))
    h = hashlib.sha256()
    for f in files:
        h.update(("%s %s\n" % (os.path.basename(f), sha256(f))).encode())
    out = {"dir": rel(d), "pattern": pattern, "files": len(files), "digest": h.hexdigest()}
    if os.path.islink(d.rstrip("/")):
        out["target"] = os.path.realpath(d)
    return out


def tables(tag):
    """The size and height tables letter_model reads under QSVG_LETTERS_TAG=tag, in its order
    (letter_model._sizes / _heights): the first that exists is the one read."""
    sfx = "-" + tag if tag else ""
    sizes = ["letter_sizes%s.pinned.json" % sfx, "letter_sizes%s.json" % sfx] + (
        ["letter_sizes.pinned.json"] if sfx else [])
    heights = ["letter_heights%s.pinned.json" % sfx] + (["letter_heights.pinned.json"] if sfx else [])
    out = {}
    for name, cands in (("letter_sizes", sizes), ("letter_heights", heights)):
        rows = [filed(os.path.join(LET, c)) for c in cands]
        read = next((r["path"] for r in rows if not r.get("missing")), None)
        out[name] = {"order": rows, "reads": read}
    return out


def inputs(W, tag, model, pages):
    words = os.environ.get("QSVG_WORDS_SVG") or os.path.join(ROOT, ".cache", "words-svg", "hafs-kfqc")
    tags = [tag, tag + "q", tag + "p"]
    out = {
        "model": filed(model),
        "handcuts_snapshot": filed(os.path.join(W, "handcuts.jsonl")),
        "handcuts_live": filed(os.path.join(ROOT, "docs", "defects", "letters_hand_cuts.jsonl")),
        "sources": filed(os.path.join(W, "sources.json")),
        "names": filed(os.path.join(W, "names.jsonl")),
        "name_picks": filed(os.path.join(W, "name_picks.jsonl")),
        "tables": {t: tables(t) for t in tags},
        "geometry_norms": {"untagged": filed(os.path.join(LET, "geometry_norms.json")),
                           "tagged": filed(os.path.join(LET, "geometry_norms-%s.json" % tag))},
        "words_svg": tree(words, "*.svg"),
        "words_reports": tree(words, "*.report.json"),
        "tajweed_fonts": tree(os.path.join(ROOT, ".cache", "tajweed", "fonts"), "*"),
        "other": {n: filed(os.path.join(ROOT, ".cache", n)) for n in
                  ("glyph_widths.json", "glyph_map.json", "qpc_mark_labels.json", "letter-widths.json")},
        "rotation_plan_default": filed(os.path.join(LET, "rotation_fix.json")),
    }
    if pages:      # a subset takes its revert list and rotation plan from a full run
        for n in ("rotation_fix.json", "letter_sizes.norot.json"):
            out["subset_" + n] = filed(os.path.join(W, n))
    return out


def code():
    tools = os.path.join(ROOT, "tools")
    md5s = {os.path.basename(f): md5(f) for f in sorted(glob.glob(os.path.join(tools, "*.py"))
                                                        + glob.glob(os.path.join(tools, "*.sh")))}

    def git(*a):
        try:
            return subprocess.run(["git", "-C", ROOT] + list(a), capture_output=True, text=True,
                                  timeout=60).stdout
        except Exception as e:                  # a manifest never stops a build
            return "ERROR %s" % e
    dirty = [l for l in git("status", "--porcelain", "--untracked-files=no").splitlines() if l.strip()]
    return {"head": git("rev-parse", "HEAD").strip(), "branch": git("rev-parse", "--abbrev-ref", "HEAD").strip(),
            "dirty": dirty, "dirty_tools": [l for l in dirty if l[3:].startswith("tools/")],
            "tools_md5": md5s}


def runtime():
    out = {"python": sys.version.split()[0], "device": os.environ.get("QSVG_DEVICE")}
    try:
        from importlib import metadata
        out["torch"] = metadata.version("torch")
    except Exception:
        out["torch"] = None
    try:
        out["gpu"] = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total",
                                     "--format=csv,noheader"], capture_output=True, text=True,
                                    timeout=30).stdout.strip()
    except Exception:
        out["gpu"] = None
    out["host"] = os.uname().nodename
    return out


class Locked:
    """Read-modify-write of W/manifest.json under an exclusive lock, replaced atomically."""

    def __init__(self, W):
        self.W, self.path = W, os.path.join(W, "manifest.json")

    def __enter__(self):
        self.lock = open(os.path.join(self.W, ".manifest.lock"), "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.m = json.load(open(self.path, encoding="utf-8")) if os.path.exists(self.path) else {}
        return self.m

    def __exit__(self, *exc):
        if exc[0] is None:
            tmp = self.path + ".tmp%d" % os.getpid()
            json.dump(self.m, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        fcntl.flock(self.lock, fcntl.LOCK_UN)
        self.lock.close()


def cmd_init(a):
    caller = {}
    if a.caller_env and os.path.exists(a.caller_env):
        for l in open(a.caller_env, encoding="utf-8"):
            k, _, v = l.rstrip("\n").partition("=")
            if k.startswith("QSVG_"):
                caller[k] = v
    with Locked(a.W) as m:
        m.clear()
        m.update({
            "schema": 1, "tag": a.tag, "pages": a.pages or "1-604", "jobs": a.jobs,
            "argv": a.argv, "started": now(), "finished": None,
            "sources_from": a.sources_from, "handcuts_from": a.handcuts_from,
            "env_caller": caller,
            "env_build": {k: v for k, v in sorted(os.environ.items()) if k.startswith("QSVG_")},
            "runtime": runtime(), "code": code(),
            "inputs": inputs(a.W, a.tag, a.model, a.pages), "model_path": rel(a.model),
            "steps": [],
        })
    print("manifest: %s" % os.path.join(a.W, "manifest.json"))


def cmd_step(a):
    with Locked(a.W) as m:
        st = m.setdefault("steps", [])
        if a.edge == "start":
            # the QSVG_* this step runs under that differ from the build's at init (the script exports
            # QSVG_JOINTCOPY_SYM, QSVG_ROTFIX and QSVG_ROTFIX_PLAN later, and per-step tags)
            base = m.get("env_build") or {}
            cur = {k: v for k, v in os.environ.items() if k.startswith("QSVG_")}
            env = {k: cur.get(k) for k in sorted(set(base) | set(cur)) if cur.get(k) != base.get(k)}
            st.append({"step": a.name, "start": now(), "end": None, "secs": None, "rc": None,
                       "pid": os.getppid(), "env": env})
        else:
            row = next((s for s in reversed(st) if s["step"] == a.name and s["end"] is None), None)
            if row is None:
                row = {"step": a.name, "start": None}
                st.append(row)
            row["end"] = now()
            row["rc"] = a.rc
            if row.get("start"):
                t0 = datetime.datetime.fromisoformat(row["start"])
                row["secs"] = round((datetime.datetime.fromisoformat(row["end"]) - t0).total_seconds())


def _flat(d, pre=""):
    """path -> sha256 / digest of every hashed leaf, for the start/end comparison."""
    out = {}
    if isinstance(d, dict):
        if "sha256" in d or "digest" in d or d.get("missing"):
            out[pre] = d.get("sha256") or d.get("digest") or "missing"
        else:
            for k, v in d.items():
                out.update(_flat(v, pre + "/" + k if pre else k))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            out.update(_flat(v, "%s[%d]" % (pre, i)))
    return out


def cmd_finish(a):
    with Locked(a.W) as m:
        tag = m["tag"]
        model = os.path.join(ROOT, m["model_path"])
        end = inputs(a.W, tag, model, m["pages"] if m["pages"] != "1-604" else None)
        before, after = _flat(m["inputs"]), _flat(end)
        moved = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
        m["inputs_end"] = end
        m["inputs_moved"] = moved
        c = code()
        m["code_end_moved"] = sorted(k for k in set(c["tools_md5"]) | set(m["code"]["tools_md5"])
                                     if c["tools_md5"].get(k) != m["code"]["tools_md5"].get(k))
        m["outputs"] = {
            "letters_svg": tree(os.path.join(ROOT, ".cache", "letters-svg-%s" % tag, "hafs-kfqc"), "*.svg"),
            "letters_notes": tree(os.path.join(ROOT, ".cache", "letters-svg-%s" % tag, "hafs-kfqc"), "*.notes.json"),
            "cuts": tree(os.path.join(LET, "cuts-%s" % tag), "*.json"),
            "cuts_q": tree(os.path.join(LET, "cuts-%sq" % tag), "*.json"),
            "cuts_p": tree(os.path.join(LET, "cuts-%sp" % tag), "*.json"),
            "rotation_fix": filed(os.path.join(a.W, "rotation_fix.json")),
            "reverted": filed(os.path.join(a.W, "reverted.json")),
            "skipped": filed(os.path.join(a.W, "skipped.json")),
        }
        m["finished"] = now()
    # handcuts_live may move during a build (he keeps cutting); the build read the snapshot
    loud = [k for k in moved if not k.startswith("handcuts_live")]
    if loud:
        print("MANIFEST: inputs moved during the build: %s" % ", ".join(loud), file=sys.stderr)
    if m["code_end_moved"]:
        print("MANIFEST: code moved during the build: %s" % ", ".join(m["code_end_moved"]), file=sys.stderr)
    print("manifest complete: %s (inputs moved %d, code moved %d)"
          % (os.path.join(a.W, "manifest.json"), len(moved), len(m["code_end_moved"])))


def cmd_skips(a):
    rows = []
    parts = []
    for name in ("skipped.freeze.json", "skipped.cut.json"):
        f = os.path.join(a.W, name)
        if os.path.exists(f):
            rows += json.load(open(f, encoding="utf-8"))
            parts.append(name)
        else:
            print("SKIPS: %s was not written -- that stage's skips are UNKNOWN, not zero" % f, file=sys.stderr)
    json.dump(rows, open(os.path.join(a.W, "skipped.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    skip = [r for r in rows if r.get("severity", "skip") == "skip"]
    part = [r for r in rows if r.get("severity") == "partial"]
    info = [r for r in rows if r.get("severity") == "info"]
    import collections
    by = collections.Counter("%s:%s" % (r["stage"], r["reason"]) for r in skip)
    print("SKIPPED: %d records not applied or not copied (%s); %d copied at fewer levels (quarantine); "
          "%d info (drawn by position) -> %s"
          % (len(skip), ", ".join("%s %d" % kv for kv in sorted(by.items())) or "none", len(part), len(info),
             os.path.join(a.W, "skipped.json")))
    for r in (skip + part)[:20]:
        print("  %-6s p%03d %-10s %-14s %-22s %s" % (r["stage"], r["page"], r["wid"], r["text"], r["reason"],
                                                     r["detail"]))
    if len(skip) + len(part) > 20:
        print("  ... %d more in skipped.json" % (len(skip) + len(part) - 20))
    with Locked(a.W) as m:
        m["skipped"] = {"skip": len(skip), "partial": len(part), "info": len(info), "by_reason": dict(by),
                        "parts": parts}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("W")
    p.add_argument("--tag", required=True)
    p.add_argument("--pages")
    p.add_argument("--jobs", type=int, required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--sources-from")
    p.add_argument("--handcuts-from")
    p.add_argument("--caller-env")
    p.add_argument("--argv", nargs=argparse.REMAINDER, default=[])
    p = sub.add_parser("step")
    p.add_argument("W")
    p.add_argument("name")
    p.add_argument("edge", choices=("start", "end"))
    p.add_argument("--rc", type=int)
    p = sub.add_parser("finish")
    p.add_argument("W")
    p = sub.add_parser("skips")
    p.add_argument("W")
    a = ap.parse_args()
    {"init": cmd_init, "step": cmd_step, "finish": cmd_finish, "skips": cmd_skips}[a.cmd](a)


if __name__ == "__main__":
    main()
