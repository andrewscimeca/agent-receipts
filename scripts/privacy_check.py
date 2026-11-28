#!/usr/bin/env python3
"""privacy_check.py: check a folder for your private information before you share or publish it.

    privacy_check.py [PATH ...] [--words FILE] [--show]

PATH defaults to this skill's own folder. Exit code 0 only when nothing is found, every
file was read, and your private words list was loaded and not empty.

It is a pattern check, not a proof: it finds what it knows to look for, so put every name
you care about in your words list, and still read what you publish.

What it looks for:
  - your private words: one per line in ~/.config/source-proof/private-words.txt (or --words,
    or $SOURCE_PROOF_PRIVATE_WORDS). Names, companies, clients, products, places, domains.
    A multi-word entry also matches when its words are split across lines or joined by
    nothing, a dash, a dot or an underscore ("Acme Hidden" finds acme-hidden and acmehidden).
    Short ALL-CAPS entries match case-sensitively. Lines starting "re:" are regular expressions.
    Keep this file OUT of anything you publish; the check fails if it finds it inside.
  - this machine's identity: login name, home folder, host name, git user name and email
  - email addresses (except example.com/.org/.net, GitHub noreply, git@github.com),
    phone numbers, home-folder paths, private, link-local and Tailscale IP addresses (v4 and v6),
    photo GPS locations, and the shapes of common secret keys and tokens

Where it looks:
  - every file and folder NAME, and every file's contents, including __pycache__ and other
    folders tools create (they get zipped and uploaded too)
  - text in UTF-8 or UTF-16, also after undoing HTML entities, %-encoding and base64
  - zip-based files (docx, xlsx, pptx, odt, jar, zip) member by member, gzip, bz2, xz and tar
  - PDFs: the text, the document fields, the raw and unpacked streams (annotations, custom
    fields, hidden text), and the words on each page by OCR
  - pictures (png, jpg, gif, webp, bmp, tiff, ico, and pictures inside other files): every
    metadata field including EXIF, XP and GPS, and the words in the picture by OCR (tesseract),
    at normal size, enlarged, and turned sideways
  - git: every commit's author, message and changes (including deleted files), branch and tag
    names, tag messages, stashes, remotes, config and reflogs. Objects no longer reachable from
    any branch are not read: publish from a fresh clone.
A file it cannot read, a symbolic link, or a special file is a finding, never a silent pass.
"""
import argparse, base64, binascii, bz2, getpass, html, io, ipaddress, lzma, os, re, shutil, socket, stat, subprocess
import sys, tarfile, tempfile, urllib.parse, zipfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
MAX_BYTES = 200 * 2**20
MAX_DEPTH = 4
MAX_PDF_OCR_PAGES = 300

EMAIL = re.compile(r"[A-Za-z0-9._%+-]*[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")  # a name part needs a letter or digit
SAFE_EMAIL = re.compile(r"@(example\.(com|org|net)|users\.noreply\.github\.com)$|^git@(github|gitlab|bitbucket)\.(com|org)$", re.I)
PHONES = [
    re.compile(r"(?<![\w.+-])(?:\+?1[\s.-]?)?\(?[2-9]\d{2}\)?[\s.-]?[2-9]\d{2}[\s.-]?\d{4}(?![\w])"),
    re.compile(r"(?<![\w+])\+(?!1[\s.(-]?\d)\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}(?![\w])"),
]
HOMEPATH = re.compile(r"(?:/home/|/Users/|[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/))([A-Za-z0-9._-]+)")
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.]|/\d)")
IPV6 = re.compile(r"(?<![\w:])([0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7})(?![\w:])")
SECRETS = [
    ("secret key", re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{30,}|gh[ousr]_[A-Za-z0-9]{30,}"
                              r"|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{30,}|tskey-[a-z]+-[A-Za-z0-9-]{10,}"
                              r"|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|xox[abposr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|ya29\.[A-Za-z0-9_-]{20,}"
                              r"|npm_[A-Za-z0-9]{30,}|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,})")),
    ("secret key", re.compile(r"(?i)aws_secret_access_key\s*[=:]\s*['\"]?[A-Za-z0-9/+]{40}")),
    ("webhook URL", re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+|https://discord(?:app)?\.com/api/webhooks/\d+/[\w-]+")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("token", re.compile(r"\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}")),
    ("password in a URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:[^\s@/]{3,}@[\w.-]+")),
]
PLACEHOLDER_USERS = {"user", "you", "me", "name", "username", "runner", "<user>", "your-name", "yourname", "example", "x"}
PIC_MAGIC = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"BM", b"II*\x00", b"MM\x00*", b"\x00\x00\x01\x00")
DOMAIN = re.compile(r"(?<![\w.-])((?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,24})(?![\w-])")
B64 = re.compile(r"(?<![A-Za-z0-9+/=_-])([A-Za-z0-9+/_-]{24,}={0,2})(?![A-Za-z0-9+/=_-])")


