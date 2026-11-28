#!/usr/bin/env python3
"""spot.py: take a picture of a source at the exact spot and write its source record.

    spot.py pdf   FILE --find "deciding words" [--page N] [--nth K]   --out DIR [--id NAME]
    spot.py sheet FILE --cell B7 [--tab NAME]                         --out DIR [--id NAME]
    spot.py web   URL  --find "deciding words" [--nth K]              --out DIR [--id NAME]

Each run writes DIR/<id>.png (the picture) and DIR/<id>.json (the source record); a web
read also keeps DIR/<id>.html, the saved copy the value and the picture both came from.

It refuses with exit code 2, and writes nothing, when:
  - the words or the cell are not in the source, or match only part of a longer value
  - the words appear more than once and --nth does not say which one
  - the words are in the file's text but not visible where a person would see them
    (hidden, white on white, covered, too small, off the page); checked by reading the
    boxed spot back with tesseract OCR
  - a PDF phrase would have to jump between lines or table rows to match
  - a spreadsheet's saved result disagrees with its own formula (SUM and + - * / are rechecked)
  - a web page answers with an error, or is not an HTML page
  - the source changes while it is being read
  - a record with that id already exists (records are never overwritten)

Needs: Pillow for all; poppler (pdftotext, pdftoppm, pdfinfo) and tesseract for pdf;
openpyxl for .xlsx; Chrome or Chromium and tesseract for web (set SPOT_CHROME to its path
if it is not found). --skip-visible-check runs without tesseract and says so in the record
and on the picture.
"""
import argparse, ast, csv, datetime, hashlib, html, io, json, os, re, secrets, shutil, subprocess, sys, tempfile
import urllib.error, urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

READER = "spot.py 2.0"
RED = (200, 30, 30)
INK = (22, 24, 27)
MUTED = (110, 112, 118)
WARN = (170, 60, 20)
RULE = (210, 210, 206)
PAPER = (250, 250, 247)
HILITE = (255, 236, 150)
MAGENTA = (255, 0, 255)
UA = "Mozilla/5.0 (X11; Linux x86_64) agent-receipts spot.py/2.0"


# ---------------------------------------------------------------- shared

def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def stamp(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def refuse(msg):
    print(f"REFUSED: {msg}", file=sys.stderr)
    sys.exit(2)


def run(cmd, what, timeout=120, text=False):
    """Run a helper program; any failure is a refusal, never a silent empty result."""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, text=text)
    except FileNotFoundError:
        refuse(f"{cmd[0]} is not installed; it is needed to {what}")
    except subprocess.TimeoutExpired:
        refuse(f"{what} took longer than {timeout} s")
    if r.returncode != 0:
        err = r.stderr if text else r.stderr.decode("utf-8", "replace")
        refuse(f"could not {what}: {(err.strip().splitlines() or ['exit ' + str(r.returncode)])[-1]}")
    return r.stdout


def font(size, bold=False):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "C:\\Windows\\Fonts\\consola.ttf",
    ):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def title_bar(img, lines, warn_from=None):
    """Put a title bar above the picture: what file, where in it, when saved, when read.
    Lines from index warn_from on are drawn in the warning colour."""
    f, f2 = font(15, bold=True), font(13)
    pad, lh = 12, 22
    h = pad * 2 + lh * len(lines)
    width = max(img.width, 980)
    out = Image.new("RGB", (width, img.height + h), PAPER)
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, width, h - 1], fill=(238, 237, 233))
    d.line([0, h - 1, width, h - 1], fill=RULE, width=1)
    for i, line in enumerate(lines):
        colour = INK if i == 0 else (WARN if warn_from is not None and i >= warn_from else MUTED)
        d.text((pad, pad + i * lh), line, fill=colour, font=f if i == 0 else f2)
    out.paste(img, (0, h))
    out.info["header_px"] = h
    return out


def check_id(rid):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}", rid or ""):
        refuse(f"--id {rid!r} must be letters, digits, dot, dash or underscore (no folders)")
    return rid


def new_id(prefix, *parts):
    key = sha256_bytes("\x00".join(str(p) for p in parts).encode())[:8]
    return f"{prefix}-{key}-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"


