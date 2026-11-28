"""What an agent read, changed, ran and captured, read straight from its saved transcript.

No model calls and no agent's own summary: every row comes from a tool call the
agent made (the tool, its exact input, the time). Helpers' transcripts in
<session>/subagents/ are included and labeled with the helper's description.

Also reads the agent's latest three-line status (Doing / Will happen /
Why it's right): the status.py file first, else a labeled block in its chat text.

Used by board.py. Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Optional

HOME = str(Path.home())
PROJECTS_DIR = Path(os.path.expanduser(os.environ.get("SOURCE_PROOF_PROJECTS", "~/.claude/projects")))

READ_TOOLS = {"Read": "file_path", "NotebookRead": "notebook_path"}
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
SEARCH_TOOLS = {"Grep", "Glob"}
WEB_TOOLS = {"WebFetch": "url", "WebSearch": "query"}
MAX_COMMANDS = 300
_cache: dict[str, tuple] = {}

LABEL = re.compile(r"^\s*(?:[-*>]\s*)?\**\s*(doing|will happen|why it'?s right|why it is right)\s*\**\s*:\s*\**\s*(.*)$", re.I)
KEYS = {"doing": "doing", "will happen": "will_happen", "why it's right": "why_right", "why its right": "why_right", "why it is right": "why_right"}


def short(path: str) -> str:
    return path.replace(HOME, "~", 1) if path.startswith(HOME) else path


def find_transcript(session_id: str) -> Optional[Path]:
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", session_id or ""):
        return None
    try:
        for proj in PROJECTS_DIR.iterdir():
            p = proj / f"{session_id}.jsonl"
            if p.is_file():
                return p
    except OSError:
        pass
    return None


def _helper_files(tp: Path) -> list[tuple[Path, str]]:
    d = tp.with_suffix("") / "subagents"
    out = []
    if d.is_dir():
        for f in sorted(d.glob("agent-*.jsonl")):
            label = "helper"
            try:
                meta = json.loads(f.with_suffix(".meta.json").read_text())
                label = "helper: " + (meta.get("description") or meta.get("agentType") or "helper")
            except (OSError, ValueError):
                pass
            out.append((f, label))
    return out


def _lines(path: Path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"tool_use"' in line or '"tool_result"' in line:
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(entry, dict):
                        yield entry
    except OSError:
        return


def _blocks(entry: dict):
    msg = entry.get("message") if isinstance(entry, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, list):
        for b in content:
            if isinstance(b, dict):
                yield b


def _result_text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, list):
        return "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else ""


def _spot_record(text: str, command: str, cwd: str) -> Optional[dict]:
    """spot.py prints a JSON object naming the record and picture it wrote."""
    i = text.find("{")
    if i < 0:
        return None
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[i:])
    except ValueError:
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("record"), str) or not obj["record"].endswith(".json"):
        return None
    rec_path = obj["record"]
    if not os.path.isabs(rec_path):
        m = re.match(r"\s*cd\s+(\"[^\"]+\"|'[^']+'|\S+)\s*&&", command)
        base = os.path.expanduser(m.group(1).strip("\"'")) if m else (cwd or "")
        rec_path = os.path.join(base, rec_path)
    return {"record_path": os.path.normpath(rec_path)}


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _inside(folder: str, name) -> Optional[str]:
    """A plain file name inside the record's own folder, never a path that leads elsewhere."""
    if not isinstance(name, str) or not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    real = os.path.realpath(os.path.join(folder, name))
    return real if os.path.dirname(real) == folder and os.path.isfile(real) else None


def _picture_file(folder: str, name) -> Optional[str]:
    """Only a real PNG that sits in the record's own folder is ever served."""
    path = _inside(folder, name) if isinstance(name, str) and name.endswith(".png") else None
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            return path if fh.read(8) == PNG_MAGIC else None
    except OSError:
        return None


def _picture_row(n: int, rec_path: str, ts: str, who: str) -> dict:
    row = {"n": n, "record": short(rec_path), "ts": ts, "who": who}
    try:
        rec = json.loads(Path(rec_path).read_text())
    except (OSError, ValueError):
        rec = None
    if not isinstance(rec, dict):
        row.update(status="record missing", ok=False)
        return row
    folder = os.path.realpath(os.path.dirname(rec_path))
    src = str(rec.get("source", ""))
    if rec.get("kind") != "web" and src and not os.path.isabs(src):
        src = os.path.normpath(os.path.join(folder, src))
    row.update(kind=rec.get("kind"), source=short(src), location=rec.get("location"),
               value=rec.get("value_as_read"), quote=rec.get("quote"), read_at=rec.get("read_at"),
               picture_path=_picture_file(folder, rec.get("picture")))
    if rec.get("kind") == "web":
        kept = _inside(folder, rec.get("copy"))
        row.update(status="saved copy kept" if kept else "saved copy missing", ok=bool(kept))
    elif not os.path.isfile(src):
        row.update(status="source gone", ok=False)
    elif os.path.getsize(src) > 300 * 2**20:
        row.update(status="source too large to re-check here", ok=None)
    elif _sha(src) == rec.get("sha256"):
        row.update(status="unchanged since read", ok=True)
    else:
        row.update(status="changed since read", ok=False)
    if not row.get("picture_path"):
        row.update(status=row["status"] + ", picture missing", ok=False)
    return row


