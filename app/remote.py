"""Пульт с телефона: маленький веб-сервер в локальной сети.
Только три команды — пуск, пауза, стоп. Доступ по PIN."""
import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SQ7 пульт</title><style>
body{margin:0;background:#0E1014;color:#E8EAED;font-family:system-ui,sans-serif;padding:16px;display:flex;flex-direction:column;gap:12px}
.t{font-size:44px;font-weight:700;text-align:center;font-family:monospace}
.n{text-align:center;color:#9AA3B2}
.note{background:#2A2410;border:1px solid #A16207;border-radius:12px;padding:10px;color:#FEF3C7;font-weight:600}
button{border:0;border-radius:14px;color:#fff;font-size:20px;font-weight:700;height:72px}
.go{background:#16A34A;height:96px;font-size:26px}.p{background:#334155}.s{background:#B91C1C}.f{background:#A16207}
.row{display:flex;gap:10px}.row button{flex:1}
input{height:44px;font-size:20px;border-radius:10px;border:1px solid #3A4150;background:#161A21;color:#fff;padding:0 10px}
#st{font-size:13px;text-align:center}
</style></head><body>
<div id="st">подключение…</div>
<div class="n" id="posts" style="color:#FCD34D">—</div><div class="n" id="cur">—</div><div class="t" id="clk">0:00</div><div class="note" id="note">—</div>
<button class="go" onclick="c('go')">ENTER — пуск</button>
<div class="row"><button class="p" onclick="c('pause')">Пауза</button><button class="f" onclick="c('fade')">Увести</button><button class="s" onclick="c('stop')">Стоп</button></div>
<input id="pin" type="password" inputmode="numeric" placeholder="PIN">
<script>
const pin=()=>document.getElementById('pin').value||localStorage.getItem('pin')||'';
document.getElementById('pin').value=localStorage.getItem('pin')||'';
document.getElementById('pin').oninput=e=>localStorage.setItem('pin',e.target.value);
async function c(x){await fetch('/api/cmd?c='+x+'&pin='+encodeURIComponent(pin()),{method:'POST'});}
async function poll(){try{const r=await fetch('/api/state?pin='+encodeURIComponent(pin()));
if(r.status==403){st.textContent='введите PIN';return}const s=await r.json();
st.textContent='● подключено · '+s.mode;st.style.color='#4ADE80';cur.textContent='Следующий: '+s.next;posts.textContent=s.posts||'';
clk.textContent=s.clock;clk.style.color=s.red?'#EF4444':'#E8EAED';note.textContent=s.note||'—'}
catch(e){st.textContent='нет связи с ПК';st.style.color='#F87171'}}
setInterval(poll,500);poll();
</script></body></html>"""


class RemoteServer:
    def __init__(self, port, pin):
        self.port, self.pin = port, pin
        self.commands = queue.Queue()
        self.state = {"mode": "", "next": "", "clock": "0:00", "red": False, "note": ""}
        self.httpd = None

    def start(self):
        srv = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _ok(self, body, ctype="application/json", code=200):
                b = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _pin_ok(self, q):
                return q.get("pin", [""])[0] == str(srv.pin)

            def do_GET(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if u.path == "/":
                    return self._ok(PAGE, "text/html")
                if u.path == "/api/state":
                    if not self._pin_ok(q):
                        return self._ok("{}", code=403)
                    return self._ok(json.dumps(srv.state, ensure_ascii=False))
                self._ok("{}", code=404)

            def do_POST(self):
                u = urlparse(self.path)
                q = parse_qs(u.query)
                if u.path == "/api/cmd" and self._pin_ok(q):
                    c = q.get("c", [""])[0]
                    if c in ("go", "pause", "stop", "fade"):
                        srv.commands.put(c)
                        return self._ok('{"ok":true}')
                self._ok("{}", code=403)

        try:
            self.httpd = ThreadingHTTPServer(("0.0.0.0", int(self.port)), H)
        except OSError:
            self.httpd = None
            return False
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return True

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