# ---------------------------------------------------------------- rules

def glued_rule(entry):
    """A single private word glued to other letters inside a web address or email domain (acmestudios.com)."""
    if entry.startswith("re:") or " " in entry.strip() or len(entry) < 4:
        return None
    return re.compile(re.escape(entry), 0 if entry.isupper() and len(entry) <= 5 else re.I)


def word_rule(entry):
    """A plain entry matches as whole words; a multi-word entry also matches split or joined."""
    if entry.startswith("re:"):
        return re.compile(entry[3:], re.I)
    parts = entry.split()
    flags = 0 if (entry.isupper() and len(entry.replace(" ", "")) <= 5) else re.I
    body = r"[\s_.\-]*".join(re.escape(p) for p in parts)
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9])", flags)


def identity_words():
    out = set()
    for v in (getpass.getuser(), os.path.basename(os.path.expanduser("~")), socket.gethostname().split(".")[0]):
        if v and len(v) >= 3 and v.lower() not in PLACEHOLDER_USERS:
            out.add(v)
    for key in ("user.name", "user.email"):
        try:
            v = subprocess.run(["git", "config", "--global", key], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            v = ""
        if v:
            out.add(v)
            out.update(p for p in (v.split() if key == "user.name" else [v.split("@")[0]]) if len(p) >= 3)
    return out


def load_rules(words_file):
    explicit = words_file or os.environ.get("SOURCE_PROOF_PRIVATE_WORDS")
    path = os.path.abspath(os.path.expanduser(explicit or "~/.config/source-proof/private-words.txt"))
    if explicit and not os.path.isfile(path):
        print(f"ERROR: the private words file {path} does not exist", file=sys.stderr)
        sys.exit(2)
    rules, loaded = [], 0
    glued = []
    if os.path.isfile(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#"):
                try:
                    rules.append(("private word", word_rule(line)))
                    g = glued_rule(line)
                    if g:
                        glued.append(("private word in a web address", g))
                except re.error as e:
                    print(f"ERROR: bad regular expression in {path}: {line!r}: {e}", file=sys.stderr)
                    sys.exit(2)
                loaded += 1
    for w in identity_words():
        rules.append(("this machine's identity", word_rule(w)))
        g = glued_rule(w)
        if g:
            glued.append(("this machine's identity in a web address", g))
    return (rules, glued), (path if os.path.isfile(path) else None), loaded


# ---------------------------------------------------------------- the checker

class Checker:
    def __init__(self, rules, show):
        (self.rules, self.glued), self.show = rules, show
        self.findings, self.seen, self.how, self.files = [], set(), {}, 0

    def find(self, where, line, kind, match=""):
        key = (where, kind, match.lower())
        if key in self.seen:
            return
        self.seen.add(key)
        self.findings.append((where, line, kind, match))

    def read_as(self, how):
        self.how[how] = self.how.get(how, 0) + 1

    # ---- text

    def views(self, text):
        out = [text]
        if "&" in text:
            out.append(html.unescape(text))
        if "%" in text:
            out.append(urllib.parse.unquote(text))
        if "<" in text and ">" in text:
            t = html.unescape(text)
            out.append(re.sub(r"<[^>]+>", "", t))
            out.append(re.sub(r"<[^>]+>", " ", t))
        return list(dict.fromkeys(out))

    def scan_text(self, where, text, depth=0):
        for view in self.views(text):
            self._patterns(where, view)
        if depth < MAX_DEPTH:
            for m in B64.finditer(text):
                blob = m.group(1)
                for decode in (base64.b64decode, base64.urlsafe_b64decode):
                    try:
                        data = decode(blob + "=" * (-len(blob) % 4))
                    except (binascii.Error, ValueError):
                        continue
                    if data.startswith((b"%PDF", b"PK\x03\x04", b"\x1f\x8b")) or data.startswith(PIC_MAGIC) or data[8:12] == b"WEBP":
                        self.scan_bytes(where + " [base64]", data, depth + 1)
                    elif data and sum(32 <= c < 127 or c in (9, 10, 13) for c in data) / len(data) > 0.9:
                        self.scan_text(where + " [base64]", data.decode("utf-8", "replace"), depth + 1)
                    break

    def _patterns(self, where, text):
        def line_of(i):
            return text.count("\n", 0, i) + 1
        for kind, rx in self.rules:
            for m in rx.finditer(text):
                self.find(where, line_of(m.start()), kind, m.group(0))
        for m in DOMAIN.finditer(text):
            for kind, rx in self.glued:
                g = rx.search(m.group(1))
                if g:
                    self.find(where, line_of(m.start()), kind, m.group(1))
        for m in EMAIL.finditer(text):
            if not SAFE_EMAIL.search(m.group(0)):
                self.find(where, line_of(m.start()), "email address", m.group(0))
        for rx in PHONES:
            for m in rx.finditer(text):
                if 10 <= len(re.sub(r"\D", "", m.group(0))) <= 15:
                    self.find(where, line_of(m.start()), "phone number", m.group(0))
        for m in HOMEPATH.finditer(text):
            if m.group(1).lower() not in PLACEHOLDER_USERS:
                self.find(where, line_of(m.start()), "home folder path", m.group(0))
        for m in IPV4.finditer(text):
            parts = m.group(1).split(".")
            if any(int(p) > 255 for p in parts) or parts[-1] in ("0", "00", "000"):
                continue
            ip = ipaddress.ip_address(".".join(str(int(p)) for p in parts))
            if (ip.is_private and not ip.is_loopback) or ip.is_link_local or ip in ipaddress.ip_network("100.64.0.0/10"):
                self.find(where, line_of(m.start()), "private network address", m.group(1))
        for m in IPV6.finditer(text):
            cand = m.group(1)
            if "::" not in cand and cand.count(":") < 7:
                continue
            if not re.search(r"[0-9A-Fa-f]{3,4}", cand) or len([g for g in cand.split(":") if g]) < 2:
                continue
            try:
                ip = ipaddress.IPv6Address(cand)
            except ValueError:
                continue
            if ip.is_loopback or ip.is_unspecified or ip in ipaddress.ip_network("2001:db8::/32"):
                continue
            self.find(where, line_of(m.start()), "IPv6 address", cand)
        for kind, rx in SECRETS:
            for m in rx.finditer(text):
                self.find(where, line_of(m.start()), kind, m.group(0))

    # ---- bytes of any kind, by what they are rather than what they are called

    def scan_bytes(self, where, data, depth=0):
        if depth > MAX_DEPTH:
            self.find(where, "", "nested too deep to read")
            return
        if data.startswith(b"%PDF"):
            return self.scan_pdf(where, data, depth)
        if data.startswith(PIC_MAGIC) or data[8:12] == b"WEBP":
            return self.scan_picture(where, data, depth)
        if data.startswith(b"PK\x03\x04") or data.startswith(b"PK\x05\x06"):
            return self.scan_zip(where, data, depth)
        for magic, opener, name in ((b"\x1f\x8b", lambda d: zlib.decompress(d, 47), "gzip"), (b"BZh", bz2.decompress, "bz2"),
                                    (b"\xfd7zXZ\x00", lzma.decompress, "xz")):
            if data.startswith(magic):
                try:
                    inner = opener(data)
                except Exception as e:
                    self.find(where, "", f"could not unpack {name}: {e}")
                    return
                self.read_as(f"unpacked {name}")
                return self.scan_bytes(where + f" [{name}]", inner, depth + 1)
        if len(data) > 262 and data[257:262] == b"ustar":
            return self.scan_tar(where, data, depth)
        self.scan_plain(where, data, depth)

    def scan_plain(self, where, data, depth):
        text = None
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16", "replace")
            self.read_as("text (UTF-16)")
        elif data[:2000].count(b"\x00") > len(data[:2000]) // 4 and len(data) > 3:
            even, odd = data[0::2].count(b"\x00"), data[1::2].count(b"\x00")
            if max(even, odd) > len(data) // 2 * 0.6:
                text = data.decode("utf-16-le" if odd > even else "utf-16-be", "replace")
                self.read_as("text (UTF-16)")
        if text is None:
            try:
                text = data.decode("utf-8")
                self.read_as("text")
            except UnicodeDecodeError:
                runs = [r.decode() for r in re.findall(rb"[\x20-\x7e\t]{4,}", data)]
                runs += [r.decode("utf-16-le") for r in re.findall(rb"(?:[\x20-\x7e]\x00){4,}", data)]
                text = "\n".join(runs)
                self.read_as("readable runs in a binary file")
        self.scan_text(where, text, depth)

    def scan_zip(self, where, data, depth):
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            members = z.infolist()
        except (zipfile.BadZipFile, OSError) as e:
            self.find(where, "", f"could not open as zip: {e}")
            return
        self.read_as("zip-based file, member by member")
        for info in members:
            self.scan_text(f"{where} > {info.filename} [name]", info.filename, depth + 1)
            if info.is_dir():
                continue
            try:
                inner = z.read(info)
            except Exception as e:
                self.find(f"{where} > {info.filename}", "", f"could not read: {e}")
                continue
            self.scan_bytes(f"{where} > {info.filename}", inner, depth + 1)

    def scan_tar(self, where, data, depth):
        try:
            t = tarfile.open(fileobj=io.BytesIO(data))
            members = t.getmembers()
        except tarfile.TarError as e:
            self.find(where, "", f"could not open as tar: {e}")
            return
        self.read_as("tar archive, member by member")
        for m in members:
            self.scan_text(f"{where} > {m.name} [name]", m.name + " " + (m.linkname or "") + " " + (m.uname or ""), depth + 1)
            if m.isfile():
                self.scan_bytes(f"{where} > {m.name}", t.extractfile(m).read(), depth + 1)

    def ocr(self, where, img, rotate=True):
        """The words in a picture: as is, enlarged, and turned sideways."""
        if not shutil.which("tesseract"):
            self.find(where, "", "cannot read the words in this picture: install tesseract, or remove the picture")
            return
        from PIL import Image
        img = img.convert("RGB")
        variants = [img]
        if img.width * img.height < 6_000_000:
            variants.append(img.resize((img.width * 2, img.height * 2), Image.LANCZOS))
        if rotate:
            variants += [img.rotate(90, expand=True), img.rotate(270, expand=True)]
        with tempfile.TemporaryDirectory() as td:
            for i, v in enumerate(variants):
                p = os.path.join(td, f"v{i}.png")
                v.save(p)
                r = subprocess.run(["tesseract", p, "-", "--psm", "3"], capture_output=True, text=True, timeout=300)
                if r.returncode != 0:
                    self.find(where, "", f"OCR failed: {(r.stderr.strip().splitlines() or ['tesseract error'])[-1]}")
                    return
                self.scan_text(where + " [words in the picture]", r.stdout, MAX_DEPTH)

    def scan_picture(self, where, data, depth):
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception as e:
            self.find(where, "", f"cannot open picture: {e}")
            return
        self.read_as("picture: every field and the words in it")
        fields = []
        for k, v in (im.info or {}).items():
            if isinstance(v, bytes):
                v = v.decode("utf-8", "replace")
            if isinstance(v, str):
                fields.append(f"{k}={v}")
        exif = im.getexif()
        ifds = [exif]
        for tag in (0x8769, 0xA005):
            try:
                ifds.append(exif.get_ifd(tag))
            except Exception:
                pass
        try:
            gps = exif.get_ifd(0x8825)
        except Exception:
            gps = {}
        if gps and (2 in gps or 4 in gps):
            self.find(where, "", "photo location (GPS)", f"{gps.get(1, '')} {gps.get(2, '')} {gps.get(3, '')} {gps.get(4, '')}".strip())
        for ifd in ifds:
            for tag, v in dict(ifd).items():
                if isinstance(v, bytes):
                    if 0x9C9B <= tag <= 0x9C9F:
                        v = v.decode("utf-16-le", "replace")
                    elif tag == 0x9286:
                        v = v[8:].decode("utf-16-le" if v[:8].startswith(b"UNICODE") else "utf-8", "replace")
                    else:
                        v = v.decode("utf-8", "replace")
                fields.append(str(v))
        self.scan_text(where + " [picture fields]", "\n".join(fields), depth + 1)
        frames = getattr(im, "n_frames", 1)
        for i in range(min(frames, 5)):
            try:
                im.seek(i)
            except EOFError:
                break
            self.ocr(where + (f" frame {i + 1}" if frames > 1 else ""), im.copy())

    def scan_pdf(self, where, data, depth):
        if not (shutil.which("pdftotext") and shutil.which("pdfinfo") and shutil.which("pdftoppm")):
            self.find(where, "", "cannot read PDFs: install poppler-utils (pdftotext, pdfinfo, pdftoppm)")
            return
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "doc.pdf")
            open(p, "wb").write(data)
            ok = True
            for cmd, label in ((["pdftotext", "-layout", p, "-"], "text"), (["pdfinfo", "-isodates", p], "document fields"),
                               (["pdfinfo", "-meta", p], "XMP fields")):
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                if r.returncode != 0:
                    self.find(where, "", f"could not read the PDF's {label}: {(r.stderr.strip().splitlines() or ['error'])[-1]}")
                    ok = False
                    continue
                self.scan_text(f"{where} [{label}]", r.stdout, depth + 1)
            raw = [data]
            for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
                try:
                    raw.append(zlib.decompress(m.group(1)))
                except zlib.error:
                    pass
            runs = []
            for chunk in raw:
                runs += [r.decode("latin-1") for r in re.findall(rb"[\x20-\x7e]{4,}", chunk)]
                runs += [r.decode("utf-16-be", "replace") for r in re.findall(rb"\xfe\xff((?:\x00[\x20-\x7e]){3,})", chunk)]
            strings = "\n".join(re.sub(r"\\(\d{3})", lambda x: chr(int(x.group(1), 8)), s) for s in runs)
            self.scan_text(f"{where} [raw and unpacked streams]", strings, MAX_DEPTH)
            if not ok:
                return
            info = subprocess.run(["pdfinfo", p], capture_output=True, text=True).stdout
            pages = int((re.search(r"^Pages:\s+(\d+)", info, re.M) or [0, 0])[1])
            if pages > MAX_PDF_OCR_PAGES:
                self.find(where, "", f"only the first {MAX_PDF_OCR_PAGES} of {pages} pages were read by OCR")
            from PIL import Image
            for n in range(1, min(pages, MAX_PDF_OCR_PAGES) + 1):
                base = os.path.join(td, f"p{n}")
                r = subprocess.run(["pdftoppm", "-r", "150", "-f", str(n), "-l", str(n), "-png", "-singlefile", p, base],
                                   capture_output=True, timeout=300)
                if r.returncode != 0:
                    self.find(where, "", f"could not draw page {n} to read its words")
                    continue
                self.ocr(f"{where} page {n}", Image.open(base + ".png"), rotate=False)
        self.read_as("PDF: text, fields, streams and the words on each page")

    # ---- the file system

    def scan_tree(self, root, words_path):
        root = os.path.abspath(root)
        base = os.path.dirname(root) if not os.path.isdir(root) or os.path.islink(root) else root
        if words_path and (words_path == root or words_path.startswith(root.rstrip(os.sep) + os.sep)):
            self.find(os.path.relpath(words_path, base), "", "your private words file is inside the folder being checked")
        if os.path.islink(root) or not os.path.isdir(root):
            self.scan_entry(root, base)
            return
        if os.path.isfile(os.path.join(root, ".git")):
            self.find(".git", "", "this folder's git history lives in another folder; check that repository too")
        for d, dirs, files in os.walk(root, followlinks=False):
            rel = os.path.relpath(d, base)
            if rel != ".":
                self.scan_text(rel + " [folder name]", rel)
            if os.path.basename(d) == ".git":
                self.scan_git(os.path.dirname(d), rel)
                dirs[:] = [x for x in dirs if x not in ("objects", "lfs")]
            for name in sorted(dirs):
                if os.path.islink(os.path.join(d, name)):
                    self.scan_entry(os.path.join(d, name), base)
            dirs[:] = sorted(x for x in dirs if not os.path.islink(os.path.join(d, x)))
            if os.path.basename(d) == "hooks" and os.path.basename(os.path.dirname(d)) == ".git":
                files = [f for f in files if not f.endswith(".sample")]  # git's own stock templates, never pushed
            for name in sorted(files):
                self.scan_entry(os.path.join(d, name), base)

    def scan_entry(self, path, base):
        rel = os.path.relpath(path, base)
        self.scan_text(rel + " [file name]", os.path.basename(path))
        try:
            st = os.lstat(path)
        except OSError as e:
            self.find(rel, "", f"could not read: {e.strerror}")
            return
        if stat.S_ISLNK(st.st_mode):
            target = os.readlink(path)
            self.find(rel, "", "symbolic link (not followed; it is published as this text)", target)
            self.scan_text(rel + " [link target]", target)
            return
        if not stat.S_ISREG(st.st_mode):
            self.find(rel, "", "special file (pipe, socket or device): not read")
            return
        if st.st_size > MAX_BYTES:
            self.find(rel, "", f"too large to read here ({st.st_size // 2**20} MB)")
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            self.find(rel, "", f"could not read: {e.strerror}")
            return
        self.files += 1
        self.scan_bytes(rel, data)

    def scan_git(self, repo, rel_git):
        where = rel_git + " (history)"

        def git(*args):
            r = subprocess.run(["git", "-C", repo, *args], capture_output=True, timeout=600)
            if r.returncode != 0:
                self.find(where, "", f"could not read git {args[0]}: {r.stderr.decode('utf-8', 'replace').strip()[:120]}")
                return ""
            return r.stdout.decode("utf-8", "replace")
        self.read_as("git history: authors, messages, every change, refs, stashes")
        self.scan_text(where + " [every commit]", git("log", "--all", "--reflog", "-p", "--binary", "--format=%H%n%an <%ae>%n%cn <%ce>%n%B"))
        self.scan_text(where + " [branches and tags]", git("for-each-ref", "--format=%(refname)%n%(taggername) %(taggeremail)%n%(contents)"))
        self.scan_text(where + " [stashes]", git("stash", "list", "-p"))


def mask(s, show):
    s = str(s)
    return s if show or len(s) <= 3 else s[:2] + "*" * min(len(s) - 2, 30)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=[SKILL])
    ap.add_argument("--words", help="your private words file (default ~/.config/source-proof/private-words.txt)")
    ap.add_argument("--show", action="store_true", help="print what was found in full (default: masked)")
    a = ap.parse_args()
    rules, words_path, loaded = load_rules(a.words)
    c = Checker(rules, a.show)
    for root in a.paths:
        if not os.path.lexists(root):
            c.find(root, "", "no such file or folder")
            continue
        c.scan_tree(root, words_path)
    print(f"Checked {c.files} files with {loaded} private words"
          + (f" from {words_path}" if words_path else "") + ", this machine's identity, and the built-in patterns.")
    for how, n in sorted(c.how.items()):
        print(f"  {n:5} read as {how}")
    if c.findings:
        print(f"\nFOUND {len(c.findings)}:")
        for f, n, kind, m in c.findings:
            print(f"  {f}{':' + str(n) if n else ''}  {kind}" + (f": {mask(m, a.show)}" if m else ""))
    if not words_path or not loaded:
        print("\nFAIL: " + ("no private words file at ~/.config/source-proof/private-words.txt" if not words_path else f"{words_path} is empty")
              + ". Put your names, companies, clients, products and places in it, one per line, then run this again.")
        sys.exit(1)
    if c.findings:
        sys.exit(1)
    print("\nPASS: none of your private words, this machine's identity, or the built-in patterns were found.")
    sys.exit(0)


if __name__ == "__main__":
    main()
