#!/usr/bin/env python3
"""check_sources.py: re-prove every source record in a folder.

    check_sources.py DIR [--refetch]

For each DIR/*.json written by spot.py:
  PASS       the source still has the fingerprint it had when read, a fresh read finds the
             same value at the same spot, and the stored picture matches a fresh picture of it
  STALE      the source changed since it was read (new fingerprint); read it again
  MISSING    the source, the picture or the saved copy is gone
  MOVED      the source is unchanged but the value is no longer found at the recorded spot
  BAD        the record lacks a required field, points outside its folder, or its picture or
             saved copy no longer matches its fingerprint or a fresh read
  UNCHECKED  a kind this checker cannot re-read (a database row, an API answer): check it
             with its own reader. It does not count as a pass.

Paths in a record are read relative to the record's own folder. Web records are re-read
from their saved copy; --refetch also loads the live page again. Every result is appended
to DIR/checks.jsonl, so the checks are records too. Exit code 0 only when every record passes.
"""
import argparse, datetime, glob, hashlib, json, os, subprocess, sys, tempfile

from PIL import Image, ImageChops

CHECKER = "check_sources.py 2.0"
REQUIRED = ("kind", "source", "location", "value_as_read", "sha256", "read_at", "reader", "picture", "picture_sha256", "picture_header_px")
KINDS = ("pdf", "sheet", "web")
HERE = os.path.dirname(os.path.abspath(__file__))
PNG = b"\x89PNG\r\n\x1a\n"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def inside(folder, name):
    """A plain file name in the record's own folder, or None."""
    if not isinstance(name, str) or not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    real = os.path.realpath(os.path.join(folder, name))
    return real if os.path.dirname(real) == os.path.realpath(folder) else None


def body(path, header_px):
    im = Image.open(path).convert("RGB")
    return im.crop((0, int(header_px), im.width, im.height))