def session_sources(tp: Path) -> dict:
    files = [(tp, "this agent")] + _helper_files(tp)
    sig = tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f, _ in files if f.exists())
    cached = _cache.get(str(tp))
    if cached and cached[0] == sig:
        return cached[1]

    read, changed, searched, web, asked, helpers, commands, spots = {}, {}, {}, {}, {}, [], [], []
    pending: dict[str, tuple] = {}
    seen_calls: set = set()

    def bump(table, key, ts, who, **extra):
        row = table.setdefault(key, {"times": 0, "first": ts, "last": ts, "who": set(), **extra})
        row["times"] += 1
        row["last"] = max(row["last"] or "", ts or "")
        row["who"].add(who)
        return row

    for path, who in files:
        for entry in _lines(path):
            ts = entry.get("timestamp") or ""
            cwd = entry.get("cwd") or ""
            for b in _blocks(entry):
                if b.get("type") == "tool_use":
                    if b.get("id") in seen_calls:
                        continue
                    seen_calls.add(b.get("id"))
                    name, inp = b.get("name") or "", b.get("input") or {}
                    if name in READ_TOOLS and inp.get(READ_TOOLS[name]):
                        bump(read, short(str(inp[READ_TOOLS[name]])), ts, who)
                        pending[b.get("id")] = ("read", short(str(inp[READ_TOOLS[name]])))
                    elif name in WRITE_TOOLS and inp.get(WRITE_TOOLS[name]):
                        r = bump(changed, short(str(inp[WRITE_TOOLS[name]])), ts, who, edits=0, writes=0)
                        r["writes" if name == "Write" else "edits"] += 1
                    elif name in SEARCH_TOOLS:
                        key = f"{name}: {inp.get('pattern', '')}" + (f"  in {short(str(inp['path']))}" if inp.get("path") else "")
                        bump(searched, key, ts, who)
                    elif name in WEB_TOOLS and inp.get(WEB_TOOLS[name]):
                        bump(web, f"{name}: {inp[WEB_TOOLS[name]]}", ts, who)
                    elif name.startswith("mcp__"):
                        bump(asked, name.split("__", 2)[-1] + "  (" + name.split("__")[1] + ")", ts, who)
                    elif name == "Agent":
                        helpers.append({"description": inp.get("description") or "", "type": inp.get("subagent_type") or "general",
                                        "ts": ts, "who": who})
                    elif name == "Bash":
                        cmd = str(inp.get("command") or "")
                        commands.append({"description": inp.get("description") or "", "command": cmd[:400], "ts": ts, "who": who})
                        if "spot.py" in cmd:
                            pending[b.get("id")] = ("spot", cmd, cwd, who)
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                    p = pending.pop(b["tool_use_id"])
                    if p[0] == "read" and b.get("is_error"):
                        read[p[1]]["failed"] = True
                    elif p[0] == "spot":
                        found = _spot_record(_result_text(b), p[1], p[2])
                        if found:
                            spots.append((found["record_path"], ts, p[3]))

    def rows(table, key_name):
        out = []
        for k, v in table.items():
            out.append({key_name: k, **{x: y for x, y in v.items() if x != "who"}, "who": sorted(v["who"])})
        return sorted(out, key=lambda r: r["last"] or "", reverse=True)

    seen, pictures = set(), []
    for rec_path, ts, who in spots:
        if rec_path in seen:
            continue
        seen.add(rec_path)
        pictures.append(_picture_row(len(pictures), rec_path, ts, who))
    pictures.reverse()

    data = {
        "transcript": short(str(tp)),
        "read": rows(read, "path"),
        "changed": rows(changed, "path"),
        "searched": rows(searched, "what"),
        "web": rows(web, "what"),
        "asked": rows(asked, "what"),
        "helpers": helpers[::-1],
        "commands": commands[::-1][:MAX_COMMANDS],
        "commands_total": len(commands),
        "pictures": pictures,
        "status": latest_status(tp),
    }
    data["counts"] = {
        "read": len(data["read"]), "changed": len(data["changed"]), "searched": len(data["searched"]),
        "web": len(data["web"]), "asked": len(data["asked"]), "helpers": len(helpers),
        "commands": len(commands), "pictures": len(pictures),
        "pictures_ok": sum(1 for p in pictures if p.get("ok") is True),
    }
    _cache[str(tp)] = (sig, data)
    return data


def picture_path(tp: Path, n: int) -> Optional[str]:
    """Only a picture this session's own records name can be served."""
    for p in session_sources(tp)["pictures"]:
        if p["n"] == n:
            return p.get("picture_path")
    return None


STATE = Path(os.path.expanduser(os.environ.get("SOURCE_PROOF_STATE", "~/.local/state/source-proof")))
_status_cache: dict[str, tuple] = {}


