#!/usr/bin/env python3
"""Build made-up agent chats, start board.py on them, and save examples/board.png.

    python3 examples/make_board_demo.py

Nothing here reads your real chats: the dashboard is pointed at a throwaway folder
(SOURCE_PROOF_PROJECTS), a throwaway status folder (SOURCE_PROOF_STATE) and a made-up
home folder, and the two source pictures are taken fresh inside that made-up project.
Takes the picture with Playwright when it is installed, else with Chrome or Chromium.
"""
import datetime, json, os, shutil, subprocess, sys, tempfile, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PORT = 7911
SID = "7d3f2a10-5c4e-4b8a-9f21-0a6e3c9b1d42"


def line(kind, blocks, ts, cwd):
    return json.dumps({"type": kind, "timestamp": ts, "cwd": cwd, "message": {"content": blocks}}) + "\n"


def build(base):
    """A made-up project under a made-up home folder. Its two source pictures are taken now, by spot.py,
    from copies of the example files, so the chat, the pictures and the status line share one clock."""
    home = os.path.join(base, "home")
    work = os.path.join(home, "office-quote")
    projects, state = os.path.join(base, "projects"), os.path.join(base, "state")
    proj = os.path.join(projects, "-office-quote")
    for d in (os.path.join(work, "suppliers"), os.path.join(work, "requests"), proj, os.path.join(state, "status")):
        os.makedirs(d)
    shutil.copy(os.path.join(HERE, "invoice.pdf"), os.path.join(work, "suppliers", "invoice.pdf"))
    shutil.copy(os.path.join(HERE, "estimate.xlsx"), os.path.join(work, "estimate.xlsx"))
    open(os.path.join(work, "requests", "order-request.md"), "w").write("6 office chairs, 12 cases of paper, delivered.\n")
    env = {**os.environ, "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1"}
    spot = os.path.join(ROOT, "scripts", "spot.py")
    spot_cmd = "python3 ~/.claude/skills/source-proof/scripts/spot.py"
    reads = [(["pdf", "suppliers/invoice.pdf", "--find", "$1,791.00"], "invoice-total", "Take a picture of the invoice total"),
             (["sheet", "estimate.xlsx", "--tab", "Estimate", "--cell", "E5"], "estimate-total", "Take a picture of the estimate total cell")]
    results = []
    for args, rid, _ in reads:
        r = subprocess.run([sys.executable, spot, *args, "--out", "evidence", "--id", rid], cwd=work, env=env,
                           capture_output=True, text=True, check=True)
        results.append(r.stdout)
        rec_path = os.path.join(work, "evidence", rid + ".json")
        rec = json.load(open(rec_path))
        rec["source"] = os.path.relpath(rec["source"], os.path.join(work, "evidence"))
        json.dump(rec, open(rec_path, "w"), indent=2)
    check = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "check_sources.py"), "evidence"], cwd=work, env=env,
                           capture_output=True, text=True)
    assert check.returncode == 0, check.stdout
    read_at = [datetime.datetime.fromisoformat(json.load(open(os.path.join(work, "evidence", rid + ".json")))["read_at"])
               for _, rid, _ in reads]
    now = datetime.datetime.now(datetime.timezone.utc)
    # steps 0-3 come a few minutes before the first read, 4 and 5 are the reads themselves, 6-10 lead up to now
    when = {k: read_at[0] - datetime.timedelta(minutes=4 - k) for k in range(4)}
    when.update({4: read_at[0], 5: read_at[1]})
    when.update({k: now - datetime.timedelta(seconds=2 * (10 - k)) for k in range(6, 11)})
    ts = lambda k: when[k].astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    n = [0]

    def call(name, inp, k, result=None):
        n[0] += 1
        out = line("assistant", [{"type": "tool_use", "id": f"t{n[0]}", "name": name, "input": inp}], ts(k), work)
        if result is not None:
            out += line("user", [{"type": "tool_result", "tool_use_id": f"t{n[0]}", "content": result}], ts(k), work)
        return out

    chat = line("user", "Price the office chair order for Sample Customer and show me where every number came from", ts(0), work)
    chat += call("Read", {"file_path": os.path.join(work, "requests", "order-request.md")}, 1)
    chat += call("Read", {"file_path": os.path.join(work, "suppliers", "invoice.pdf")}, 2)
    chat += call("Grep", {"pattern": "Office chair", "path": os.path.join(work, "suppliers")}, 3)
    for (args, rid, desc), res, k in zip(reads, results, (4, 5)):
        chat += call("Bash", {"command": f"{spot_cmd} {' '.join(repr(a) if '$' in a else a for a in args)} --out evidence --id {rid}",
                              "description": desc}, k, res)
    chat += call("Bash", {"command": "python3 ~/.claude/skills/source-proof/scripts/check_sources.py evidence",
                          "description": "Re-check both sources before quoting"}, 6, check.stdout)
    chat += call("Agent", {"description": "Check the delivery charge against the carrier rate sheet", "subagent_type": "Explore"}, 7)
    chat += call("WebFetch", {"url": "https://example.com/"}, 8)
    chat += call("Write", {"file_path": os.path.join(work, "out", "quote.json")}, 9)
    chat += call("Edit", {"file_path": os.path.join(work, "out", "quote.md")}, 10)
    open(os.path.join(proj, f"{SID}.jsonl"), "w").write(chat)
    open(os.path.join(state, "status", f"{SID}.jsonl"), "w").write(json.dumps({
        "ts": ts(10).replace("Z", "+00:00"), "doing": "Writing the quote for 6 office chairs and 12 cases of paper",
        "will_happen": "Writes out/quote.json and out/quote.md; nothing is sent to the customer",
        "why_right": "Totals read from suppliers/invoice.pdf page 1 and estimate.xlsx cell E5, both pictured; check_sources.py 2 of 2 pass",
        "proof": "suppliers/invoice.pdf", "who": "", "cwd": work}) + "\n")
    support = os.path.join(home, "support")
    other = line("user", "Summarize this week's support tickets by product", ts(2), support)
    other += line("assistant", [{"type": "tool_use", "id": "s1", "name": "Read", "input": {"file_path": os.path.join(support, "tickets.csv")}}],
                  ts(3), support)
    p2 = os.path.join(projects, "-support")
    os.makedirs(p2)
    open(os.path.join(p2, "2b8e6c1d-9a04-4f3e-8d55-71c0e2f4a9b3.jsonl"), "w").write(other)
    for f, k in ((os.path.join(proj, f"{SID}.jsonl"), 10), (os.path.join(p2, "2b8e6c1d-9a04-4f3e-8d55-71c0e2f4a9b3.jsonl"), 3)):
        os.utime(f, (when[k].timestamp(), when[k].timestamp()))
    return projects, state, home