def write_record(out_dir, rid, record, picture, extra=None):
    """Write everything at the end, only after every check passed. Never overwrites."""
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    names = [f"{rid}.json", f"{rid}.png", *(extra or {})]
    taken = [n for n in names if os.path.lexists(os.path.join(out_dir, n))]
    if taken:
        refuse(f"{taken[0]} already exists in {out_dir}; records are never overwritten, so pick another --id")
    for name, data in (extra or {}).items():
        with open(os.path.join(out_dir, name), "xb") as f:
            f.write(data)
    png = os.path.join(out_dir, f"{rid}.png")
    buf = io.BytesIO()
    picture.save(buf, format="PNG", optimize=True)
    with open(png, "xb") as f:
        f.write(buf.getvalue())
    record["picture"] = f"{rid}.png"
    record["picture_sha256"] = sha256_bytes(buf.getvalue())
    record["picture_header_px"] = picture.info.get("header_px")
    with open(os.path.join(out_dir, f"{rid}.json"), "x") as f:
        json.dump(record, f, indent=2)
    print(json.dumps({"ok": True, "record": os.path.join(out_dir, f"{rid}.json"), "picture": png,
                      "value_as_read": record.get("value_as_read")}, indent=2))


def alnum(s):
    """Letters and digits only, with the shapes OCR most often swaps folded together."""
    s = re.sub(r"[^0-9a-z]", "", s.lower())
    return s.translate(str.maketrans({"o": "0", "i": "1", "l": "1", "s": "5", "z": "2"}))


