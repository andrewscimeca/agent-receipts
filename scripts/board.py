#!/usr/bin/env python3
"""board.py: a live dashboard of what your Claude Code agents are doing and where it came from.

    python3 board.py [--host 127.0.0.1] [--port 7900] [--days 3]

Open the printed link. For each recent chat on this machine it shows:
  - Doing / Will happen / Why it's right (written by status.py, else read from the chat)
  - every file read and changed, every search, web page, app call, command and helper,
    read straight from the chat's saved tool calls (no model calls, not the agent's summary)
  - every source picture taken with spot.py, and whether its source changed since it was read

Standard library only. Binds to 127.0.0.1 unless told otherwise. Read only: it never
writes to a transcript, a source or a picture.
"""
import argparse, hmac, ipaddress, json, os, re, secrets, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_sources as src  # noqa: E402

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent sources</title>
<style>
:root{--paper:#fbfaf7;--ink:#16181b;--muted:#6b6d72;--line:#e1e0db;--hover:#f1f0ec;--ok:#2f6b3a;--bad:#9a5b00;--mark:#b3261e}
@media (prefers-color-scheme:dark){:root{--paper:#0e1110;--ink:#e3e6e0;--muted:#9aa19a;--line:#2a312c;--hover:#171c19;--ok:#8fc49b;--bad:#d9a55a;--mark:#e5776f}}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:14px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;height:100dvh;display:flex;flex-direction:column}
header{display:flex;align-items:baseline;gap:18px;padding:14px 20px;border-bottom:1px solid var(--line)}
h1{font-size:14px;letter-spacing:.08em;text-transform:uppercase;margin:0}
.meta{color:var(--muted);font-size:12px}
main{flex:1;min-height:0;display:grid;grid-template-columns:minmax(280px,380px) 1fr}
.list{overflow-y:auto;border-right:1px solid var(--line)}
.chat{display:block;width:100%;text-align:left;border:0;border-bottom:1px solid var(--line);background:none;color:inherit;padding:10px 16px;cursor:pointer;font:inherit}
.chat:hover,.chat[aria-current=true]{background:var(--hover)}
.chat .t{display:block;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chat .d{display:block;font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chat .m{display:block;color:var(--muted);font-size:11px}
.live{color:var(--ok)}
.pane{overflow-y:auto;padding:18px 26px 40px}
.empty{color:var(--muted);padding:30px}
h2{font-size:16px;margin:0 0 4px}
dl.now{display:grid;grid-template-columns:130px 1fr;gap:4px 14px;border:1px solid var(--line);padding:12px 14px;margin:14px 0}
dl.now dt{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em;padding-top:2px}
dl.now dd{margin:0;overflow-wrap:anywhere}
.counts{color:var(--muted);font-size:13px}
h3{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin:22px 0 4px;font-weight:600}
.row{display:flex;justify-content:space-between;gap:14px;border-top:1px solid var(--line);padding:5px 0;font-size:13px}
.row>:first-child{overflow-wrap:anywhere;min-width:0}.row>:last-child{flex-shrink:0;color:var(--muted);text-align:right}
.row small{display:block;color:var(--muted);font-size:11px}
details.row{display:block}details.row summary{cursor:pointer}details pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;color:var(--muted)}
.pics{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;margin-top:6px}
.pic{border:1px solid var(--line)}.pic img{width:100%;display:block;cursor:zoom-in;background:#fff}.pic div{padding:8px 10px;font-size:12px;overflow-wrap:anywhere}
.ok{color:var(--ok)}.bad{color:var(--bad)}
.full{position:fixed;inset:0;background:rgba(0,0,0,.85);overflow:auto;padding:24px;cursor:zoom-out;display:none}.full img{max-width:100%;display:block;margin:0 auto;background:#fff}
@media (max-width:760px){main{grid-template-columns:1fr}.list{max-height:40vh;border-right:0;border-bottom:1px solid var(--line)}dl.now{grid-template-columns:1fr}}
</style></head><body>
<header><h1>Agent sources</h1><span class="meta" id="meta">Reading this machine's agent chats...</span></header>
<main><nav class="list" id="list" aria-label="Recent chats"></nav><section class="pane" id="pane"><p class="empty">Pick a chat to see what it is doing, what it read and changed, and the proof behind it.</p></section></main>
<div class="full" id="full" role="dialog" aria-label="Source picture"><img id="fullimg" alt="Source picture, full size"></div>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let open='',busy=false;try{open=decodeURIComponent(location.hash.slice(1))}catch(e){}
const when=ts=>{const d=typeof ts==='number'?new Date(ts*1000):new Date(ts);if(isNaN(d))return'';const same=d.toDateString()===new Date().toDateString();return same?d.toLocaleTimeString([],{hour:'numeric',minute:'2-digit'}):d.toLocaleString([],{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})};
async function get(u){const r=await fetch(u,{cache:'no-store'});const j=await r.json();if(!r.ok)throw new Error(j.error||'request failed');return j}
async function sessions(){
  const d=await get('/api/sessions');
  $('meta').textContent=d.sessions.length+' chats in the last '+d.days+' days · '+d.sessions.filter(s=>s.active).length+' active now · updates every 5 seconds';
  $('list').innerHTML=d.sessions.map(s=>'<button class="chat" data-id="'+esc(s.session_id)+'" aria-current="'+(s.session_id===open)+'"><span class="t">'+esc(s.title)+'</span>'+(s.status?'<span class="d">Doing: '+esc(s.status.doing)+'</span>':'')+'<span class="m">'+(s.active?'<span class="live">active</span> · ':'')+esc(s.project)+' · '+when(s.last_activity)+(s.helpers?' · '+s.helpers+' helpers':'')+'</span></button>').join('');
  for(const b of $('list').querySelectorAll('.chat'))b.onclick=()=>{open=b.dataset.id;location.hash=encodeURIComponent(open);for(const x of $('list').querySelectorAll('.chat'))x.setAttribute('aria-current',x===b);detail()};
}
function rows(title,list,fmt){if(!list.length)return'';return'<h3>'+esc(title)+' ('+list.length+')</h3>'+list.map(fmt).join('')}
function who(r){const w=(r.who||[]).filter(x=>x!=='this agent');return w.length?'<small>'+esc(w.join(', '))+'</small>':''}
function loc(p){const l=p.location||{};if(l.tab)return'tab '+l.tab+', cell '+l.cell+(l.row_label?', row '+l.row_label:'')+(l.column_label?', column '+l.column_label:'');if(l.page)return'page '+l.page+(l.pages?' of '+l.pages:'');return p.kind==='web'?'web page, saved copy kept':''}
async function detail(){
  if(!open)return;
  let d;try{d=await get('/api/sources/'+encodeURIComponent(open))}catch(e){$('pane').innerHTML='<p class="empty">'+esc(e.message)+'</p>';return}
  const c=d.counts,st=d.status;
  let h='<h2>'+esc(d.title||open)+'</h2><div class="meta">'+esc(d.session_id)+'</div>';
  h+=st?'<dl class="now"><dt>Doing</dt><dd>'+esc(st.doing)+'</dd><dt>Will happen</dt><dd>'+esc(st.will_happen||'Not said')+'</dd><dt>Why it\'s right</dt><dd>'+esc(st.why_right||'Not said')+'</dd><dt>Said</dt><dd>'+when(st.ts)+(st.who?' by '+esc(st.who):'')+' ('+esc(st.from||'')+')</dd></dl>':'<dl class="now"><dt>Doing</dt><dd>This agent has not said. Its tool calls below still show what it did.</dd></dl>';
  h+='<p class="counts">Read '+c.read+' files · '+c.searched+' searches · '+c.web+' web · '+c.asked+' app calls · changed '+c.changed+' files · ran '+c.commands+' commands · '+c.helpers+(c.helpers===1?' helper · ':' helpers · ')+c.pictures+' source pictures ('+c.pictures_ok+' unchanged since read)</p><p class="counts">Every row is a tool call saved in this chat\'s transcript, including its helpers\'. None of it is the agent\'s own summary.</p>';
  if(d.pictures.length)h+='<h3>Source pictures ('+d.pictures.length+')</h3><div class="pics">'+d.pictures.map(p=>'<figure class="pic" style="margin:0">'+(p.has_picture?'<img loading="lazy" alt="Source picture" src="/api/sources/'+encodeURIComponent(open)+'/picture/'+p.n+'?v='+encodeURIComponent(p.read_at||'')+'">':'')+'<div><strong>'+esc(p.value)+'</strong><br>'+esc(p.source)+'<br>'+esc(loc(p))+'<br><span class="'+(p.ok?'ok':'bad')+'">'+esc(p.status)+'</span> · read '+when(p.read_at)+'</div></figure>').join('')+'</div>';
  const last=r=>(r.times>1?r.times+' times · ':'')+(r.failed?'failed · ':'')+when(r.last);
  h+=rows('Files read',d.read,r=>'<div class="row"><span>'+esc(r.path)+who(r)+'</span><span>'+last(r)+'</span></div>');
  h+=rows('Files changed',d.changed,r=>'<div class="row"><span>'+esc(r.path)+who(r)+'</span><span>'+(r.writes?r.writes+' written · ':'')+(r.edits?r.edits+' edits · ':'')+when(r.last)+'</span></div>');
  h+=rows('Web pages and searches',d.web,r=>'<div class="row"><span>'+esc(r.what)+who(r)+'</span><span>'+last(r)+'</span></div>');
  h+=rows('Searches in files',d.searched,r=>'<div class="row"><span>'+esc(r.what)+who(r)+'</span><span>'+last(r)+'</span></div>');
  h+=rows('App calls',d.asked,r=>'<div class="row"><span>'+esc(r.what)+who(r)+'</span><span>'+last(r)+'</span></div>');
  h+=rows('Helpers started',d.helpers,r=>'<div class="row"><span>'+esc(r.description)+'</span><span>'+esc(r.type)+' · '+when(r.ts)+'</span></div>');
  h+=rows('Commands run',d.commands,r=>'<details class="row"><summary>'+esc(r.description||r.command.slice(0,120))+' <small style="display:inline">· '+when(r.ts)+(r.who!=='this agent'?' · '+esc(r.who):'')+'</small></summary><pre>'+esc(r.command)+'</pre></details>');
  const pane=$('pane'),y=pane.scrollTop,openCmds=[...pane.querySelectorAll('details[open] pre')].map(p=>p.textContent);
  pane.innerHTML=h;pane.scrollTop=y;
  for(const p of pane.querySelectorAll('details pre'))if(openCmds.includes(p.textContent))p.parentElement.open=true;
  for(const i of pane.querySelectorAll('.pic img'))i.onclick=()=>{$('fullimg').src=i.src;$('full').style.display='block'};
}
$('full').onclick=()=>{$('full').style.display='none'};
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('full').style.display='none'});
async function tick(){if(busy)return;busy=true;try{await sessions();await detail()}catch(e){$('meta').textContent='Could not read: '+e.message}finally{busy=false}}
tick();setInterval(tick,5000);
</script></body></html>"""


LOCAL_NAMES = {"127.0.0.1", "localhost", "::1"}


def is_loopback(host: str) -> bool:
    if host in LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    days = 3.0
    allowed_hosts: set = set(LOCAL_NAMES)
    token = None  # set when the board listens beyond this machine

    def log_message(self, *args):
        pass

    def send(self, code, body, ctype="application/json", cookie=None):
        data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        if cookie:
            self.send_header("Set-Cookie", f"sp_board={cookie}; HttpOnly; SameSite=Strict; Path=/")
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if not ctype.startswith("image/") else ""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def host_ok(self) -> bool:
        """Refuse requests addressed to any other name: stops a web page from reaching the board by DNS rebinding."""
        h = (self.headers.get("Host") or "").strip()
        name = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
        return name.lower() in self.allowed_hosts

    def token_ok(self, query) -> tuple:
        """(allowed, cookie to set). Only asked for when the board listens beyond this machine."""
        if not self.token:
            return True, None
        given = parse_qs(query).get("token", [""])[0]
        if given and hmac.compare_digest(given, self.token):
            return True, self.token
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sp_board" and hmac.compare_digest(v, self.token):
                return True, None
        return False, None

    def do_GET(self):
        u = urlparse(self.path)
        if not self.host_ok():
            return self.send(403, {"error": "This board only answers to the address it was started on."})
        ok, cookie = self.token_ok(u.query)
        if not ok:
            return self.send(401, {"error": "Open the link the board printed when it started; it carries the key."})
        try:
            if u.path == "/":
                return self.send(200, PAGE, "text/html", cookie=cookie)
            if u.path == "/api/sessions":
                days = float(parse_qs(u.query).get("days", [self.days])[0])
                return self.send(200, {"days": days, "sessions": src.list_sessions(days=days)})
            m = re.fullmatch(r"/api/sources/([0-9A-Za-z-]{8,64})(?:/picture/(\d+))?", u.path)
            if m:
                tp = src.find_transcript(m.group(1))
                if not tp:
                    return self.send(404, {"error": "No saved chat with that id on this machine."})
                if m.group(2) is not None:
                    path = src.picture_path(tp, int(m.group(2)))
                    if not path:
                        return self.send(404, {"error": "picture not found"})
                    with open(path, "rb") as f:
                        return self.send(200, f.read(), "image/png")
                data = src.session_sources(tp)
                pics = [{**{k: v for k, v in p.items() if k != "picture_path"}, "has_picture": bool(p.get("picture_path"))}
                        for p in data["pictures"]]
                return self.send(200, {**data, "pictures": pics, "session_id": m.group(1), "title": src._first_request(tp)})
            return self.send(404, {"error": "not found"})
        except Exception as e:  # say what failed instead of hanging the page
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1, this machine only)")
    ap.add_argument("--port", type=int, default=7900)
    ap.add_argument("--days", type=float, default=3, help="how far back to list chats")
    ap.add_argument("--token", help="key for the link when --host is not this machine (default: a new random one)")
    a = ap.parse_args()
    Handler.days = a.days
    Handler.allowed_hosts = set(LOCAL_NAMES) | {a.host.lower().strip("[]")}
    link = f"http://{a.host}:{a.port}/"
    if not is_loopback(a.host.strip("[]")):
        Handler.token = a.token or secrets.token_urlsafe(18)
        link += f"?token={Handler.token}"
        print("Listening beyond this machine: anyone with this link can read every recent chat's commands and files.", flush=True)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Agent sources dashboard: {link}  (reading {src.PROJECTS_DIR})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
