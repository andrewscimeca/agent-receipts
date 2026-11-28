#!/usr/bin/env python3
"""status.py: say what this agent is doing, what will happen, and why it is right.

    status.py --doing "..." --will "..." --why "..." [--who NAME] [--session ID]

Appends one line to ~/.local/state/source-proof/status/<session>.jsonl, where <session>
is $CLAUDE_CODE_SESSION_ID (or --session). A monitor shows the latest line on the agent's
card, so nobody has to ask. Helpers pass --who with their task name, so their lines are
told apart from the main agent's.

"why" must name proof that can be opened: a file or folder that exists (absolute, ~/...,
or relative to where this runs; a :line suffix is fine) or a web link. Words like
"checked" or "100 percent" are not proof, and are refused.
"""
import argparse, datetime, json, os, re, sys

STATE = os.path.expanduser(os.environ.get("SOURCE_PROOF_STATE", "~/.local/state/source-proof"))
MAX_LEN = 600
URL = re.compile(r"https?://[^\s\"'<>)\]]+\.[^\s\"'<>)\]]+")


def proof_in(why: str):
    """(the first thing in --why that can be opened, the things that looked like paths but do not exist)."""
    m = URL.search(why)
    if m:
        return m.group(0), []
    missing = []
    for raw in why.split():
        t = raw.strip("()[]{}<>,;\"'`")
        t = re.sub(r"[.:]+$", "", t)
        t = re.sub(r":\d+(?:-\d+)?$", "", t)
        if not t or not ("/" in t or "." in t.lstrip(".") or t.startswith("~")):
            continue
        p = os.path.realpath(os.path.expanduser(t))
        if p in ("/", os.path.realpath(os.path.expanduser("~")), os.path.realpath(os.getcwd())):
            continue  # a bare root, home or "here" names nothing
        if os.path.exists(p):
            return t, []
        missing.append(t)
    return None, missing


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--doing", required=True, help="what I am doing right now, in plain words")
    ap.add_argument("--will", required=True, help="what will happen: what changes, what gets touched, what is left alone")
    ap.add_argument("--why", required=True, help="why it is right: a file that exists or a link, plus the check that passed")
    ap.add_argument("--who", default="", help="a helper's task name, so its lines are told apart from the main agent's")
    ap.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
    a = ap.parse_args()
    for name in ("doing", "will", "why"):
        v = getattr(a, name).strip()
        if len(v) < 10:
            sys.exit(f"REFUSED: --{name} is too short to tell anyone anything")
        if len(v) > MAX_LEN:
            sys.exit(f"REFUSED: --{name} is {len(v)} characters; keep it under {MAX_LEN}, one or two sentences")
    found, missing = proof_in(a.why)
    if not found:
        sys.exit("REFUSED: --why must name proof someone can open: a file or folder that exists "
                 "(absolute, ~/..., or relative to " + os.getcwd() + ") or a web link"
                 + (f". Not found: {', '.join(missing[:5])}" if missing else ""))
    if not re.fullmatch(r"[0-9A-Za-z-]{6,64}", a.session or ""):
        sys.exit("REFUSED: no session id; pass --session (any 6 or more letters, digits or dashes) or run inside an agent session")
    row = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "doing": a.doing.strip(),
           "will_happen": a.will.strip(), "why_right": a.why.strip(), "proof": found, "who": a.who.strip()[:80], "cwd": os.getcwd()}
    d = os.path.join(STATE, "status")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{a.session}.jsonl"), "a") as f:
        f.write(json.dumps(row) + "\n")
    print(f"Doing: {row['doing']}\nWill happen: {row['will_happen']}\nWhy it's right: {row['why_right']}")


if __name__ == "__main__":
    main()
