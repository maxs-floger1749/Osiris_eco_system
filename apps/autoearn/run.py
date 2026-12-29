import json
import sqlite3
import threading
import time
import logging
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "money.db"
HOST = "127.0.0.1"
PORT = 8765

logging.basicConfig(
    filename=ROOT / "logs" / "system.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

def get_data():
    with sqlite3.connect(DB) as db:
        db.row_factory = sqlite3.Row

        total = db.execute(
            "SELECT COUNT(*) FROM opportunities"
        ).fetchone()[0]

        earnings = db.execute(
            "SELECT COALESCE(SUM(amount),0) FROM earnings"
        ).fetchone()[0]

        columns = {
            r[1] for r in db.execute(
                "PRAGMA table_info(opportunities)"
            )
        }

        if "priority_score" in columns:
            reason_expr = (
                "priority_reason"
                if "priority_reason" in columns
                else "'' AS priority_reason"
            )
            jobs = db.execute(f"""
                SELECT id, source, title, url, reward, status,
                       priority_score, priority_level,
                       eligibility, {reason_expr}
                FROM opportunities
                ORDER BY priority_score DESC, id DESC
                LIMIT 200
            """).fetchall()
        else:
            jobs = db.execute("""
                SELECT id, source, title, url, reward, status,
                       0 AS priority_score,
                       'UNRANKED' AS priority_level,
                       'CHECK_LOCATION' AS eligibility,
                       '' AS priority_reason
                FROM opportunities
                ORDER BY id DESC
                LIMIT 200
            """).fetchall()

        statuses = {}
        for row in db.execute("""
            SELECT status, COUNT(*) AS n
            FROM opportunities GROUP BY status
        """):
            statuses[row["status"] or "unknown"] = row["n"]

        levels = {}
        if "priority_level" in columns:
            for row in db.execute("""
                SELECT priority_level, COUNT(*) AS n
                FROM opportunities GROUP BY priority_level
            """):
                levels[row["priority_level"] or "unknown"] = row["n"]

        return {
            "total": total,
            "earnings": earnings,
            "statuses": statuses,
            "levels": levels,
            "jobs": [dict(j) for j in jobs]
        }

HTML = r"""
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AUTO MONEY AI v2.4</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#101522;color:#edf2ff;font-family:Arial,sans-serif}
header{padding:22px;background:#182238;border-bottom:1px solid #293650}
h1{margin:0;font-size:23px}
.sub{color:#9eabc4;margin-top:7px;font-size:13px}
main{max-width:1100px;margin:auto;padding:16px}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.card{background:#1b263b;border:1px solid #2a3955;border-radius:13px;padding:15px}
.label{font-size:12px;color:#aab8d0}
.value{font-size:25px;font-weight:bold;margin-top:9px}
.controls{display:flex;gap:8px;flex-wrap:wrap;margin:18px 0}
input,select,button{padding:12px;border-radius:9px;border:1px solid #354766;background:#1b263b;color:white}
input{flex:1;min-width:170px}
button{cursor:pointer;background:#3458a5}
.job{background:#1b263b;border:1px solid #2a3955;border-radius:12px;padding:15px;margin-bottom:10px}
.job h3{margin:0 0 9px;font-size:16px}
.meta{color:#aab8d0;font-size:12px;line-height:1.8}
.tag{display:inline-block;padding:4px 8px;border-radius:6px;background:#293b5c;margin:5px 5px 0 0;font-size:11px}
a{color:#8eb8ff;text-decoration:none}
a:hover{text-decoration:underline}
.empty{padding:25px;text-align:center;color:#aab8d0}
@media(max-width:550px){.stats{grid-template-columns:1fr 1fr}.value{font-size:21px}}
</style>
</head>
<body>
<header>
<h1>⚡ AUTO MONEY AI v2.4</h1>
<div class="sub">Opportunity dashboard · Local control panel</div>
</header>
<main>
<div class="stats">
<div class="card"><div class="label">Всего возможностей</div><div class="value" id="total">—</div></div>
<div class="card"><div class="label">Приоритет HIGH</div><div class="value" id="high">—</div></div>
<div class="card"><div class="label">Учтённые выплаты</div><div class="value" id="earnings">—</div></div>
</div>

<div class="controls">
<input id="search" placeholder="Поиск по названию...">
<select id="filter">
<option value="ALL">Все предложения</option>
<option value="HIGH">HIGH</option>
<option value="MEDIUM">MEDIUM</option>
<option value="LOW">LOW</option>
</select>
<select id="eligibility">
<option value="ALL">Любая доступность</option>
<option value="POSSIBLY_ACCESSIBLE">Возможно доступна</option>
<option value="CHECK_LOCATION">Проверить страну</option>
<option value="REGION_RESTRICTED">Ограничена регионом</option>
<option value="FINANCIAL_RISK">Финансовый риск</option>
</select>
<button onclick="loadData()">Обновить</button>
</div>

<div id="summary" class="meta"></div>
<div id="jobs"></div>
<div class="meta">Обновление данных вручную или автоматически при открытии. Оценки ориентировочные, вакансии требуют проверки.</div>
</main>
<script>
let allJobs=[];

function esc(s){
 return String(s??"").replace(/[&<>"']/g,c=>({
  "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"
 }[c]));
}

function render(){
 const q=document.getElementById("search").value.toLowerCase();
 const f=document.getElementById("filter").value;
 const e=document.getElementById("eligibility").value;

 const jobs=allJobs.filter(j=>{
  const matchText=(j.title||"").toLowerCase().includes(q);
  const matchLevel=f==="ALL"||j.priority_level===f;
  const matchEligibility=e==="ALL"||j.eligibility===e;
  return matchText&&matchLevel&&matchEligibility;
 });

 const target=document.getElementById("jobs");
 if(!jobs.length){
  target.innerHTML='<div class="empty">Нет предложений по выбранным фильтрам.</div>';
  return;
 }

 target.innerHTML=jobs.map(j=>`
 <article class="job">
  <h3>${esc(j.title)}</h3>
  <div class="meta">
   Источник: ${esc(j.source)} · Статус: ${esc(j.status)}
  </div>
  <span class="tag">${esc(j.priority_level)} · ${Number(j.priority_score)||0}/100</span>
  <span class="tag">${esc(j.eligibility)}</span>
  <div class="meta">${esc(j.priority_reason)}</div>
  <div class="meta">Вознаграждение: ${esc(j.reward||"Не указано")}</div>
  <p><a href="${esc(j.url)}" target="_blank" rel="noopener">Открыть вакансию ↗</a></p>
 </article>`).join("");
}

async function loadData(){
 try{
  const response=await fetch("/api/data");
  if(!response.ok)throw new Error("HTTP "+response.status);
  const data=await response.json();

  allJobs=data.jobs||[];
  document.getElementById("total").textContent=data.total;
  document.getElementById("high").textContent=data.levels?.HIGH||0;
  document.getElementById("earnings").textContent=
   Number(data.earnings||0).toFixed(2);
  document.getElementById("summary").textContent=
   "Статусы: "+JSON.stringify(data.statuses||{});
  render();
 }catch(err){
  document.getElementById("jobs").textContent=
   "Ошибка загрузки: "+err.message;
 }
}

document.getElementById("search").addEventListener("input",render);
document.getElementById("filter").addEventListener("change",render);
document.getElementById("eligibility").addEventListener("change",render);

loadData();
</script>
</body>
</html>
"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path

        if path == "/":
            body = HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/data":
            try:
                body = json.dumps(
                    get_data(), ensure_ascii=False
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type","application/json; charset=utf-8")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except Exception:
                logging.exception("API error")
                self.send_error(500,"Database error")
            return

        self.send_error(404)

    def log_message(self, fmt, *args):
        logging.info(fmt % args)

def main():
    if not DB.exists():
        print("Database not found:", DB)
        return

    server=ThreadingHTTPServer((HOST,PORT),Handler)
    print("\nAUTO MONEY AI v2.4")
    print("Dashboard: http://127.0.0.1:8765")
    print("Press CTRL+C to stop")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard...")
    finally:
        server.server_close()

if __name__=="__main__":
    main()