def reread(rec, args):
    """Ask spot.py to read the same spot again into a throwaway folder."""
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run([sys.executable, os.path.join(HERE, "spot.py"), *args, "--out", td, "--id", "again"],
                           capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            return None, None, (r.stderr.strip().splitlines() or ["the re-read failed"])[-1].replace("REFUSED: ", "")
        again = json.load(open(os.path.join(td, "again.json")))
        return again, body(os.path.join(td, "again.png"), again["picture_header_px"]), ""


def spot_args(rec, source):
    skip = ["--skip-visible-check"] if any(c.get("result") == "skipped" for c in rec.get("checks") or [] if isinstance(c, dict)) else []
    loc = rec["location"]
    if rec["kind"] == "pdf":
        nth = (rec.get("match") or {}).get("nth")
        return ["pdf", source, "--find", str(rec.get("searched_for") or rec["value_as_read"]), "--page", str(loc["page"]),
                *(["--nth", str(nth)] if nth else []), *skip]
    if rec["kind"] == "sheet":
        return ["sheet", source, "--cell", str(loc["cell"]), "--tab", str(loc["tab"])]
    nth = (loc.get("match") or {}).get("nth")
    return ["web", source, "--find", str(rec.get("searched_for") or rec["value_as_read"]), *(["--nth", str(nth)] if nth else []), *skip]


def same_spot(rec, again):
    if str(again["value_as_read"]) != str(rec["value_as_read"]):
        return f"now reads {again['value_as_read']!r} there, recorded {rec['value_as_read']!r}"
    a, b = again["location"], rec["location"]
    for key in ("page", "box_pt", "tab", "cell", "box_px"):
        if key in b and a.get(key) != b.get(key):
            return f"the value is now at {key} {a.get(key)}, recorded {b.get(key)}"
    return ""


def check(path, refetch):
    rec = json.load(open(path))
    if not isinstance(rec, dict):
        return "BAD", "not a source record"
    missing = [k for k in REQUIRED if rec.get(k) in (None, "")]
    if missing:
        return "BAD", f"missing fields: {', '.join(missing)}" + (" (made by an older reader; read it again)" if "picture_header_px" in missing else "")
    if rec["kind"] not in KINDS:
        return "UNCHECKED", f"kind {rec['kind']!r} is not re-read by this checker; check it with its own reader"
    folder = os.path.dirname(os.path.abspath(path))
    pic = inside(folder, rec["picture"])
    if not pic:
        return "BAD", f"picture {rec['picture']!r} is not a file name in this folder"
    if not os.path.isfile(pic):
        return "MISSING", f"picture {rec['picture']} is gone"
    with open(pic, "rb") as f:
        if f.read(8) != PNG:
            return "BAD", f"picture {rec['picture']} is not a PNG"
    if sha(pic) != rec["picture_sha256"]:
        return "BAD", f"picture {rec['picture']} was changed after it was taken"

    if rec["kind"] == "web":
        copy = inside(folder, rec.get("copy"))
        if not copy:
            return "BAD", "no saved copy named in this folder"
        if not os.path.isfile(copy):
            return "MISSING", f"saved copy {rec['copy']} is gone"
        if sha(copy) != rec["sha256"]:
            return "BAD", f"saved copy {rec['copy']} was changed after it was read"
        again, _, why = reread(rec, spot_args(rec, "file://" + copy))
        if not again:
            return "BAD", f"the saved copy no longer shows the value: {why}"
        if str(again["value_as_read"]) != str(rec["value_as_read"]):
            return "BAD", f"the saved copy reads {again['value_as_read']!r}, the record says {rec['value_as_read']!r}"
        if not refetch:
            return "PASS", "saved copy unchanged and still shows the value (live page not re-read; use --refetch)"
        again, _, why = reread(rec, spot_args(rec, rec["source"]))
        if not again:
            return "MOVED", f"the live page no longer shows it: {why}"
        if str(again["value_as_read"]) != str(rec["value_as_read"]):
            return "MOVED", f"the live page now reads {again['value_as_read']!r}"
        return "PASS", "saved copy unchanged and the live page still shows the value"

    src = rec["source"]
    if not os.path.isabs(src):
        src = os.path.normpath(os.path.join(folder, src))
    if not os.path.isfile(src):
        return "MISSING", f"source {rec['source']} is gone"
    if sha(src) != rec["sha256"]:
        return "STALE", "source changed since it was read; read it again"
    again, fresh, why = reread(rec, spot_args(rec, src))
    if not again:
        return "MOVED", why
    moved = same_spot(rec, again)
    if moved:
        return "MOVED", moved
    stored = body(pic, rec["picture_header_px"])
    if stored.size != fresh.size or ImageChops.difference(stored, fresh).getbbox():
        return "BAD", "the picture does not match a fresh picture of the same spot: it was edited, or taken of something else"
    return "PASS", ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dir")
    ap.add_argument("--refetch", action="store_true", help="also load each web record's live page again")
    a = ap.parse_args()
    files = sorted(glob.glob(os.path.join(a.dir, "*.json")))
    if not files:
        print(f"no source records in {a.dir}")
        sys.exit(1)
    counts, log = {}, []
    for f in files:
        try:
            status, why = check(f, a.refetch)
        except Exception as e:  # a record we cannot even read is a failure, said plainly
            status, why = "BAD", f"{type(e).__name__}: {e}"
        counts[status] = counts.get(status, 0) + 1
        print(f"{status:9} {os.path.basename(f)}  {why}".rstrip())
        log.append({"record": os.path.basename(f), "result": status, "why": why,
                    "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "checker": CHECKER,
                    "refetch": a.refetch})
    with open(os.path.join(a.dir, "checks.jsonl"), "a") as fh:
        fh.writelines(json.dumps(row) + "\n" for row in log)
    total = len(files)
    print(f"\n{counts.get('PASS', 0)} of {total} pass" + "".join(f", {n} {k}" for k, n in sorted(counts.items()) if k != "PASS"))
    sys.exit(0 if counts.get("PASS", 0) == total else 1)


if __name__ == "__main__":
    main()
