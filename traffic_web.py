#!/usr/bin/env python3
import base64
import html
import os
import secrets
import shutil
import sqlite3
import subprocess
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

DB_PATH = Path("/etc/x-ui/x-ui.db")
BACKUP_DIR = Path("/etc/x-ui/backups")
PORT = 7929
GIB = 1024 ** 3

AUTH_USER = os.getenv("TW_USER", "admin")
AUTH_PASS = os.getenv("TW_PASS", "slk7929")


def fmt_bytes(val: int | float) -> str:
    n = float(val or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.2f} {unit}" if unit not in ("Б", "КБ") else f"{int(n)} {unit}"
        n /= 1024


def fetch_clients() -> list[tuple]:
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT id, inbound_id, enable, email, up, down, total FROM client_traffics ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return rows


def restart_xui() -> str:
    for svc in ("x-ui", "3x-ui"):
        res = subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip() == "active":
            subprocess.run(["systemctl", "restart", svc], check=True)
            return f"Служба {svc} перезапущена"
    return "Служба x-ui не найдена"


def add_used_gb(row_id: int, gb_val: float) -> tuple[bool, str]:
    if gb_val <= 0:
        return False, "Число ГБ должно быть больше 0"
    if not DB_PATH.is_file():
        return False, "База x-ui.db не найдена"

    add_bytes = int(round(gb_val * GIB))
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_file = BACKUP_DIR / f"x-ui.db.bak_{ts}"
    shutil.copy2(DB_PATH, bak_file)

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    row = cur.execute(
        "SELECT id, email, up, down, total FROM client_traffics WHERE id = ?",
        (row_id,),
    ).fetchone()
    if not row:
        conn.close()
        return False, f"Клиент ID={row_id} не найден"

    _, email, up_val, down_val, total_val = row
    new_down = int(down_val or 0) + add_bytes
    cur.execute("UPDATE client_traffics SET down = ? WHERE id = ?", (new_down, row_id))
    conn.commit()
    conn.close()

    svc_msg = restart_xui()
    used_now = int(up_val or 0) + new_down
    lim_str = fmt_bytes(total_val) if int(total_val or 0) > 0 else "Безлимит"
    return True, f"✅ {email}: +{gb_val:g} ГБ добавлено. Теперь: {fmt_bytes(used_now)} / {lim_str}. ({svc_msg})"


def render_page(alert_msg: str = "", is_ok: bool = True) -> bytes:
    clients = fetch_clients()
    alert_html = ""
    if alert_msg:
        cls = "alert-ok" if is_ok else "alert-err"
        alert_html = f'<div class="alert {cls}">{html.escape(alert_msg)}</div>'

    cards = []
    for cid, ib_id, enabled, email, up_val, down_val, total_val in clients:
        used_now = int(up_val or 0) + int(down_val or 0)
        lim_str = fmt_bytes(total_val) if int(total_val or 0) > 0 else "∞"
        badge = '<span class="badge on">ВКЛ</span>' if enabled else '<span class="badge off">ВЫКЛ</span>'
        cards.append(f"""
        <div class="card">
            <div class="card-top">
                <div>
                    <div class="email">{html.escape(str(email))} {badge}</div>
                    <div class="meta">ID: {cid} · Inbound: {ib_id}</div>
                </div>
                <div class="stat">
                    <div class="used">{fmt_bytes(used_now)}</div>
                    <div class="lim">из {lim_str}</div>
                </div>
            </div>
            <form method="POST" action="/add" class="form-row">
                <input type="hidden" name="id" value="{cid}">
                <input type="number" name="gb" step="0.1" min="0.1" placeholder="ГБ (напр. 5)" required>
                <button type="submit">+ Добавить ГБ</button>
            </form>
        </div>
        """)

    page = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ну , а что ? Хочу и могу!</title>
<style>
  :root {{ --bg: #0f1115; --card: #181b22; --border: #262b36; --text: #e6e8ec; --muted: #8b92a2; --accent: #3b82f6; --accent-h: #2563eb; }}
  * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  body {{ margin: 0; background: var(--bg); color: var(--text); padding: 16px; }}
  .wrap {{ max-width: 680px; margin: 0 auto; }}
  header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 16px; }}
  h1 {{ font-size: 18px; margin: 0; font-weight: 600; }}
  .refresh {{ color: var(--accent); text-decoration: none; font-size: 14px; }}
  .alert {{ padding: 12px 14px; border-radius: 10px; margin-bottom: 14px; font-size: 14px; line-height: 1.4; }}
  .alert-ok {{ background: rgba(16, 185, 129, 0.14); border: 1px solid rgba(16, 185, 129, 0.4); color: #6ee7b7; }}
  .alert-err {{ background: rgba(239, 68, 68, 0.14); border: 1px solid rgba(239, 68, 68, 0.4); color: #fca5a5; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px; margin-bottom: 12px; }}
  .card-top {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 12px; }}
  .email {{ font-size: 16px; font-weight: 600; display: flex; align-items: center; gap: 8px; }}
  .meta {{ font-size: 12px; color: var(--muted); margin-top: 3px; }}
  .badge {{ font-size: 10px; padding: 2px 6px; border-radius: 6px; font-weight: 600; }}
  .badge.on {{ background: rgba(16, 185, 129, 0.18); color: #34d399; }}
  .badge.off {{ background: rgba(239, 68, 68, 0.18); color: #f87171; }}
  .stat {{ text-align: right; }}
  .used {{ font-size: 15px; font-weight: 600; }}
  .lim {{ font-size: 12px; color: var(--muted); }}
  .form-row {{ display: flex; gap: 8px; }}
  input[type="number"] {{ flex: 1; background: #101318; border: 1px solid var(--border); color: var(--text); padding: 10px 12px; border-radius: 8px; font-size: 15px; outline: none; }}
  input[type="number"]:focus {{ border-color: var(--accent); }}
  button {{ background: var(--accent); color: #fff; border: none; padding: 10px 16px; border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; white-space: nowrap; }}
  button:hover {{ background: var(--accent-h); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>📊 Ну , а что ? Хочу и могу!</h1>
    <a href="/" class="refresh">↻ Обновить</a>
  </header>
  {alert_html}
  {''.join(cards)}
</div>
</body>
</html>"""
    return page.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    def _check_auth(self) -> bool:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Basic "):
            return False
        try:
            decoded = base64.b64decode(auth[6:]).decode("utf-8")
            user, pwd = decoded.split(":", 1)
            return secrets.compare_digest(user, AUTH_USER) and secrets.compare_digest(pwd, AUTH_PASS)
        except Exception:
            return False

    def _ask_auth(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="SLK Traffic"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Auth required")

    def do_GET(self) -> None:
        if not self._check_auth():
            self._ask_auth()
            return
        body = render_page()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if not self._check_auth():
            self._ask_auth()
            return
        if self.path != "/add":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        params = parse_qs(raw)
        try:
            cid = int(params.get("id", ["0"])[0])
            gb_val = float(params.get("gb", ["0"])[0].replace(",", "."))
            ok, msg = add_used_gb(cid, gb_val)
        except Exception as exc:
            ok, msg = False, f"Ошибка: {exc}"

        body = render_page(alert_msg=msg, is_ok=ok)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args) -> None:
        pass


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.serve_forever()
