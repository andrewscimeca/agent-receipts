"""Proves each tool does what the README says. Every check here was first seen failing on a
planted wrong value, a planted attack, or a planted leak, so a broken tool fails its test.

    python3 -m unittest discover -s tests -v      (from the skill folder)

PDF tests need poppler; visible-spot tests need tesseract; web tests need Chrome or Chromium.
"""
import io, json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "scripts")
EX = os.path.join(ROOT, "examples")
sys.path.insert(0, S)
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
HAS_PDF = all(shutil.which(x) for x in ("pdftotext", "pdftoppm", "pdfinfo"))
HAS_OCR = bool(shutil.which("tesseract"))
HAS_CHROME = bool(os.environ.get("SPOT_CHROME") or any(shutil.which(b) for b in ("google-chrome", "chromium", "chromium-browser")))


def jload(path):
    with open(path) as f:
        return json.load(f)


def jsave(obj, path):
    with open(path, "w") as f:
        json.dump(obj, f)


def run(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, timeout=600, env=env or ENV, cwd=cwd)


def spot(*args):
    return run(os.path.join(S, "spot.py"), *args)


def make_pdf(path, content, page_extra=""):
    """A one-page PDF in Helvetica whose page draws `content` (PDF drawing commands)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] {page_extra} /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
            None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    stream = content.encode("latin-1")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        if o is None:
            out += f"{i} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream\nendobj\n"
        else:
            out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    Path(path).write_bytes(out)


def text(x, y, words, pre=""):
    return f"BT {pre} /F1 14 Tf {x} {y} Td ({words}) Tj ET\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def rec(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        return jload(json.loads(r.stdout)["record"])


@unittest.skipUnless(HAS_PDF and HAS_OCR, "needs poppler and tesseract")
class SpotPdf(Base):
    def test_found_with_spot_rank_check_and_unique_id(self):
        rec = self.rec(spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$1,791.00", "--out", self.d))
        self.assertEqual(rec["value_as_read"], "$1,791.00")
        self.assertEqual(rec["location"]["page"], 1)
        self.assertEqual(rec["rank"], 1)
        self.assertEqual(rec["checks"][0]["result"], "pass")
        self.assertIn("1,791", rec["checks"][0]["read"])
        self.assertTrue(rec["picture_header_px"] > 0)
        again = self.rec(spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$582.00", "--out", self.d))
        self.assertNotEqual(again["picture"], rec["picture"])
        self.assertEqual(len([f for f in os.listdir(self.d) if f.endswith(".json")]), 2)

    def test_refusals_write_nothing(self):
        cases = [("$9,999.00", []), ("$17,91.00", []), ("$1,791", []), ("$75.00", []), ("$1,791.00", ["--page", "9"]),
                 ("$1,791.00", ["--id", "../escaped"])]
        for find, extra in cases:
            r = spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", find, "--out", self.d, *extra)
            self.assertEqual(r.returncode, 2, (find, extra, r.stdout))
        self.assertEqual(os.listdir(self.d), [])

    def test_never_overwrites(self):
        self.rec(spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$1,791.00", "--out", self.d, "--id", "same"))
        r = spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$582.00", "--out", self.d, "--id", "same")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(jload(os.path.join(self.d, "same.json"))["value_as_read"], "$1,791.00")

    def test_ambiguous_needs_nth_and_nth_picks_that_one(self):
        r = spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$75.00", "--out", self.d)
        self.assertIn("appears 2 times", r.stderr)
        a = self.rec(spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$75.00", "--nth", "1", "--out", self.d))
        b = self.rec(spot("pdf", os.path.join(EX, "invoice.pdf"), "--find", "$75.00", "--nth", "2", "--out", self.d))
        self.assertLess(a["location"]["box_pt"][0], b["location"]["box_pt"][0])

    def test_hidden_white_covered_and_trimmed_text_is_refused(self):
        visible = text(300, 500, "$9,999.00")
        cases = {"hidden": visible + text(300, 500, "$1,791.00", pre="3 Tr"),
                 "white": visible + text(300, 400, "$1,791.00", pre="1 1 1 rg"),
                 "covered": text(300, 400, "$1,791.00") + "q 1 1 1 rg 290 390 120 30 re f Q\n" + visible}
        for name, content in cases.items():
            make_pdf(os.path.join(self.d, name + ".pdf"), content)
        make_pdf(os.path.join(self.d, "trimmed.pdf"), visible + text(300, 100, "$1,791.00"), "/CropBox [0 300 612 792]")
        for name in (*cases, "trimmed"):
            r = spot("pdf", os.path.join(self.d, name + ".pdf"), "--find", "$1,791.00", "--out", os.path.join(self.d, "ev"))
            self.assertEqual(r.returncode, 2, (name, r.stdout))
        self.assertFalse(os.path.exists(os.path.join(self.d, "ev")))

    def test_words_on_a_trimmed_page_are_boxed_where_the_trimmed_page_shows_them(self):
        make_pdf(os.path.join(self.d, "trim.pdf"), text(300, 500, "$1,791.00"), "/CropBox [60 300 560 700]")
        rec = self.rec(spot("pdf", os.path.join(self.d, "trim.pdf"), "--find", "$1,791.00", "--out", self.d))
        self.assertAlmostEqual(rec["location"]["box_pt"][0], 300, delta=2)  # the page's own coordinates
        self.assertEqual(rec["checks"][0]["result"], "pass")  # the box drawn on the trimmed picture reads back as the value
        self.assertIn("1,791", rec["checks"][0]["read"])

    def test_phrase_never_jumps_between_rows(self):
        make_pdf(os.path.join(self.d, "rows.pdf"), text(50, 700, "Subtotal") + text(50, 680, "Total") + text(400, 700, "$1,791.00")
                 + text(400, 680, "$2,000.00"))
        r = spot("pdf", os.path.join(self.d, "rows.pdf"), "--find", "Total $1,791.00", "--out", self.d)
        self.assertEqual(r.returncode, 2)

    def test_bracketed_negative_is_a_different_value(self):
        make_pdf(os.path.join(self.d, "neg.pdf"), text(100, 700, "Refund \\(1,791.00\\)"))
        self.assertEqual(spot("pdf", os.path.join(self.d, "neg.pdf"), "--find", "1,791.00", "--out", self.d).returncode, 2)
        self.assertEqual(self.rec(spot("pdf", os.path.join(self.d, "neg.pdf"), "--find", "(1,791.00)", "--out", self.d))["value_as_read"], "(1,791.00)")


class SpotSheet(Base):
    def test_cell_value_labels_and_formula_recheck(self):
        rec = self.rec(spot("sheet", os.path.join(EX, "estimate.xlsx"), "--tab", "Estimate", "--cell", "E5", "--out", self.d))
        self.assertEqual(rec["value_as_read"], 1791)
        self.assertEqual(rec["location"]["row_label"], "Total")
        self.assertEqual(rec["location"]["column_label"], "Amount")
        self.assertEqual(rec["formula"], "=SUM(E2:E4)")
        self.assertEqual(rec["checks"][0]["result"], "pass")
        above = self.rec(spot("sheet", os.path.join(EX, "estimate.xlsx"), "--tab", "Estimate", "--cell", "E4", "--out", self.d))
        self.assertEqual(above["value_as_read"], 75)

    def test_saved_result_that_disagrees_with_its_formula_is_refused(self):
        x = os.path.join(self.d, "stale.xlsx")
        with zipfile.ZipFile(os.path.join(EX, "estimate.xlsx")) as zin, zipfile.ZipFile(x, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item)
                if item.filename == "xl/worksheets/sheet1.xml":
                    data = data.replace(b"<v>1791</v>", b"<v>9999</v>")
                zout.writestr(item, data)
        r = spot("sheet", x, "--tab", "Estimate", "--cell", "E5", "--out", self.d)
        self.assertEqual(r.returncode, 2)
        self.assertIn("1791", r.stderr)

    def test_csv_in_an_older_encoding(self):
        c = os.path.join(self.d, "old.csv")
        Path(c).write_bytes("Caf\xe9,12\n".encode("cp1252"))
        rec = self.rec(spot("sheet", c, "--cell", "A1", "--out", self.d))
        self.assertEqual(rec["value_as_read"], "Caf\xe9")
        self.assertEqual(rec["encoding"], "cp1252")


@unittest.skipUnless(HAS_CHROME and HAS_OCR, "needs Chrome or Chromium and tesseract")
class SpotWeb(Base):
    def page(self, name, body):
        p = os.path.join(self.d, name + ".html")
        Path(p).write_text(f"<html><head><title>t</title></head><body>{body}</body></html>")
        return "file://" + p

    def test_visible_words_are_boxed_from_the_saved_copy(self):
        url = self.page("ok", '<p>Total due $1,791.00</p><script>document.body.append("$9,999.00")</script>')
        rec = self.rec(spot("web", url, "--find", "$1,791.00", "--out", os.path.join(self.d, "ev")))
        copy = Path(self.d, "ev", rec["copy"]).read_text()
        self.assertIn("$1,791.00", copy)
        self.assertNotIn("<script>", copy)
        self.assertEqual(rec["checks"][0]["result"], "pass")

    def test_hidden_title_and_partial_words_are_refused(self):
        for name, body, find in [("hidden", '<p>$9,999.00</p><div style="display:none">$1,791.00</div>', "$1,791.00"),
                                 ("partial", "<p>Contract value $1,791,000 a year</p>", "$1,791"),
                                 ("attr", '<p title="$1,791.00">nothing here</p>', "$1,791.00")]:
            r = spot("web", self.page(name, body), "--find", find, "--out", os.path.join(self.d, "ev"))
            self.assertEqual(r.returncode, 2, (name, r.stdout))
        self.assertFalse(os.path.exists(os.path.join(self.d, "ev")))


@unittest.skipUnless(HAS_PDF and HAS_OCR, "needs poppler and tesseract")
class CheckSources(Base):
    def setUp(self):
        super().setUp()
        for f in ("invoice.pdf", "estimate.xlsx"):
            shutil.copy(os.path.join(EX, f), self.d)
        self.ev = os.path.join(self.d, "ev")
        self.rec(spot("pdf", os.path.join(self.d, "invoice.pdf"), "--find", "$1,791.00", "--out", self.ev, "--id", "p"))
        self.rec(spot("sheet", os.path.join(self.d, "estimate.xlsx"), "--cell", "E5", "--out", self.ev, "--id", "s"))

    def check(self):
        return run(os.path.join(S, "check_sources.py"), self.ev)

    def edit(self, name, **changes):
        p = os.path.join(self.ev, name + ".json")
        rec = jload(p)
        for k, v in changes.items():
            if v is None:
                rec.pop(k, None)
            else:
                rec[k] = v
        jsave(rec, p)

    def test_clean_records_pass_and_the_check_is_logged(self):
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout)
        rows = [json.loads(x) for x in Path(self.ev, "checks.jsonl").read_text().splitlines()]
        self.assertEqual({x["result"] for x in rows}, {"PASS"})

    def test_changed_source_is_stale(self):
        import openpyxl
        wb = openpyxl.load_workbook(os.path.join(self.d, "estimate.xlsx"))
        wb["Estimate"]["A1"] = "Row"
        wb.save(os.path.join(self.d, "estimate.xlsx"))
        self.assertIn("STALE", self.check().stdout)

    def test_repainted_picture_with_a_new_fingerprint_is_caught(self):
        from PIL import Image, ImageDraw
        import hashlib
        p = os.path.join(self.ev, "p.png")
        im = Image.open(p).convert("RGB")
        ImageDraw.Draw(im).rectangle([200, 300, 400, 340], fill=(255, 255, 255))
        im.save(p)
        self.edit("p", picture_sha256=hashlib.sha256(Path(p).read_bytes()).hexdigest())
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not match a fresh picture", r.stdout)

    def test_value_swapped_to_another_number_on_the_page_is_caught(self):
        self.edit("p", value_as_read="$582.00", searched_for="$582.00")
        r = self.check()
        self.assertEqual(r.returncode, 1)
        self.assertIn("MOVED", r.stdout)

    def test_a_real_matching_picture_outside_the_record_folder_still_fails(self):
        shutil.copy(os.path.join(self.ev, "p.png"), os.path.join(self.d, "outside.png"))
        os.symlink(os.path.join(self.d, "outside.png"), os.path.join(self.ev, "link.png"))
        for pic in ("../outside.png", os.path.join(self.d, "outside.png"), "link.png"):
            self.edit("p", picture=pic)
            r = self.check()
            self.assertEqual(r.returncode, 1, pic)
            self.assertIn("BAD", r.stdout)

    def test_picture_outside_the_folder_unknown_kind_and_missing_fields_fail(self):
        for change, word in [({"picture": "/etc/hostname"}, "BAD"), ({"kind": "row"}, "UNCHECKED"), ({"picture_sha256": None}, "BAD")]:
            self.setUp()
            self.edit("p", **change)
            r = self.check()
            self.assertEqual(r.returncode, 1, change)
            self.assertIn(word, r.stdout)


class Status(Base):
    def status(self, why):
        env = {**ENV, "SOURCE_PROOF_STATE": self.d}
        return run(os.path.join(S, "status.py"), "--doing", "Pricing the office chairs", "--will", "Nothing is sent anywhere",
                   "--why", why, "--session", "abcdef12", env=env, cwd=ROOT)

    def test_a_why_must_name_something_that_can_be_opened(self):
        for weak in ("Trust me, I am 100 percent sure", "It was checked and tested", "Gut feeling and/or vibes",
                     "see ~ and / for proof", "it is in nowhere/missing.pdf"):
            self.assertNotEqual(self.status(weak).returncode, 0, weak)
        for good in ("Unit price from examples/invoice.pdf page 1", "Rates at https://example.com/rates.html",
                     "examples/evidence/invoice-total.json:3 matches"):
            self.assertEqual(self.status(good).returncode, 0, good)
        row = json.loads(Path(self.d, "status", "abcdef12.jsonl").read_text().splitlines()[-1])
        self.assertEqual(row["proof"], "examples/evidence/invoice-total.json")
        self.assertNotEqual(self.status("x " * 400 + "examples/invoice.pdf").returncode, 0)


class Dashboard(Base):
    def setUp(self):
        super().setUp()
        import agent_sources
        self.src = agent_sources
        self.ev = os.path.join(self.d, "ev")
        os.makedirs(self.ev)
        shutil.copy(os.path.join(EX, "evidence", "invoice-total.png"), os.path.join(self.ev, "good.png"))
        Path(self.ev, "fake.png").write_text("SECRET=1\n")
        os.symlink("/etc/hostname", os.path.join(self.ev, "link.png"))
        # a real PNG that sits outside the record folder must never be served either
        outside = os.path.join(self.d, "outside.png")
        shutil.copy(os.path.join(self.ev, "good.png"), outside)
        os.symlink(outside, os.path.join(self.ev, "pnglink.png"))
        pics = {"good": "good.png", "abs": "/etc/hostname", "dots": "../../../../etc/hostname", "link": "link.png", "fake": "fake.png",
                "png-abs": outside, "png-dots": "../outside.png", "png-link": "pnglink.png"}
        lines = []
        for i, (name, pic) in enumerate(pics.items()):
            Path(self.ev, name + ".json").write_text(json.dumps({"kind": "pdf", "source": "../x.pdf", "picture": pic}))
            lines.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": "Bash",
                                                                       "input": {"command": "grep spot.py notes"}}]}})
            lines.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}",
                                                                  "content": json.dumps({"record": os.path.join(self.ev, name + ".json")})}]}})
        self.tp = Path(self.d, "0123abcd-0000-0000-0000-000000000009.jsonl")
        self.tp.write_text("".join(json.dumps(x) + "\n" for x in lines) + "[]\n42\nnot json\n")

    def test_only_a_real_png_inside_the_record_folder_is_served(self):
        data = self.src.session_sources(self.tp)
        served = {os.path.basename(p["record"]): self.src.picture_path(self.tp, p["n"]) for p in data["pictures"]}
        self.assertTrue(served.pop("good.json").endswith("good.png"))
        self.assertEqual(set(served.values()), {None})
        self.assertIsNone(self.src.find_transcript("../../etc/passwd"))

    def test_main_agent_status_wins_over_a_helper(self):
        old = self.src.STATE
        self.src.STATE = Path(self.d, "state")
        try:
            (self.src.STATE / "status").mkdir(parents=True)
            rows = [{"ts": "2026-01-01T10:00:00+00:00", "doing": "main agent pricing", "who": ""},
                    {"ts": "2026-01-01T10:05:00+00:00", "doing": "helper reading", "who": "helper: rates"}, 42]
            Path(self.src.STATE, "status", "abcd1234.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            self.assertEqual(self.src.status_from_file("abcd1234")["doing"], "main agent pricing")
        finally:
            self.src.STATE = old

    def test_board_refuses_other_host_names_and_wants_a_key_off_this_machine(self):
        import board
        h = board.Handler.__new__(board.Handler)
        h.headers = {"Host": "attacker.example:7900"}
        self.assertFalse(h.host_ok())
        h.headers = {"Host": "127.0.0.1:7900"}
        self.assertTrue(h.host_ok())
        board.Handler.token = "k" * 24
        try:
            h.headers = {}
            self.assertFalse(h.token_ok("")[0])
            self.assertTrue(h.token_ok("token=" + "k" * 24)[0])
            h.headers = {"Cookie": "sp_board=" + "k" * 24}
            self.assertTrue(h.token_ok("")[0])
        finally:
            board.Handler.token = None
        self.assertTrue(board.is_loopback("127.0.0.1"))
        self.assertFalse(board.is_loopback("0.0.0.0"))

    @unittest.skipUnless(HAS_CHROME, "needs Chrome or Chromium")
    def test_the_page_draws_a_chat_in_a_real_browser(self):
        import socket, spot, urllib.request
        proj = Path(self.d, "projects", "-demo")
        proj.mkdir(parents=True)
        sid = "0123abcd-0000-0000-0000-00000000000a"
        line = {"type": "user", "timestamp": "2026-01-01T10:00:00Z", "cwd": "/work", "message": {"content": "Price the blue chairs"}}
        use = {"type": "assistant", "timestamp": "2026-01-01T10:01:00Z", "cwd": "/work",
               "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Agent", "input": {"description": "count chairs"}}]}}
        Path(proj, sid + ".jsonl").write_text(json.dumps(line) + "\n" + json.dumps(use) + "\n")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {**ENV, "SOURCE_PROOF_PROJECTS": str(Path(self.d, "projects")), "SOURCE_PROOF_STATE": str(Path(self.d, "state"))}
        srv = subprocess.Popen([sys.executable, os.path.join(S, "board.py"), "--port", str(port), "--days", "100000"], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/api/sessions", timeout=1)
                    break
                except OSError:
                    __import__("time").sleep(0.2)
            dom = spot.chrome(["--virtual-time-budget=8000", "--dump-dom", f"http://127.0.0.1:{port}/#{sid}"], "load the dashboard")
        finally:
            srv.terminate()
            srv.wait()
        self.assertIn("Price the blue chairs", dom)
        self.assertIn("1 helper · ", dom)


class Privacy(Base):
    """Made-up private words; every leak below must be found, and a clean folder must pass."""

    def setUp(self):
        super().setUp()
        self.words = os.path.join(tempfile.mkdtemp(), "words.txt")
        Path(self.words).write_text("Acme Hidden Client\nZorblatt\n")

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(os.path.dirname(self.words), ignore_errors=True)

    def check(self, path, *extra):
        return run(os.path.join(S, "privacy_check.py"), path, "--words", self.words, *extra)

    def case(self, name):
        p = os.path.join(self.d, name)
        os.makedirs(p)
        return p

    def test_every_planted_leak_is_found(self):
        at, dot = "@", "."
        plants = {
            "file-name": lambda p: Path(p, "Zorblatt-invoice.txt").write_text("nothing"),
            "folder-name": lambda p: (os.makedirs(os.path.join(p, "Acme Hidden Client")), Path(p, "Acme Hidden Client", "a.txt").write_text("x")),
            "split-and-slug": lambda p: Path(p, "a.md").write_text("built for Acme\nHidden Client and acme-hidden-client"),
            "web-address": lambda p: Path(p, "a.md").write_text("see https://zorblattstudios" + dot + "com/pricing"),
            "email": lambda p: Path(p, "a.md").write_text("mail jo" + at + "realcompany" + dot + "io"),
            "phone": lambda p: Path(p, "a.md").write_text("call +1 " + "(801) 555" + "-0100"),
            "ipv6": lambda p: Path(p, "a.md").write_text("host " + ":".join(["fd7a", "115c", "a1e0", "", "1234"])),
            "private-ip": lambda p: Path(p, "a.md").write_text("server 192.168" + ".001.010"),
            "home-path": lambda p: Path(p, "a.json").write_text('{"p": "C:\\\\Users\\\\' + 'jordan\\\\x"}'),
            "secret": lambda p: Path(p, "a.env").write_text("KEY=sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0"),
            "base64": lambda p: Path(p, "a.md").write_text("blob " + __import__("base64").b64encode(b"for Acme Hidden Client only").decode()),
            "zip": lambda p: zipfile.ZipFile(os.path.join(p, "a.zip"), "w").writestr("notes.txt", "Zorblatt"),
            "docx-split-runs": lambda p: zipfile.ZipFile(os.path.join(p, "a.docx"), "w").writestr(
                "word/document.xml", "<w:p><w:r><w:t>Acme Hid</w:t></w:r><w:r><w:t>den Client</w:t></w:r></w:p>"),
            "symlink": lambda p: os.symlink("/" + "home/" + "jordan/notes", os.path.join(p, "link")),
            "unreadable-pdf": lambda p: Path(p, "a.pdf").write_bytes(b"%PDF-1.4 broken"),
        }
        for name, plant in plants.items():
            p = self.case(name)
            plant(p)
            r = self.check(p)
            self.assertEqual(r.returncode, 1, (name, r.stdout))
            self.assertIn("FOUND", r.stdout, name)

    def test_git_history_photo_location_and_words_in_pictures_are_found(self):
        from PIL import Image, ImageDraw, ImageFont
        p = self.case("git")
        Path(p, "a.txt").write_text("Zorblatt pricing\n")
        g = ["git", "-C", p, "-c", "user.name=x", "-c", "user.email=x" + "@example.com"]
        subprocess.run(["git", "init", "-q", p], check=True)
        subprocess.run(g + ["add", "a.txt"], check=True)
        subprocess.run(g + ["commit", "-qm", "one"], check=True)
        Path(p, "a.txt").write_text("clean\n")
        subprocess.run(g + ["commit", "-qam", "two"], check=True)
        r = self.check(p)
        self.assertIn("every commit", r.stdout)
        q = self.case("gps")
        im = Image.new("RGB", (60, 40), "white")
        ex = Image.Exif()
        gps = ex.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", (40.0, 30.0, 0.0), "W", (111.0, 50.0, 0.0)
        im.save(os.path.join(q, "photo.jpg"), exif=ex)
        self.assertIn("photo location", self.check(q).stdout)
        if HAS_OCR:
            w = self.case("ocr")
            im = Image.new("RGB", (700, 120), "white")
            try:
                f = ImageFont.truetype("DejaVuSans.ttf", 48)
            except OSError:
                f = ImageFont.load_default()
            ImageDraw.Draw(im).text((20, 30), "Zorblatt", fill="black", font=f)
            im.save(os.path.join(w, "shot.png"))
            self.assertIn("words in the picture", self.check(w).stdout)

    def test_clean_folder_passes_and_a_missing_list_never_does(self):
        p = self.case("clean")
        Path(p, "a.md").write_text("Nothing to see here. Contact: someone" + "@example.com\n")
        Path(p, "a.py").write_text("+@unittest.skipUnless(True, 'a decorator after a diff mark is not an email')\n")
        subprocess.run(["git", "init", "-q", p], check=True)
        Path(p, ".git", "hooks", "words.sample").write_text("Zorblatt\n")
        self.assertEqual(self.check(p).returncode, 0, self.check(p).stdout)
        Path(p, ".git", "hooks", "pre-commit").write_text("Zorblatt\n")
        self.assertEqual(self.check(p).returncode, 1)
        os.remove(os.path.join(p, ".git", "hooks", "pre-commit"))
        self.assertEqual(run(os.path.join(S, "privacy_check.py"), p, "--words", os.path.join(self.d, "nope.txt")).returncode, 2)
        Path(self.words).write_text("# nothing yet\n")
        r = self.check(p)
        self.assertEqual(r.returncode, 1)
        self.assertIn("FAIL", r.stdout)
        Path(self.words).write_text("Zorblatt\n")
        shutil.copy(self.words, p)
        self.assertIn("inside the folder", run(os.path.join(S, "privacy_check.py"), p, "--words", os.path.join(p, "words.txt")).stdout)


if __name__ == "__main__":
    unittest.main()
