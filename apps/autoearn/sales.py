"""Simple local sales CRM and proposal generator for Autoearn."""
import sqlite3
from datetime import datetime, timezone

def now():
    return datetime.now(timezone.utc).isoformat()

def init(db_path):
    with sqlite3.connect(db_path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS leads(
            id INTEGER PRIMARY KEY, company TEXT NOT NULL, contact TEXT DEFAULT '',
            niche TEXT DEFAULT '', need TEXT DEFAULT '', channel TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new', budget REAL DEFAULT 0,
            next_followup TEXT DEFAULT '', notes TEXT DEFAULT '',
            created TEXT NOT NULL, updated TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status)")

def list_leads(db_path):
    with sqlite3.connect(db_path) as db:
        db.row_factory=sqlite3.Row
        return [dict(x) for x in db.execute("SELECT * FROM leads ORDER BY updated DESC,id DESC LIMIT 500")]

def add_lead(db_path, data):
    company=str(data.get("company","")).strip()[:200]
    if not company:
        raise ValueError("Укажите компанию или имя клиента")
    vals=(company,str(data.get("contact",""))[:200],str(data.get("niche",""))[:120],
          str(data.get("need",""))[:1000],str(data.get("channel",""))[:120],
          max(0,float(data.get("budget",0) or 0)),str(data.get("next_followup",""))[:40],
          str(data.get("notes",""))[:2000],now(),now())
    with sqlite3.connect(db_path) as db:
        cur=db.execute("""INSERT INTO leads(company,contact,niche,need,channel,budget,next_followup,notes,created,updated)
        VALUES(?,?,?,?,?,?,?,?,?,?)""",vals)
        return cur.lastrowid

def update_lead(db_path, data):
    allowed={"new","contacted","replied","meeting","proposal","won","lost"}
    status=str(data.get("status","new"))
    if status not in allowed: raise ValueError("Недопустимый статус")
    with sqlite3.connect(db_path) as db:
        cur=db.execute("UPDATE leads SET status=?,notes=?,next_followup=?,updated=? WHERE id=?",
          (status,str(data.get("notes",""))[:2000],str(data.get("next_followup",""))[:40],now(),int(data["id"])))
        if not cur.rowcount: raise ValueError("Клиент не найден")

def proposal(data):
    company=str(data.get("company","клиент")).strip() or "клиент"
    need=str(data.get("need","автоматизация повторяющихся процессов")).strip()
    niche=str(data.get("niche","вашей компании")).strip()
    return (f"Здравствуйте! Изучил направление {niche} и вижу возможность упростить задачу: {need}.\n\n"
      "Предлагаю короткий пилот: сначала согласуем один измеримый процесс, затем соберу прототип "
      "автоматизации (например, обработка заявок, Telegram-бот, уведомления или отчётность). "
      "До начала зафиксируем объём, сроки, критерии приёмки и стоимость.\n\n"
      "Если актуально, ответьте, пожалуйста, кто отвечает за этот процесс и когда удобно обсудить "
      f"задачу на 15 минут.\n\nС уважением,\n{company}")