def visible_check(img, want, skip):
    """Read the boxed spot back with OCR. The words must be there for a person to see."""
    if skip:
        return {"check": "visible at the spot", "against": "OCR of the boxed area", "result": "skipped",
                "reason": "--skip-visible-check", "at": now()}
    if not shutil.which("tesseract"):
        refuse("tesseract is needed to prove the words are visible at the spot; install it, "
               "or pass --skip-visible-check (the record and the picture will say the check was skipped)")
    g = ImageOps.grayscale(img)
    if g.height < 60:
        k = max(2, -(-60 // max(g.height, 1)))
        g = g.resize((g.width * k, g.height * k), Image.LANCZOS)
    g = ImageOps.expand(g, border=20, fill=255)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "spot.png")
        g.save(p)
        best = ""
        for psm in ("7", "6"):
            got = run(["tesseract", p, "-", "--psm", psm], "read the spot back with OCR", timeout=60, text=True)
            got = " ".join(got.split())
            if alnum(want) and alnum(want) in alnum(got):
                return {"check": "visible at the spot", "against": "OCR of the boxed area", "result": "pass",
                        "read": got[:200], "at": now()}
            best = best or got
    refuse(f'the words "{want}" are in the file\'s text but not visible at that spot '
           f'(OCR of the box read "{best[:80]}"): hidden, covered, too small, or off the page')


def match_table(matches, describe):
    return "; ".join(f"{i + 1}: {describe(m)}" for i, m in enumerate(matches[:10])) + (" ..." if len(matches) > 10 else "")


def pick(matches, nth, what):
    if not matches:
        return None
    if nth is None:
        if len(matches) > 1:
            return "many"
        return 0
    if not 1 <= nth <= len(matches):
        refuse(f"--nth {nth} but {what} appears {len(matches)} time(s)")
    return nth - 1


# ---------------------------------------------------------------- pdf

def tok(t):
    """One word as compared: lower case, outer quotes and trailing sentence marks off,
    brackets kept when they pair up (a negative amount in brackets is a different value)."""
    t = t.lower().strip("\"'\u201c\u201d\u2018\u2019")
    t = t.rstrip(",;:!?")
    if t.endswith(".") and len(t) > 1 and t[-2] != ".":
        t = t[:-1]
    for a, b in (("(", ")"), ("[", "]")):
        if t.startswith(a) and b not in t:
            t = t[1:]
        if t.endswith(b) and a not in t:
            t = t[:-1]
    return t


def pdf_info(path):
    info = run(["pdfinfo", path], "read the PDF's page count", text=True)
    m = re.search(r"^Pages:\s+(\d+)", info, re.M)
    mod = re.search(r"^ModDate:\s+(.+)$", info, re.M)
    if not m:
        refuse(f"{os.path.basename(path)} has no pages that poppler can read")
    return int(m.group(1)), (mod.group(1).strip() if mod else None)


def pdf_page_boxes(path, page):
    """The page's full box and the part a viewer shows (crop box), in points, plus its rotation."""
    info = run(["pdfinfo", "-box", "-f", str(page), "-l", str(page), path], "read the PDF page's size", text=True)
    def box(name):
        m = re.search(rf"^Page\s+{page}\s+{name}:\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", info, re.M)
        return tuple(float(v) for v in m.groups()) if m else None
    rot = re.search(rf"^Page\s+{page}\s+rot:\s+(\d+)", info, re.M)
    media = box("MediaBox")
    return media, box("CropBox") or media, int(rot.group(1)) if rot else 0


def pdf_words(path, first, last):
    """Every word on the pages, with its box and the line it sits on, in one poppler call."""
    xml = run(["pdftotext", "-bbox-layout", "-f", str(first), "-l", str(last), path, "-"], "read the PDF's words", timeout=300, text=True)
    xml = re.sub(r"<!DOCTYPE[^>]*>", "", xml)
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        refuse(f"poppler's word list for this PDF could not be read: {e}")
    pages, line_id = [], 0
    for page in (el for el in root.iter() if el.tag.split("}")[-1] == "page"):
        words = []
        for line in (el for el in page.iter() if el.tag.split("}")[-1] == "line"):
            line_id += 1
            for w in (el for el in line.iter() if el.tag.split("}")[-1] == "word"):
                words.append((w.text or "", float(w.get("xMin")), float(w.get("yMin")), float(w.get("xMax")), float(w.get("yMax")), line_id))
        pages.append({"number": first + len(pages), "words": words})
    return pages


def pdf_matches(pages, phrase):
    want = [tok(t) for t in phrase.split()]
    want = [t for t in want if t]
    if not want:
        refuse("--find is empty")
    found = []
    for pg in pages:
        ws = pg["words"]
        toks = [tok(w[0]) for w in ws]
        for s in range(len(ws) - len(want) + 1):
            if toks[s:s + len(want)] == want and len({ws[s + k][5] for k in range(len(want))}) == 1:
                found.append((pg, list(range(s, s + len(want)))))
    return found


def cmd_pdf(a):
    path = os.path.abspath(a.file)
    if not os.path.isfile(path):
        refuse(f"no such file {path}")
    sha_before = sha256_file(path)
    n, doc_mod = pdf_info(path)
    if a.page is not None and not 1 <= a.page <= n:
        refuse(f"--page {a.page} but {os.path.basename(path)} has {n} page(s)")
    first, last = (a.page, a.page) if a.page else (1, n)
    pages = pdf_words(path, first, last)
    matches = pdf_matches(pages, a.find)
    line_text = lambda pg, idx: " ".join(w[0] for w in pg["words"] if w[5] == pg["words"][idx[0]][5])
    k = pick(matches, a.nth, f'"{a.find}"')
    if k is None:
        refuse(f'the words "{a.find}" are not in {os.path.basename(path)}'
               + (f" page {a.page}" if a.page else f" (all {n} pages read)") + " as whole words on one line")
    if k == "many":
        refuse(f'"{a.find}" appears {len(matches)} times; say which with --nth: '
               + match_table(matches, lambda m: f'page {m[0]["number"]} at x={m[0]["words"][m[1][0]][1]:.0f} pt y={m[0]["words"][m[1][0]][2]:.0f} pt, line "{line_text(*m)[:60]}"'))
    pg, idx = matches[k]
    p, ws = pg["number"], pg["words"]
    box_pt = (min(ws[i][1] for i in idx), min(ws[i][2] for i in idx), max(ws[i][3] for i in idx), max(ws[i][4] for i in idx))
    media, crop, rot = pdf_page_boxes(path, p)
    if rot % 360:
        refuse(f"page {p} is turned {rot} degrees; this reader only boxes upright pages, so save an upright copy and read that")
    # poppler gives word boxes from the top-left of the full page; a viewer shows only the crop box
    left, top = crop[0] - media[0], media[3] - crop[3]
    vis = (box_pt[0] - left, box_pt[1] - top, box_pt[2] - left, box_pt[3] - top)
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    if vis[0] < 0 or vis[1] < 0 or vis[2] > cw or vis[3] > ch or (vis[2] - vis[0]) < 1.5 or (vis[3] - vis[1]) < 1.5:
        refuse(f'the words "{a.find}" are in the text layer but outside the part of the page a viewer shows, or too small to see')
    dpi = 110
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, "page")
        run(["pdftoppm", "-cropbox", "-r", str(dpi), "-f", str(p), "-l", str(p), "-png", "-singlefile", path, base], "draw the PDF page")
        img = Image.open(base + ".png").convert("RGB")
        hi = 300
        x, y = int(vis[0] * hi / 72) - 4, int(vis[1] * hi / 72) - 4
        w, h = int((vis[2] - vis[0]) * hi / 72) + 8, int((vis[3] - vis[1]) * hi / 72) + 8
        run(["pdftoppm", "-cropbox", "-r", str(hi), "-f", str(p), "-l", str(p), "-x", str(max(x, 0)), "-y", str(max(y, 0)),
             "-W", str(max(w, 1)), "-H", str(max(h, 1)), "-png", "-singlefile", path, base + "-spot"], "draw the boxed spot")
        spot_img = Image.open(base + "-spot.png").convert("RGB")
    s = dpi / 72
    x0, y0, x1, y1 = vis[0] * s - 6, vis[1] * s - 4, vis[2] * s + 6, vis[3] * s + 4
    value = " ".join(ws[i][0] for i in idx)
    check = visible_check(spot_img, value, a.skip_visible_check)
    ImageDraw.Draw(img).rectangle([x0, y0, x1, y1], outline=RED, width=3)
    if sha256_file(path) != sha_before:
        refuse(f"{os.path.basename(path)} changed while it was being read; read it again")
    st = os.stat(path)
    rec = {
        "kind": "pdf",
        "source": path,
        "location": {"page": p, "pages": n, "box_pt": [round(v, 1) for v in box_pt]},
        "value_as_read": value,
        "quote": line_text(pg, idx),
        "searched_for": a.find,
        "match": {"nth": k + 1, "of": len(matches)},
        "rank": a.rank,
        "sha256": sha_before,
        "source_saved": stamp(st.st_mtime),
        "source_saved_by_document": doc_mod,
        "read_at": now(),
        "reader": READER,
        "checks": [check],
    }
    lines = [f"{os.path.basename(path)}   page {p} of {n}" + (f"   match {k + 1} of {len(matches)}" if len(matches) > 1 else ""),
             f"saved {rec['source_saved']}   read {rec['read_at']}   sha256 {rec['sha256'][:16]}",
             f"found: {value[:90]}"]
    if check["result"] == "skipped":
        lines.append("visible check SKIPPED: nobody has confirmed these words can be seen at the box")
    write_record(a.out, check_id(a.id) if a.id else new_id(f"pdf-{sha_before[:8]}-p{p}", a.find), rec,
                 title_bar(img, lines, warn_from=3), )


