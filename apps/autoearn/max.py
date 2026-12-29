import json
import sqlite3
import threading
import time
import logging
import re
import hashlib
from pathlib import Path
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlparse
from xml.etree import ElementTree
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "money.db"
LOG = ROOT / "logs" / "max.log"

HOST = "127.0.0.1"
PORT = 8765
SCAN_INTERVAL = 6 * 60 * 60

logging.basicConfig(
    filename=LOG,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

LOCK = threading.Lock()
STATE = {
    "running": False,
    "last_scan": None,
    "last_error": None,
    "new_items": 0
}

HEADERS = {
    "User-Agent": "AUTO-MONEY-AI-MAX/3.0 personal opportunity tracker"
}

# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def connect():
    db = sqlite3.connect(DB, timeout=30)
    db.row_factory = sqlite3.Row
    return db

def init_db():
    with connect() as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS opportunities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            title TEXT,
            url TEXT UNIQUE,
            reward TEXT DEFAULT 'Not specified',
            status TEXT DEFAULT 'new',
            created TEXT,
            category TEXT DEFAULT 'job',
            priority_score INTEGER DEFAULT 0,
            priority_level TEXT DEFAULT 'LOW',
            eligibility TEXT DEFAULT 'CHECK',
            risk TEXT DEFAULT 'UNKNOWN',
            notes TEXT DEFAULT '',
            updated TEXT
        )
        """)

        db.execute("""
        CREATE TABLE IF NOT EXISTS earnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            amount REAL,
            currency TEXT DEFAULT 'EUR',
            note TEXT,
            date TEXT
        )
        """)

        db.execute("""
        CREATE TABLE IF NOT EXISTS scan_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            found INTEGER DEFAULT 0,
            added INTEGER DEFAULT 0,
            error TEXT DEFAULT '',
            date TEXT
        )
        """)

        # Миграция старой базы
        columns = {
            r["name"] for r in
            db.execute("PRAGMA table_info(opportunities)")
        }

        additions = {
            "category": "TEXT DEFAULT 'job'",
            "priority_score": "INTEGER DEFAULT 0",
            "priority_level": "TEXT DEFAULT 'LOW'",
            "eligibility": "TEXT DEFAULT 'CHECK'",
            "risk": "TEXT DEFAULT 'UNKNOWN'",
            "notes": "TEXT DEFAULT ''",
            "updated": "TEXT"
        }

        for name, definition in additions.items():
            if name not in columns:
                db.execute(
                    f"ALTER TABLE opportunities ADD COLUMN {name} {definition}"
                )

        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_opportunities_status
            ON opportunities(status)
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_opportunities_score
            ON opportunities(priority_score)
        """)

        db.commit()

# --------------------------------------------------
# UTILITIES
# --------------------------------------------------

def now():
    return datetime.now(timezone.utc).isoformat()

def fetch(url, timeout=25):
    req = Request(url, headers=HEADERS)
    with urlopen(req, timeout=timeout) as response:
        return response.read()

def valid_url(url):
    try:
        p = urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False

# --------------------------------------------------
# SCORING AND RISK
# --------------------------------------------------

GOOD = {
    "beginner": 18,
    "junior": 18,
    "entry level": 20,
    "no experience": 25,
    "data entry": 15,
    "virtual assistant": 18,
    "customer support": 12,
    "customer service": 12,
    "content writer": 12,
    "copywriter": 12,
    "translator": 15,
    "social media": 12,
    "research assistant": 12,
    "freelance": 10,
    "part time": 8,
    "remote": 12,
    "will train": 12,
    "internship": 8,
}

BAD = {
    "senior": -18,
    "principal": -20,
    "director": -18,
    "vice president": -20,
    "10 years": -20,
    "phd required": -20,
    "onsite": -20,
    "on-site": -20,
    "relocation required": -20,
}

REGION = [
    "us only",
    "usa only",
    "united states only",
    "canada only",
    "canadian residents",
    "uk only",
    "arizona residents only",
    "must be located in the us",
]

FINANCIAL = [
    "forex",
    "stock options trader",
    "crypto trader",
    "funded trading account",
    "investment opportunity",
    "trading signals",
    "profit share trader",
]

SCAM_HINTS = [
    "pay to apply",
    "registration fee",
    "deposit required",
    "guaranteed income",
    "send us your password",
    "buy our starter kit",
]