def status_from_file(session_id: str) -> Optional[dict]:
    """Latest line written by the source-proof skill's status.py for this session."""
    f = STATE / "status" / f"{session_id}.jsonl"
    try:
        st = f.stat()
    except OSError:
        return None
    c = _status_cache.get(session_id)
    if c and c[0] == (st.st_mtime_ns, st.st_size):
        return c[1]
    row = helper_row = None
    with open(f, "rb") as fh:
        fh.seek(max(0, st.st_size - 262144))
        for line in fh.read().decode("utf-8", "replace").splitlines()[::-1]:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or not r.get("doing"):
                continue
            if not r.get("who"):  # the main agent's own line wins over a helper's
                row = r
                break
            helper_row = helper_row or r
    row = row or helper_row
    if row:
        row["from"] = "status file"
    _status_cache[session_id] = ((st.st_mtime_ns, st.st_size), row)
    return row


def latest_status(tp, tail_bytes: int = 2 * 2**20) -> Optional[dict]:
    """The newer of the status file and a labeled block in the agent's own chat text."""
    a = status_from_file(Path(tp).stem)
    b = status_block(tp, tail_bytes=tail_bytes)
    if b:
        b["from"] = "chat text"
    if a and b:
        return a if _when(a.get("ts")) >= _when(b.get("ts")) else b
    return a or b


def _when(ts) -> float:
    """Clock times are compared as times, not as text: the status file writes local time, transcripts write UTC."""
    import datetime
    try:
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _parse_status(text: str) -> Optional[dict]:
    found, cur, blank = {}, None, False
    for line in text.splitlines():
        m = LABEL.match(line)
        if m:
            key = KEYS.get(m.group(1).lower().replace("’", "'"))
            cur, blank = key, False
            found[key] = [m.group(2).strip().strip("*").strip()] if m.group(2).strip() else []
            continue
        if cur is None:
            continue
        s = line.strip()
        if not s:
            blank = True
            continue
        if blank and not re.match(r"^([-*]|\d+[.)])\s", s):
            cur = None
            continue
        found[cur].append(s)
    if "doing" not in found:
        return None
    return {k: " ".join(v)[:600] for k, v in found.items()}


def status_block(tp, tail_bytes: int = 2 * 2**20) -> Optional[dict]:
    """The agent's latest Doing / Will happen / Why it's right, from the tail of its transcript."""
    try:
        size = os.path.getsize(tp)
        with open(tp, "rb") as fh:
            fh.seek(max(0, size - tail_bytes))
            chunk = fh.read().decode("utf-8", "replace")
    except OSError:
        return None
    lines = chunk.splitlines()[1:] if size > tail_bytes else chunk.splitlines()
    for line in reversed(lines):
        if '"assistant"' not in line or "oing" not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict) or entry.get("type") != "assistant":
            continue
        for b in reversed(list(_blocks(entry))):
            if b.get("type") == "text":
                st = _parse_status(b.get("text") or "")
                if st:
                    st["ts"] = entry.get("timestamp") or ""
                    return st
    return None


_head_cache: dict[str, tuple] = {}


def _head(tp: Path) -> tuple:
    """(first thing the person typed, folder the chat ran in), read from the top of the transcript."""
    key = str(tp)
    if key in _head_cache:
        return _head_cache[key]
    title, cwd = "", ""
    try:
        with open(tp, "r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i > 400 or (title and cwd):
                    break
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict):
                    continue
                cwd = cwd or (e.get("cwd") if isinstance(e.get("cwd"), str) else "") or ""
                if title or e.get("type") != "user" or e.get("isMeta"):
                    continue
                msg = e.get("message")
                c = msg.get("content") if isinstance(msg, dict) else None
                text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
                text = " ".join(text.split())
                if text and not text.startswith("<"):
                    title = text[:140]
    except OSError:
        pass
    _head_cache[key] = (title, cwd)
    return title, cwd


def _first_request(tp: Path) -> str:
    return _head(tp)[0]


def list_sessions(days: float = 3, limit: int = 60) -> list[dict]:
    """Recent Claude Code chats on this machine, newest first."""
    import time
    now = time.time()
    rows = []
    try:
        projects = list(PROJECTS_DIR.iterdir())
    except OSError:
        return []
    for proj in projects:
        if not proj.is_dir():
            continue
        for tp in proj.glob("*.jsonl"):
            try:
                st = tp.stat()
            except OSError:
                continue
            if now - st.st_mtime > days * 86400:
                continue
            rows.append((st.st_mtime, tp, proj.name))
    rows.sort(reverse=True)
    out = []
    for mtime, tp, proj in rows[:limit]:
        out.append({
            "session_id": tp.stem,
            "project": short(_head(tp)[1]) or proj,
            "title": _head(tp)[0] or "(no request recorded)",
            "last_activity": mtime,
            "active": now - mtime < 120,
            "status": latest_status(tp, tail_bytes=512 * 1024),
            "helpers": len(_helper_files(tp)),
        })
    return out