# ---------------------------------------------------------------- sheet

def col_letter(c):
    s = ""
    while c:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


def parse_cell(ref):
    m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)", ref.strip())
    if not m:
        refuse(f"{ref} is not a cell reference like B7")
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)), col


def read_csv(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    return list(csv.reader(io.StringIO(text, newline=""))), enc


def load_grid(path, tab):
    """Everything the sheet reader needs, in one place."""
    g = {"tab": os.path.basename(path), "doc_mod": None, "encoding": None, "hidden_tab": None,
         "hidden_row": lambda r: False, "hidden_col": lambda c: False, "fmt": lambda r, c: None}
    if path.lower().endswith(".csv"):
        rows, g["encoding"] = read_csv(path)
        g["get"] = lambda r, c: ((rows[r - 1][c - 1] if r <= len(rows) and c <= len(rows[r - 1]) else None), None)
        g["max_r"], g["max_c"] = len(rows), max((len(x) for x in rows), default=0)
        return g
    import openpyxl
    try:
        wb_f = openpyxl.load_workbook(path, data_only=False)
        wb_v = openpyxl.load_workbook(path, data_only=True)
    except Exception as e:
        refuse(f"{os.path.basename(path)} could not be opened as a spreadsheet: {e}")
    name = tab or wb_f.sheetnames[0]
    if name not in wb_f.sheetnames:
        refuse(f'no tab "{name}" in {os.path.basename(path)}; tabs are {wb_f.sheetnames}')
    ws_f, ws_v = wb_f[name], wb_v[name]

    def get(r, c):
        f = ws_f.cell(r, c).value
        formula = f if isinstance(f, str) and f.startswith("=") else None
        return ws_v.cell(r, c).value, formula
    mod = wb_f.properties.modified
    if mod and mod.tzinfo is None:  # the file format stores this time in UTC
        mod = mod.replace(tzinfo=datetime.timezone.utc)
    g.update(tab=name, get=get, max_r=ws_f.max_row, max_c=ws_f.max_column, doc_mod=mod.isoformat() if mod else None,
             hidden_tab=ws_f.sheet_state if ws_f.sheet_state != "visible" else None,
             hidden_row=lambda r: bool(ws_f.row_dimensions[r].hidden),
             hidden_col=lambda c: bool(ws_f.column_dimensions[col_letter(c)].hidden),
             fmt=lambda r, c: ws_f.cell(r, c).number_format)
    return g


def exact(v):
    """A value written out exactly as stored, the same on the picture and in the record."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v).upper()
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, (datetime.date, datetime.datetime, datetime.time)):
        return v.isoformat()
    return " ".join(str(v).split())


def recompute(formula, get):
    """Recalculate SUM and + - * / formulas from the cells they name. None when it cannot."""
    expr = formula[1:].replace("$", "").strip()
    if re.search(r"!|\[", expr):
        return None
    cell = lambda ref: (lambda v: 0.0 if v is None else v)(get(*parse_cell(ref))[0])

    def rng(m):
        (r1, c1), (r2, c2) = parse_cell(m.group(1)), parse_cell(m.group(2))
        vals = [get(r, c)[0] for r in range(min(r1, r2), max(r1, r2) + 1) for c in range(min(c1, c2), max(c1, c2) + 1)]
        return "(" + "+".join(repr(float(v)) for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)) + "+0.0)"
    try:
        expr = re.sub(r"(?i)\bSUM\(", "(", expr)
        expr = re.sub(r"([A-Za-z]{1,3}\d+):([A-Za-z]{1,3}\d+)", rng, expr)
        expr = expr.replace(",", "+")
        vals = {}

        def ref(m):
            v = cell(m.group(0))
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ValueError("not a number")
            vals[m.group(0)] = v
            return repr(float(v))
        expr = re.sub(r"\b[A-Za-z]{1,3}\d+\b", ref, expr)
        tree = ast.parse(expr, mode="eval")
    except (ValueError, SyntaxError):
        return None
    ok = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd)
    if not all(isinstance(n, ok) for n in ast.walk(tree)):
        return None
    try:
        return eval(compile(tree, "<formula>", "eval"), {"__builtins__": {}})
    except ZeroDivisionError:
        return None


def nearest_text(get, r, c, dr, dc):
    """The nearest text cell to the left (dc=-1) or above (dr=-1): the row or column label."""
    r, c = r + dr, c + dc
    while r >= 1 and c >= 1:
        v = get(r, c)[0]
        if isinstance(v, str) and v.strip():
            return " ".join(v.split())
        r, c = r + dr, c + dc
    return None


def cmd_sheet(a):
    path = os.path.abspath(a.file)
    if not os.path.isfile(path):
        refuse(f"no such file {path}")
    sha_before = sha256_file(path)
    r0, c0 = parse_cell(a.cell)
    g = load_grid(path, a.tab)
    get, tab, max_r, max_c = g["get"], g["tab"], g["max_r"], g["max_c"]
    if r0 > max(max_r, 1) or c0 > max(max_c, 1):
        refuse(f"{a.cell} is outside the used range of tab {tab} ({col_letter(max_c)}{max_r})")
    value, formula = get(r0, c0)
    if value is None and formula is None:
        refuse(f"{tab}!{a.cell} is empty")
    if value is None and formula:
        refuse(f"{tab}!{a.cell} has the formula {formula} but no saved result; open and save it in the spreadsheet program first")
    checks = []
    if formula:
        again = recompute(formula, get)
        if again is None:
            checks.append({"check": "saved result agrees with its formula", "against": formula, "result": "not checked",
                           "reason": "this reader only recalculates SUM and + - * / formulas", "at": now()})
            print(f"note: {a.cell} is the saved result of {formula}; this reader did not recalculate it", file=sys.stderr)
        elif isinstance(value, (int, float)) and abs(again - value) <= 1e-9 * max(1.0, abs(again)):
            checks.append({"check": "saved result agrees with its formula", "against": formula, "result": "pass",
                           "recalculated": again, "at": now()})
        else:
            refuse(f"{tab}!{a.cell} holds the saved result {exact(value)}, but its formula {formula} gives {exact(again)} "
                   "from the cells it names; the file was saved before it recalculated, so open and save it again")
    hidden = []
    if g["hidden_tab"]:
        hidden.append(f"tab {tab} is {g['hidden_tab']}")
    if g["hidden_row"](r0):
        hidden.append(f"row {r0} is hidden")
    if g["hidden_col"](c0):
        hidden.append(f"column {col_letter(c0)} is hidden")
    if hidden:
        print("note: " + "; ".join(hidden) + ": nobody sees this cell in the spreadsheet program", file=sys.stderr)

    rows = sorted({1, *range(max(2, r0 - 7), min(max_r, r0 + 7) + 1)})
    cols = sorted({1, *range(max(2, c0 - 3), min(max_c, c0 + 3) + 1)})
    fz, fzb = font(14), font(14, bold=True)
    cw, rh, gutter = 150, 28, 52
    W, H = gutter + cw * len(cols), rh * (len(rows) + 1)
    img = Image.new("RGB", (max(W, 980), H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, rh], fill=(236, 236, 232))
    d.rectangle([0, 0, gutter, H], fill=(236, 236, 232))
    prev = None
    for j, c in enumerate(cols):
        x = gutter + j * cw
        if prev and c != prev + 1:
            d.line([x, 0, x, H], fill=MUTED, width=2)  # skipped columns
        d.text((x + cw / 2 - 8, 6), col_letter(c), fill=MUTED, font=fzb)
        prev = c
    prev = None
    for i, r in enumerate(rows):
        y = rh * (i + 1)
        if prev and r != prev + 1:
            d.line([0, y, W, y], fill=MUTED, width=2)  # skipped rows
        d.text((8, y + 6), str(r), fill=MUTED, font=fzb)
        prev = r
        for j, c in enumerate(cols):
            x = gutter + j * cw
            v, _ = get(r, c)
            target = (r, c) == (r0, c0)
            if target:
                d.rectangle([x, y, x + cw, y + rh], fill=HILITE)
            t = exact(v)
            while t and d.textlength(t, font=fz) > cw - 10:
                t = t[:-1]
            d.text((x + 5, y + 6), t, fill=INK, font=fzb if (target or r == 1) else fz)
    for i in range(len(rows) + 2):
        d.line([0, rh * i, W, rh * i], fill=RULE)
    for j in range(len(cols) + 1):
        d.line([gutter + cw * j, 0, gutter + cw * j, H], fill=RULE)
    tx, ty = gutter + cols.index(c0) * cw, rh * (rows.index(r0) + 1)
    d.rectangle([tx, ty, tx + cw, ty + rh], outline=RED, width=3)

    if sha256_file(path) != sha_before:
        refuse(f"{os.path.basename(path)} changed while it was being read; read it again")
    st = os.stat(path)
    fmt = g["fmt"](r0, c0)
    rec = {
        "kind": "sheet",
        "source": path,
        "location": {"tab": tab, "cell": a.cell.upper().replace("$", ""),
                     "row_label": nearest_text(get, r0, c0, 0, -1), "column_label": nearest_text(get, r0, c0, -1, 0)},
        "value_as_read": value if isinstance(value, (int, float, str)) and not isinstance(value, bool) else exact(value),
        "number_format": fmt if fmt and fmt != "General" else None,
        "formula": formula,
        "hidden": hidden or None,
        "encoding": g["encoding"],
        "rank": a.rank,
        "sha256": sha_before,
        "source_saved": stamp(st.st_mtime),
        "source_saved_by_document": g["doc_mod"],
        "read_at": now(),
        "reader": READER,
        "checks": checks,
        "picture_note": "drawn by the reader from the saved cell values, not a screenshot of the spreadsheet program",
    }
    loc = rec["location"]
    lines = [f"{os.path.basename(path)}   tab {tab}   cell {loc['cell']}",
             f"saved {rec['source_saved']}   read {rec['read_at']}   sha256 {rec['sha256'][:16]}",
             f"{loc['cell']} = {exact(value)}" + (f"   formula {formula}" if formula else "")
             + (f"   format {fmt}" if rec["number_format"] else "")
             + (f"   row: {loc['row_label']}" if loc["row_label"] else "") + (f"   column: {loc['column_label']}" if loc["column_label"] else ""),
             "drawn from the saved cell values, not a screenshot of the spreadsheet program"]
    if hidden:
        lines.append("HIDDEN: " + "; ".join(hidden))
    rid = check_id(a.id) if a.id else new_id(f"sheet-{sha_before[:8]}-{re.sub(r'[^A-Za-z0-9]', '', tab)[:20]}-{loc['cell']}", a.cell)
    write_record(a.out, rid, rec, title_bar(img, lines, warn_from=4))


# ---------------------------------------------------------------- web

def browser():
    env = os.environ.get("SPOT_CHROME")
    if env:
        return env
    for b in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(b)
        if p:
            return p
    for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"):
        if os.path.exists(p):
            return p
    refuse("no Chrome or Chromium found; install one or set SPOT_CHROME to its path")


def short_profile():
    """A throwaway browser profile on a short path: Chrome hangs when its profile path is too long
    for the small socket file it makes there (about 100 characters)."""
    base = tempfile.gettempdir()
    if len(base) > 40 and os.path.isdir("/tmp") and os.access("/tmp", os.W_OK):
        base = "/tmp"
    return tempfile.mkdtemp(prefix="spot-", dir=base)


def chrome(args, what, profile=None, timeout=90):
    b = browser()
    own = profile is None
    profile = profile or short_profile()
    # --password-store=basic and --use-mock-keychain: never wait on the desktop keyring, which can hang a headless
    # browser forever on any network page. SPOT_CHROME_FLAGS adds more (for example --no-sandbox inside a container).
    flags = ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check",
             "--password-store=basic", "--use-mock-keychain", "--force-device-scale-factor=1", f"--user-data-dir={profile}",
             *os.environ.get("SPOT_CHROME_FLAGS", "").split()]
    try:
        r = subprocess.run([b, *flags, *args], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        refuse(f"the browser took longer than {timeout} s to {what}")
    except OSError as e:
        refuse(f"the browser could not start: {e}")
    finally:
        if own:
            shutil.rmtree(profile, ignore_errors=True)
    return r.stdout.decode("utf-8", "replace")


class VisibleText(HTMLParser):
    """Text that a page shows in its body: never the head, title, scripts, styles or attributes."""
    SKIP = {"head", "title", "script", "style", "noscript", "template", "textarea", "select", "option", "datalist"}

    def __init__(self, src):
        super().__init__(convert_charrefs=False)
        self.offsets = [0]
        for line in src.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))
        self.depth = {}
        self.chunks = []  # (start offset in the copy, raw text)

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth[tag] = self.depth.get(tag, 0) + 1
        if tag == "body":
            self.depth["head"] = 0

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth.get(tag):
            self.depth[tag] -= 1

    def handle_data(self, data):
        if not any(self.depth.values()) and data.strip():
            line, col = self.getpos()
            self.chunks.append((self.offsets[line - 1] + col, data))


def strip_active(dom):
    """The saved copy keeps what the page showed, without anything that runs."""
    dom = re.sub(r"(?is)<script\b[^>]*>.*?</script\s*>", "", dom)
    dom = re.sub(r"(?is)<script\b[^>]*/>", "", dom)
    dom = re.sub(r"""(?i)\son[a-z]+\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""", "", dom)
    dom = re.sub(r"(?is)<meta[^>]+http-equiv\s*=\s*['\"]?refresh[^>]*>", "", dom)
    return re.sub(r"""(?i)\b(href|src)\s*=\s*(["'])\s*javascript:[^"']*\2""", r'\1=\2#\2', dom)


def with_base(dom, url):
    """Pin the copy to the page's address for its pictures and styles, and forbid every script in it."""
    base = '<meta http-equiv="Content-Security-Policy" content="script-src \'none\'">'
    if not re.search(r"(?i)<base\b", dom):
        base += f'<base href="{html.escape(url, quote=True)}">'
    if re.search(r"(?i)<head\b[^>]*>", dom):
        return re.sub(r"(?i)(<head\b[^>]*>)", lambda m: m.group(1) + base, dom, count=1)
    return base + dom


def magenta_box(plain, marked):
    """Where the mark's outline shows: pixels that are pure magenta only in the marked render."""
    def mask(img):
        r, g, b = img.convert("RGB").split()
        m = ImageChops.multiply(r.point(lambda v: 255 if v == 255 else 0), g.point(lambda v: 255 if v == 0 else 0))
        return ImageChops.multiply(m, b.point(lambda v: 255 if v == 255 else 0))
    if plain.size != marked.size:
        return None
    return ImageChops.subtract(mask(marked), mask(plain)).getbbox()


def cmd_web(a):
    url = a.url
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
            status, final, ctype = getattr(r, "status", None), r.geturl(), r.headers.get_content_type()
            r.read(1)
    except urllib.error.HTTPError as e:
        refuse(f"{url} answered HTTP {e.code}; an error page is never a source")
    except (urllib.error.URLError, OSError, ValueError) as e:
        refuse(f"{url} could not be read: {getattr(e, 'reason', e)}")
    if ctype not in ("text/html", "application/xhtml+xml"):
        refuse(f"{url} is {ctype}, not a web page; save it and use spot.py pdf or sheet")
    want = " ".join(a.find.split())
    if not want:
        refuse("--find is empty")
    with tempfile.TemporaryDirectory() as td:
        dom = chrome(["--virtual-time-budget=8000", "--dump-dom", final], "load the page")
        if not dom.strip():
            refuse(f"the page {final} came back empty")
        copy = with_base(strip_active(dom), final)
        p = VisibleText(copy)
        p.feed(copy)
        p.close()
        pat = re.compile(r"(?<![\w])(?<!\d[.,])" + r"\s+".join(re.escape(w) for w in want.split()) + r"(?![\w])(?![.,]\d)", re.I)
        matches = [(start + m.start(), start + m.end(), data, m.start(), m.end()) for start, data in p.chunks for m in pat.finditer(data)]
        k = pick(matches, a.nth, f'"{want}"')
        if k is None:
            refuse(f'the words "{a.find}" are not in the text {final} shows (as read at {now()}); '
                   "words in the title, scripts, attributes or inside a longer number do not count")
        if k == "many":
            refuse(f'"{want}" appears {len(matches)} times on the page; say which with --nth: '
                   + match_table(matches, lambda m: '"' + " ".join(m[2][max(0, m[3] - 40):m[4] + 40].split()) + '"'))
        s, e, data, ms, me = matches[k]
        marked = copy[:s] + '<span style="outline:4px solid #ff00ff !important;outline-offset:2px !important">' + copy[s:e] + "</span>" + copy[e:]
        plain_f, marked_f = os.path.join(td, "plain.html"), os.path.join(td, "marked.html")
        open(plain_f, "w", encoding="utf-8").write(copy)
        open(marked_f, "w", encoding="utf-8").write(marked)
        box, renders = None, {}
        for height in (2400, 16000):
            for name, f in (("plain", plain_f), ("marked", marked_f)):
                shot = os.path.join(td, f"{name}-{height}.png")
                chrome([f"--window-size=1280,{height}", f"--screenshot={shot}", "file://" + f],
                       "draw the page", timeout=120)
                if not os.path.exists(shot):
                    refuse("the browser did not draw the page")
                renders[name] = Image.open(shot).convert("RGB")
            box = magenta_box(renders["plain"], renders["marked"])
            if box:
                break
        if not box:
            refuse(f'the words "{want}" are in the page\'s text but not visible where a reader would see them '
                   "(hidden, off screen, or more than 16000 px down)")
        img = renders["plain"]
        x0, y0, x1, y1 = box
        content = ImageChops.difference(img, Image.new("RGB", img.size, img.getpixel((img.width - 1, img.height - 1)))).getbbox()
        if content and content[3] + 40 < img.height:
            img = img.crop((0, 0, img.width, max(content[3] + 40, y1 + 40)))
        inner = (max(0, x0 + 6), max(0, y0 + 6), min(img.width, x1 - 6), min(img.height, y1 - 6))
        if inner[2] - inner[0] < 2 or inner[3] - inner[1] < 2:
            refuse(f'the words "{want}" have no visible size on the page')
        value = html.unescape(copy[s:e])
        check = visible_check(img.crop(inner), value, a.skip_visible_check)
    ImageDraw.Draw(img).rectangle([x0 + 2, y0 + 2, x1 - 2, y1 - 2], outline=RED, width=3)
    mid = (y0 + y1) // 2
    top = max(0, min(mid - 700, img.height - 1400))
    img = img.crop((0, top, img.width, min(img.height, top + 1400)))
    text = html.unescape(data)
    quote = " ".join(text[max(0, ms - 160): me + 160].split())
    body = copy.encode("utf-8")
    rid = check_id(a.id) if a.id else new_id(f"web-{sha256_bytes(final.encode())[:8]}", final, a.find)
    rec = {
        "kind": "web",
        "source": final,
        "requested_url": url if final != url else None,
        "http_status": status,
        "location": {"url": final, "match": {"nth": k + 1, "of": len(matches)}, "box_px": [x0, y0, x1, y1]},
        "value_as_read": value,
        "quote": quote,
        "searched_for": a.find,
        "rank": a.rank,
        "sha256": sha256_bytes(body),
        "copy": f"{rid}.html",
        "source_saved": None,
        "read_at": now(),
        "reader": READER,
        "checks": [check],
        "picture_note": "the saved copy (scripts removed and blocked), cropped around the words; the red box is added by the reader",
    }
    lines = [final[:120], f"read {rec['read_at']}   saved copy {rec['copy']}   sha256 {rec['sha256'][:16]}", f"found: {value[:100]}"]
    if rec["requested_url"]:
        lines.append(f"asked for {url[:100]}, the site sent this page instead")
    if check["result"] == "skipped":
        lines.append("visible check SKIPPED: nobody has confirmed these words can be seen at the box")
    write_record(a.out, rid, rec, title_bar(img, lines, warn_from=3), extra={f"{rid}.html": body})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="kind", required=True)
    p = sub.add_parser("pdf"); p.add_argument("file"); p.add_argument("--find", required=True); p.add_argument("--page", type=int)
    s = sub.add_parser("sheet"); s.add_argument("file"); s.add_argument("--cell", required=True); s.add_argument("--tab")
    w = sub.add_parser("web"); w.add_argument("url"); w.add_argument("--find", required=True)
    for x in (p, w):
        x.add_argument("--nth", type=int, help="which match to use when the words appear more than once (1 = first)")
        x.add_argument("--skip-visible-check", action="store_true", help="do not OCR the spot (the record and picture say so)")
    for x in (p, s, w):
        x.add_argument("--out", required=True)
        x.add_argument("--id", help="record name (letters, digits, dot, dash, underscore); default is unique per read")
        x.add_argument("--rank", type=int, choices=(1, 2, 3), default=1, help="source rank from SKILL.md 2.1 (default 1, the original record)")
    a = ap.parse_args()
    {"pdf": cmd_pdf, "sheet": cmd_sheet, "web": cmd_web}[a.kind](a)


if __name__ == "__main__":
    main()