def shoot(url, out):
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_context(viewport={"width": 1400, "height": 1000}, timezone_id="UTC", locale="en-US").new_page()
            pg.goto(url)
            pg.wait_for_selector(".pic img")
            pg.wait_for_timeout(1500)
            pg.screenshot(path=out)
            b.close()
        return
    except ImportError:
        pass
    for exe in ("google-chrome", "chromium", "chromium-browser"):
        if shutil.which(exe):
            profile = tempfile.mkdtemp(prefix="demo-", dir="/tmp" if os.path.isdir("/tmp") else None)
            try:
                subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1400,1000",
                                "--password-store=basic", "--use-mock-keychain", f"--user-data-dir={profile}",
                                "--virtual-time-budget=6000", f"--screenshot={out}", url], capture_output=True, timeout=90,
                               env={**os.environ, "TZ": "UTC"})
            finally:
                shutil.rmtree(profile, ignore_errors=True)
            return
    sys.exit("needs Playwright, Chrome or Chromium to take the picture")


def main():
    base = tempfile.mkdtemp()
    try:
        projects, state, home = build(base)
        env = {**os.environ, "SOURCE_PROOF_PROJECTS": projects, "SOURCE_PROOF_STATE": state, "TZ": "UTC", "HOME": home,
               "PYTHONDONTWRITEBYTECODE": "1"}
        srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "scripts", "board.py"), "--port", str(PORT)],
                               cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/sessions", timeout=1)
                    break
                except OSError:
                    time.sleep(0.2)
            shoot(f"http://127.0.0.1:{PORT}/#{SID}", os.path.join(HERE, "board.png"))
        finally:
            srv.terminate()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("wrote", os.path.join("examples", "board.png"))


if __name__ == "__main__":
    main()
