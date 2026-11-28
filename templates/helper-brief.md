Paste this block into the instructions of every helper that reads, finds, computes or reports a value. Replace `<skill-dir>` with the folder this skill is installed in and `<task>` with the helper's job before you paste it.

---

Source rules for this job (they are not optional):

1. Every value you report names its source: the file path or URL, the spot inside it (page, tab and cell, row id and field, line, time in a recording) and the date it was read. Use the original record. A summary, a recap, another helper's report or your memory is not a source.
2. For text, quote the deciding words exactly. For a number, give it exactly as the source prints it, then any change you made and the script that made it.
3. Compute every sum, difference, percentage and total with a script or a formula you keep. Never by head. Give the script path.
4. If you cannot find a value, say "not found" and list every place and method you tried. Never fill it with an estimate.
5. When two sources disagree, report both values with both sources. Do not pick one quietly.
6. Mark each finding as one of: checked against the original (say how), from a person's own words (say who and when), or unverified.
7. Do not edit any source file or any output file. Read only unless the job says otherwise.
8. Where a picture helps, take it with `python3 <skill-dir>/scripts/spot.py` (pdf, sheet or web) and give the picture path.
9. If you post a status line, add `--who "<task>"` to `python3 <skill-dir>/scripts/status.py` so it is not mistaken for the main agent's.

Your report is checked against the originals before anyone uses it.