def evaluate(title, source, category):
    text = (title or "").lower()
    score = 35

    for word, points in GOOD.items():
        if word in text:
            score += points

    for word, points in BAD.items():
        if word in text:
            score += points

    score = max(0, min(100, score))

    if score >= 65:
        level = "HIGH"
    elif score >= 45:
        level = "MEDIUM"
    else:
        level = "LOW"

    if any(x in text for x in REGION):
        eligibility = "REGION_RESTRICTED"
    elif any(x in text for x in [
        "worldwide", "work from anywhere",
        "europe", "emea", "global remote"
    ]):
        eligibility = "POSSIBLY_ACCESSIBLE"
    else:
        eligibility = "CHECK"

    if any(x in text for x in FINANCIAL):
        risk = "FINANCIAL_RISK"
    elif any(x in text for x in SCAM_HINTS):
        risk = "SUSPICIOUS"
    else:
        risk = "REVIEW"

    if category in ("airdrop", "testnet"):
        risk = "CRYPTO_REVIEW"

    return score, level, eligibility, risk

# --------------------------------------------------
# SOURCES
# --------------------------------------------------

def source_wwr():
    data = fetch("https://weworkremotely.com/remote-jobs.rss")
    root = ElementTree.fromstring(data)
    result = []

    for item in root.findall(".//item")[:100]:
        result.append({
            "title": item.findtext("title", "Untitled"),
            "url": item.findtext("link", "")
        })

    return result

def source_arbeitnow():
    data = fetch(
        "https://www.arbeitnow.com/api/job-board-api?page=1"
    )
    payload = json.loads(data.decode("utf-8"))
    result = []

    for item in payload.get("data", [])[:100]:
        result.append({
            "title": item.get("title", "Untitled"),
            "url": item.get("url", "")
        })

    return result

def source_remotive():
    data = fetch(
        "https://remotive.com/api/remote-jobs?limit=50"
    )
    payload = json.loads(data.decode("utf-8"))
    result = []

    for item in payload.get("jobs", [])[:50]:
        result.append({
            "title": item.get("title", "Untitled"),
            "url": item.get("url", "")
        })

    return result

SOURCES = {
    "We Work Remotely": source_wwr,
    "Arbeitnow": source_arbeitnow,
    "Remotive": source_remotive,
}

# --------------------------------------------------
# SCANNER
# --------------------------------------------------

