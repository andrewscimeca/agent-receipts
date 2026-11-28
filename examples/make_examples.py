#!/usr/bin/env python3
"""Rebuild the example files and their source pictures. Every value here is made up.

    python3 examples/make_examples.py

Writes examples/invoice.pdf (from invoice.html), examples/estimate.xlsx, and the
pictures + records in examples/evidence/. Records keep their source path relative to
their own folder, and every time is written in UTC so no local time zone ends up in the
examples. The total in estimate.xlsx is a real =SUM formula with its saved result.
"""
import json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SPOT = os.path.join(ROOT, "scripts", "spot.py")


def browser():
    for b in ("google-chrome", "chromium", "chromium-browser"):
        if shutil.which(b):
            return shutil.which(b)
    sys.exit("needs google-chrome or chromium to print the example PDF")


def save_with_result(xlsx, tab, cell, value):
    """Write the formula's saved result into the file, as a spreadsheet program does when it saves.
    openpyxl keeps formulas but never calculates them."""
    import re, zipfile
    tmp = xlsx + ".part"
    with zipfile.ZipFile(xlsx) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item)
            if item.filename == "xl/worksheets/sheet1.xml":
                data, n = re.subn(rb'(<c r="' + cell.encode() + rb'"[^>]*>\s*<f>[^<]*</f>)\s*(<v\s*/>|<v>\s*</v>)?', rb"\1<v>" + str(value).encode() + rb"</v>", data)
                assert n == 1, "formula cell not found"
            zout.writestr(item, data)
    os.replace(tmp, xlsx)


def main():
    if os.environ.get("TZ") != "UTC":  # rerun under UTC so the pictures carry no local time zone
        os.execve(sys.executable, [sys.executable, *sys.argv], {**os.environ, "TZ": "UTC"})
    pdf = os.path.join(HERE, "invoice.pdf")
    subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", "file://" + os.path.join(HERE, "invoice.html")], capture_output=True, timeout=90)
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Estimate"
    for r in [("Line", "Item", "Qty", "Unit price", "Amount"), (1, "Printer paper, case", 12, 48.50, 582.0),
              (2, "Office chair", 6, 189.00, 1134.0), (3, "Delivery", 1, 75, 75.0), (None, "Total", None, None, "=SUM(E2:E4)")]:
        ws.append(r)
    for row in range(2, 6):
        ws[f"E{row}"].number_format = '"$"#,##0.00'
    xlsx = os.path.join(HERE, "estimate.xlsx")
    wb.save(xlsx)
    save_with_result(xlsx, "Estimate", "E5", 1791)

    ev = os.path.join(HERE, "evidence")
    os.makedirs(ev, exist_ok=True)
    for name in os.listdir(ev):  # records are never overwritten, so the example ones are rebuilt from nothing
        if name.endswith((".json", ".png", ".jsonl")):
            os.remove(os.path.join(ev, name))
    subprocess.run([sys.executable, SPOT, "pdf", pdf, "--find", "$1,791.00", "--out", ev, "--id", "invoice-total"], check=True)
    subprocess.run([sys.executable, SPOT, "sheet", xlsx, "--tab", "Estimate", "--cell", "E5", "--out", ev, "--id", "estimate-total"], check=True)
    for rid in ("invoice-total", "estimate-total"):
        p = os.path.join(ev, f"{rid}.json")
        rec = json.load(open(p))
        rec["source"] = os.path.relpath(rec["source"], ev)
        json.dump(rec, open(p, "w"), indent=2)


if __name__ == "__main__":
    main()
