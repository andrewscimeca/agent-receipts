# agent-receipts

**Receipts for every number your AI agent uses.**

Grounding and citations for AI agents, with a screenshot of the exact spot each value came from. A skill for Claude Code (and plain instructions any agent can follow) that makes every number, price, date or fact an agent will act on (a price, a total, a figure in a report or something sent to a customer) carry its receipt: the record, the exact spot inside it, when it was read, a screenshot of that spot, and the check it passed. If it can't show that, it doesn't show the number. That stops the most expensive kind of AI hallucination: a confident, made-up figure.

- **Grounding:** an agent can only use a value it read from a real record, and the read refuses when the words are not really there.
- **Citations with proof:** every value links to a screenshot of the exact spot, with a fingerprint of the file.
- **Freshness:** one command re-reads every saved receipt and flags any source that changed since.
- **Agent observability:** a local dashboard shows what every agent is doing, why, and every file it read and changed, straight from its saved tool calls.
- **Safe to share:** a privacy check looks for your private names, keys and paths before anything leaves your machine.

| A PDF, the price boxed | A spreadsheet, the cell outlined |
|---|---|
| ![invoice total with its source picture](examples/evidence/invoice-total.png) | ![estimate total with its source picture](examples/evidence/estimate-total.png) |

Both pictures were made by `scripts/spot.py` from the made-up files in `examples/`. The top bar names the file, the page or cell, when the file was saved, when it was read, and a fingerprint of the file.

## The problem

Agents run for hours and come back with "done" and a table of numbers. You can't tell what they read, what they changed, which numbers came from a real document, or whether the document changed since. So you keep asking the same three questions:

1. What are you doing?
2. What will happen?
3. Why is it right?

This skill makes those answers part of the work, so nobody has to ask.

## What's inside

| File | What it does |
|---|---|
| `SKILL.md` | The framework: what counts as a source, input validation (8 checks before a value is used), output validation (9 checks after), how sources are shown, and how to brief helpers. |
| `scripts/spot.py` | Takes the picture: a PDF page with the words boxed, a spreadsheet cell with its row and column headers, or a web page with the words boxed (and a saved copy). Writes a source record beside it. Refuses, and writes nothing, when the words are not there, match only part of a longer number, appear more than once without saying which, or are in the file but not visible on the page (read back with OCR); when a spreadsheet's saved result disagrees with its own formula; and when a record by that name already exists. |
| `scripts/check_sources.py` | Re-reads every saved record at the same spot: PASS, STALE (the file changed since it was read), MOVED (the value is no longer at that spot), MISSING, BAD (a field missing, a path leading outside the folder, or a picture that no longer matches a fresh one), UNCHECKED. Logs each run to `checks.jsonl`. Exit 0 only when all pass. |
| `scripts/status.py` | The agent says Doing / Will happen / Why it's right. Refuses a "why" that names no proof. Appends to a small file any monitor can show. |
| `scripts/board.py` | A live dashboard of every recent Claude Code chat on your machine: what it is doing and why, every file it read and changed, every command and helper, every source picture. Read straight from the saved chats, no model calls. |
| `scripts/privacy_check.py` | Checks a folder for private information before you share it: your own private words, your login and git identity, emails, phone numbers, home paths, private IPs, photo GPS, secret keys, inside file names, text, zip-based documents, PDFs, pictures (OCR) and the whole git history. A pattern check, not a guarantee. |
| `tests/` | 27 tests. Each one plants a wrong value, an attack or a leak and checks the tool catches it, and one draws the dashboard in a real browser. |
| `references/audit.md` | How to audit an existing dashboard, agent or pipeline: list every value, score it on five questions, fix money and sends first. |
| `references/case-law.md` | The real failures the rules came from, one line each, with names removed. |
| `templates/` | The source record shape, and a block to paste into every helper agent's instructions. |

## Install

```bash
git clone <this repo> ~/.claude/skills/receipts
pip install pillow openpyxl

# PDFs need poppler, and the visible-spot check and the privacy check need tesseract
sudo apt install poppler-utils tesseract-ocr        # Debian, Ubuntu
brew install poppler tesseract                      # macOS
```

Web pages need Chrome or Chromium. If it is not on your PATH, set `SPOT_CHROME` to its full path. Inside a container, add `SPOT_CHROME_FLAGS="--no-sandbox"`. Python 3.10 or newer.

Claude Code picks the skill up on the next session. Run the tests from the skill folder with `python3 -m unittest discover -s tests` (tests whose tools are missing are skipped and say so).

## Use

From the skill folder, on the made-up files in `examples/`:

```bash
# a picture of a price in a PDF, with its source record
python3 scripts/spot.py pdf examples/invoice.pdf --find '$1,791.00' --out evidence/

# the same price appears twice? say which one
python3 scripts/spot.py pdf examples/invoice.pdf --find '$75.00' --nth 2 --out evidence/

# a picture of a spreadsheet cell
python3 scripts/spot.py sheet examples/estimate.xlsx --tab Estimate --cell E5 --out evidence/

# a picture of the words on a web page, plus a saved copy of the page
python3 scripts/spot.py web https://example.com/ --find "documentation examples" --out evidence/

# later: has any source changed since it was read?
python3 scripts/check_sources.py evidence/

# the agent tells you what it's doing, before you ask
python3 scripts/status.py --doing "Pricing the office chairs" \
  --will "Writes quote.json; nothing is sent" \
  --why "Unit price from examples/invoice.pdf page 1, picture evidence/invoice-total.png" \
  --session try-it-out
```

Inside a Claude Code session `--session` is filled in for you. Outside one, any name of 6 or more letters, digits or dashes works.

Or just ask the agent: "where did that number come from?" The skill loads and it answers with the record, the spot, and the picture.

To have every agent post its Doing / Will happen / Why it's right without being asked, add this to `~/.claude/CLAUDE.md`:

```markdown
On any job with more than a few steps: at the start, at each milestone, and before anything that
sends, deletes, spends or changes shared data, run
`python3 ~/.claude/skills/receipts/scripts/status.py --doing "..." --will "..." --why "..."`
and say the same three lines in chat. "Why" names a file or link that proves it.
```

## The dashboard

```bash
python3 scripts/board.py          # then open http://127.0.0.1:7900/
```

![the dashboard](examples/board.png)

Pick a chat to see its Doing / Will happen / Why it's right, every file it read and changed, every search, web page, command and helper it started, and every source picture with whether its source changed since it was read. It updates every 5 seconds and reads only. It reads Claude Code's saved chats in `~/.claude/projects`; other agents show only their status lines.

It listens on this machine only. `--host 0.0.0.0` opens it to your network, and anyone who can reach it sees your chats' file names and commands, so it then answers only to a link carrying a random key (printed when it starts, or set with `--token`). Prefer a private network such as a VPN.

## Before you share anything

```bash
mkdir -p ~/.config/receipts
echo "Your Company Name" >> ~/.config/receipts/private-words.txt   # names, clients, products, places
python3 scripts/privacy_check.py path/to/folder
```

It checks file and folder names, text (also after undoing HTML, %-encoding and base64), zip-based documents member by member, compressed files, spreadsheet cells and author fields, PDF text, fields and streams, the words inside pictures and PDF pages (tesseract), picture fields and photo GPS, and every commit in the git history, for your words plus your login, home folder, host name, git name and email, any email address, phone number, home-folder path, private network address or secret key. A file it cannot read counts as a finding. Exit 0 means nothing on the list was found; it is a pattern check, so read what you publish too. Keep the words file outside anything you publish; the check fails if it finds it inside, and fails if the list is missing or empty.

## Seeing it in your own monitor

`status.py` writes one JSON line per update to `~/.local/state/receipts/status/<session-id>.jsonl`. A monitor can show the latest line on each agent's card.

A monitor can also build a Sources view for any Claude Code agent with no help from the agent at all. Every tool call is saved in the session's transcript (`~/.claude/projects/<project>/<session-id>.jsonl`, helpers under `<session-id>/subagents/`). Read the `tool_use` blocks and you have every file the agent read (`Read`), every file it changed (`Write`, `Edit`), every search, web page, command and helper. That list is the record itself, not the agent's summary, and reading it costs no model tokens.

## The framework on one page

- **Every value has a source record**: where it came from, the spot inside, the value exactly as read, a fingerprint, when the source was saved, when it was read, the reader, the picture, the checks.
- **Use the original record.** A summary, a recap, model memory or another agent's report is not a source.
- **Take the picture when you read it**, outline the spot, and keep the picture and the value from the same version of the file.
- **Check inputs before use**: right record, adds up to its own totals, deciding words present, in range, two sources agree, unknown means stop, people's words kept as said, fresh.
- **Check outputs after**: computed by a script, checked against something that didn't make it, the checker is not the maker, fix inputs never outputs, prove a failure before saying it, every check proven to catch a planted wrong value, and the "ready" line counts every check.
- **Show it**: every value beside its Source; agreements shown, not only mismatches; no source, no number.
- **Say it before anyone asks**: Doing, Will happen, Why it's right.

## License

MIT. See `LICENSE`.