def save_opportunity(source, title, url, category="job"):
    if not valid_url(url):
        return False

    score, level, eligibility, risk = evaluate(
        title, source, category
    )

    with connect() as db:
        exists = db.execute(
            "SELECT id FROM opportunities WHERE url=?",
            (url,)
        ).fetchone()

        if exists:
            return False

        db.execute("""
        INSERT INTO opportunities (
            source, title, url, reward, status, created,
            category, priority_score, priority_level,
            eligibility, risk, notes, updated
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            source, title, url, "Not specified", "new",
            now(), category, score, level,
            eligibility, risk, "", now()
        ))
        db.commit()

    return True

def scan_source(name, function):
    added = 0
    found = 0
    error = ""

    try:
        items = function()
        found = len(items)

        for item in items:
            if save_opportunity(
                name,
                item.get("title", "Untitled"),
                item.get("url", ""),
                "job"
            ):
                added += 1

    except Exception as exc:
        error = str(exc)
        logging.exception("Source failed: %s", name)

    with connect() as db:
        db.execute("""
        INSERT INTO scan_runs(source, found, added, error, date)
        VALUES (?, ?, ?, ?, ?)
        """, (name, found, added, error, now()))
        db.commit()

    print(
        f"[{name}] found={found} new={added}"
        + (f" ERROR={error}" if error else "")
    )

    return added

def scan_all():
    if not LOCK.acquire(blocking=False):
        print("Scanner is already running.")
        return 0

    try:
        STATE["running"] = True
        total = 0

        print("\n===== AUTO MONEY AI MAX SCAN =====")

        for name, function in SOURCES.items():
            total += scan_source(name, function)

        STATE["last_scan"] = now()
        STATE["new_items"] = total
        STATE["last_error"] = None

        print("New opportunities:", total)
        print("Scan completed.")
        return total

    except Exception as exc:
        STATE["last_error"] = str(exc)
        logging.exception("Scanner error")
        return 0

    finally:
        STATE["running"] = False
        LOCK.release()

def scheduler():
    while True:
        try:
            scan_all()
        except Exception:
            logging.exception("Scheduler error")
        time.sleep(SCAN_INTERVAL)

# --------------------------------------------------
# DASHBOARD DATA
# --------------------------------------------------

def dashboard_data():
    with connect() as db:
        total = db.execute(
            "SELECT COUNT(*) FROM opportunities"
        ).fetchone()[0]

        earnings = db.execute("""
            SELECT currency, SUM(amount) AS total
            FROM earnings GROUP BY currency
        """).fetchall()

        jobs = db.execute("""
            SELECT * FROM opportunities
            ORDER BY priority_score DESC, id DESC
            LIMIT 300
        """).fetchall()

        counts = {}
        for row in db.execute("""
            SELECT status, COUNT(*) n
            FROM opportunities GROUP BY status
        """):
            counts[row["status"] or "unknown"] = row["n"]

        levels = {}
        for row in db.execute("""
            SELECT priority_level, COUNT(*) n
            FROM opportunities GROUP BY priority_level
        """):
            levels[row["priority_level"] or "unknown"] = row["n"]

        categories = {}
        for row in db.execute("""
            SELECT category, COUNT(*) n
            FROM opportunities GROUP BY category
        """):
            categories[row["category"] or "unknown"] = row["n"]

        scans = db.execute("""
            SELECT source, found, added, error, date
            FROM scan_runs ORDER BY id DESC LIMIT 10
        """).fetchall()

        return {
            "total": total,
            "earnings": [dict(x) for x in earnings],
            "jobs": [dict(x) for x in jobs],
            "statuses": counts,
            "levels": levels,
            "categories": categories,
            "scans": [dict(x) for x in scans],
            "state": STATE,
        }

# --------------------------------------------------
# HTML DASHBOARD
# --------------------------------------------------

HTML = r"""
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AUTO MONEY AI MAX</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#101522;color:#edf2ff;font-family:Arial,sans-serif}
header{padding:22px;background:#182238;border-bottom:1px solid #293650}
h1{margin:0;font-size:23px}
main{max-width:1100px;margin:auto;padding:15px}
.sub,.muted{color:#aab8d0;font-size:12px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:15px 0}
.card,.job,.panel{background:#1b263b;border:1px solid #2a3955;border-radius:12px;padding:14px}
.value{font-size:25px;font-weight:bold;margin-top:8px}
.controls,.forms{display:flex;gap:8px;flex-wrap:wrap;margin:15px 0}
input,select,button{padding:12px;border-radius:8px;border:1px solid #354766;background:#202d44;color:white}
input{flex:1;min-width:130px}
button{background:#3458a5;cursor:pointer}
.job{margin:10px 0}
.job h3{margin:0 0 8px;font-size:16px}
.tag{display:inline-block;padding:4px 7px;border-radius:5px;background:#304261;font-size:11px;margin:4px 3px 4px 0}
a{color:#8eb8ff}
.panel{margin:15px 0}
h2{font-size:17px}
.small{font-size:12px;color:#aab8d0;line-height:1.8}
.tabs{display:flex;gap:7px;flex-wrap:wrap;margin:15px 0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:11px}
@media(max-width:650px){.stats{grid-template-columns:repeat(2,1fr)}}
</style>
</head>
<body>
<header>
<h1>⚡ AUTO MONEY AI MAX v3.0</h1>
<div class="sub">Autonomous discovery · Task tracking · Earnings ledger</div>
</header>
<main>

<div class="stats">
<div class="card"><div class="muted">Всего возможностей</div><div class="value" id="total">—</div></div>
<div class="card"><div class="muted">HIGH priority</div><div class="value" id="high">—</div></div>
<div class="card"><div class="muted">В работе</div><div class="value" id="working">—</div></div>
<div class="card"><div class="muted">Новые при сканировании</div><div class="value" id="newitems">—</div></div>
</div>

<div class="panel">
<h2>Управление системой</h2>
<div class="small" id="engine">Загрузка...</div>
<div class="forms">
<button onclick="scan()">Запустить сканирование</button>
<button onclick="load()">Обновить панель</button>
</div>
</div>

<div class="panel">
<h2>Добавить возможность вручную</h2>
<div class="forms">
<input id="newtitle" placeholder="Название задачи / кампании">
<input id="newurl" placeholder="Ссылка https://...">
<select id="newcat">
<option value="microtask">Микрозадача</option>
<option value="airdrop">Airdrop</option>
<option value="testnet">Testnet</option>
<option value="job">Вакансия</option>
<option value="affiliate">Партнёрка</option>
<option value="digital">Цифровой товар</option>
</select>
<button onclick="addItem()">Добавить</button>
</div>
<div class="small">Ручное добавление не означает, что кампания проверена или гарантирует награду.</div>
</div>

<div class="panel">
<h2>Учёт реальных выплат</h2>
<div class="forms">
<input id="amount" type="number" step="0.01" placeholder="Сумма">
<select id="currency">
<option>EUR</option><option>USD</option><option>GBP</option>
<option>USDC</option><option>USDT</option><option>BTC</option>
</select>
<input id="paynote" placeholder="Откуда получена выплата">
<button onclick="addPayment()">Записать выплату</button>
</div>
<div id="payments" class="small"></div>
</div>

<div class="controls">
<input id="search" placeholder="Поиск по названию...">
<select id="level">
<option value="ALL">Все приоритеты</option>
<option>HIGH</option><option>MEDIUM</option><option>LOW</option>
</select>
<select id="category">
<option value="ALL">Все категории</option>
<option>job</option><option>microtask</option><option>airdrop</option>
<option>testnet</option><option>affiliate</option><option>digital</option>
</select>
<select id="status">
<option value="ALL">Все статусы</option>
<option>new</option><option>reviewing</option>
<option>working</option><option>completed</option><option>rejected</option>
</select>
</div>

<div id="jobs"></div>

<div class="panel">
<h2>Последние сканирования</h2>
<div id="scans" class="small"></div>
</div>

<div class="small">
Система ищет и организует возможности. Она не гарантирует доход,
не подтверждает работодателей и не выполняет финансовые операции.
Проверяй условия каждой платформы самостоятельно.
</div>
</main>

<script>
let DATA={jobs:[]};

function esc(v){
 return String(v??"").replace(/[&<>"']/g,c=>({
 "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
 }[c]));
}

async function api(path,body){
 const r=await fetch(path,{
  method:body?"POST":"GET",
  headers:{"Content-Type":"application/json"},
  body:body?JSON.stringify(body):undefined
 });
 const d=await r.json();
 if(!r.ok)throw Error(d.error||"HTTP "+r.status);
 return d;
}

function render(){
 const q=document.getElementById("search").value.toLowerCase();
 const l=document.getElementById("level").value;
 const c=document.getElementById("category").value;
 const s=document.getElementById("status").value;

 const items=DATA.jobs.filter(j=>
  (j.title||"").toLowerCase().includes(q) &&
  (l==="ALL"||j.priority_level===l) &&
  (c==="ALL"||j.category===c) &&
  (s==="ALL"||j.status===s)
 );

 document.getElementById("jobs").innerHTML=items.map(j=>`
 <div class="job">
  <h3>${esc(j.title)}</h3>
  <div class="small">
   ${esc(j.source)} · ${esc(j.category)} · ${esc(j.status)}
  </div>
  <span class="tag">${esc(j.priority_level)} ${Number(j.priority_score)||0}/100</span>
  <span class="tag">${esc(j.eligibility)}</span>
  <span class="tag">${esc(j.risk)}</span>
  <div class="small">Вознаграждение: ${esc(j.reward)}</div>
  <div class="small">${esc(j.notes)}</div>
  <p><a href="${esc(j.url)}" target="_blank" rel="noopener">Открыть источник ↗</a></p>
  <div class="forms">
   <select id="st${j.id}">
    ${["new","reviewing","working","completed","rejected"].map(x=>
     `<option ${j.status===x?"selected":""}>${x}</option>`
    ).join("")}
   </select>
   <button onclick="changeStatus(${j.id})">Сохранить статус</button>
  </div>
 </div>`).join("") || "<p>Нет предложений по этим фильтрам.</p>";
}

async function load(){
 try{
  DATA=await api("/api/data");
  document.getElementById("total").textContent=DATA.total;
  document.getElementById("high").textContent=DATA.levels?.HIGH||0;
  document.getElementById("working").textContent=DATA.statuses?.working||0;
  document.getElementById("newitems").textContent=DATA.state?.new_items||0;

  document.getElementById("engine").textContent=
   "Сканер: "+(DATA.state.running?"работает":"ожидает")+
   " · Последний запуск: "+(DATA.state.last_scan||"ещё не запускался");

  document.getElementById("payments").textContent=
   (DATA.earnings||[]).map(x=>x.total+" "+x.currency).join(" · ")||
   "Выплат пока нет";

  document.getElementById("scans").innerHTML=(DATA.scans||[]).map(x=>
   `<div>${esc(x.date)} · ${esc(x.source)} · найдено ${x.found}, новых ${x.added} ${x.error?"· "+esc(x.error):""}</div>`
  ).join("");

  render();
 }catch(e){
  document.getElementById("engine").textContent="Ошибка: "+e.message;
 }
}

async function scan(){
 try{
  document.getElementById("engine").textContent="Сканирование запущено...";
  await api("/api/scan",{});
  await load();
 }catch(e){alert(e.message)}
}

async function addItem(){
 const title=document.getElementById("newtitle").value.trim();
 const url=document.getElementById("newurl").value.trim();
 const category=document.getElementById("newcat").value;
 if(!title||!url){alert("Заполни название и ссылку");return}
 try{
  await api("/api/add",{title,url,category});
  document.getElementById("newtitle").value="";
  document.getElementById("newurl").value="";
  await load();
 }catch(e){alert(e.message)}
}

async function addPayment(){
 const amount=Number(document.getElementById("amount").value);
 const currency=document.getElementById("currency").value;
 const note=document.getElementById("paynote").value.trim();
 if(!Number.isFinite(amount)||amount<=0){alert("Укажи корректную сумму");return}
 try{
  await api("/api/earning",{amount,currency,note});
  document.getElementById("amount").value="";
  document.getElementById("paynote").value="";
  await load();
 }catch(e){alert(e.message)}
}

async function changeStatus(id){
 try{
  const status=document.getElementById("st"+id).value;
  await api("/api/status",{id,status});
  await load();
 }catch(e){alert(e.message)}
}

["search","level","category","status"].forEach(id=>
 document.getElementById(id).addEventListener(
  id==="search"?"input":"change",render
 )
);

load();
setInterval(load,30000);
</script>
</body>
</html>
"""

# --------------------------------------------------
# HTTP API
# --------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def send_json(self, code, payload):
        body = json.dumps(
            payload, ensure_ascii=False
        ).encode("utf-8")

        self.send_response(code)
        self.send_header(
            "Content-Type", "application/json; charset=utf-8"
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size > 20000:
            raise ValueError("Request too large")
        raw = self.rfile.read(size)
        return json.loads(raw.decode("utf-8") or "{}")

    def do_GET(self):
        path = self.path.split("?")[0]

        if path == "/":
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/html; charset=utf-8"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/data":
            self.send_json(200, dashboard_data())
            return

        self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        path = self.path.split("?")[0]

        try:
            data = self.read_json()

            if path == "/api/scan":
                threading.Thread(
                    target=scan_all, daemon=True
                ).start()
                self.send_json(200, {"ok": True})
                return

            if path == "/api/add":
                title = str(data.get("title", "")).strip()[:300]
                url = str(data.get("url", "")).strip()
                category = str(data.get("category", "microtask"))

                allowed = {
                    "job", "microtask", "airdrop",
                    "testnet", "affiliate", "digital"
                }

                if not title or not valid_url(url):
                    raise ValueError("Название и корректная HTTP(S) ссылка обязательны")

                if category not in allowed:
                    raise ValueError("Unknown category")

                added = save_opportunity(
                    "Manual", title, url, category
                )

                self.send_json(200, {
                    "ok": True,
                    "added": added,
                    "message": "Added" if added else "Already exists"
                })
                return

            if path == "/api/status":
                item_id = int(data.get("id", 0))
                status = str(data.get("status", ""))

                allowed = {
                    "new", "reviewing", "working",
                    "completed", "rejected"
                }

                if status not in allowed:
                    raise ValueError("Invalid status")

                with connect() as db:
                    cur = db.execute("""
                        UPDATE opportunities
                        SET status=?, updated=?
                        WHERE id=?
                    """, (status, now(), item_id))
                    db.commit()

                if cur.rowcount == 0:
                    raise ValueError("Opportunity not found")

                self.send_json(200, {"ok": True})
                return

            if path == "/api/earning":
                amount = float(data.get("amount", 0))
                currency = str(data.get("currency", "EUR"))[:10]
                note = str(data.get("note", ""))[:300]

                if amount <= 0 or amount > 100000000:
                    raise ValueError("Invalid amount")

                with connect() as db:
                    db.execute("""
                        INSERT INTO earnings(source,amount,currency,note,date)
                        VALUES(?,?,?,?,?)
                    """, ("Manual", amount, currency, note, now()))
                    db.commit()

                self.send_json(200, {"ok": True})
                return

            self.send_json(404, {"error": "Not found"})

        except Exception as exc:
            self.send_json(400, {"error": str(exc)})

    def log_message(self, fmt, *args):
        logging.info(fmt % args)

# --------------------------------------------------
# START
# --------------------------------------------------

def main():
    init_db()

    print("""
========================================
       AUTO MONEY AI MAX v3.0
========================================
Dashboard: http://127.0.0.1:8765
Sources: WWR, Arbeitnow, Remotive
Database: data/money.db
Scan interval: 6 hours

The scanner discovers opportunities.
It does not guarantee or automatically
generate income.
========================================
""")

    threading.Thread(
        target=scheduler, daemon=True
    ).start()

    server = ThreadingHTTPServer((HOST, PORT), Handler)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping AUTO MONEY AI...")
    finally:
        server.server_close()

if __name__ == "__main__":
    main()
