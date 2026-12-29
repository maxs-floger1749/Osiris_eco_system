#!/usr/bin/env python3
"""AUTO MONEY AI MAX — Russia-focused opportunity tracker. Python stdlib only."""
import json, os, re, sqlite3, threading, time, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sales

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"data"; DATA.mkdir(exist_ok=True)
DB=DATA/"autoearn.db"
CFG=json.loads((ROOT/"config.json").read_text(encoding="utf-8"))
LOCK=threading.Lock()
STATE={"running":False,"last_scan":None,"last_error":None,"added":0}

def now(): return datetime.now(timezone.utc).isoformat()
def connect():
    db=sqlite3.connect(DB,timeout=30); db.row_factory=sqlite3.Row; return db

def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS opportunities(
        id INTEGER PRIMARY KEY, source TEXT NOT NULL,title TEXT NOT NULL,url TEXT NOT NULL UNIQUE,
        description TEXT DEFAULT '',salary TEXT DEFAULT '',currency TEXT DEFAULT 'RUB',
        category TEXT DEFAULT 'job',remote INTEGER DEFAULT 1,region TEXT DEFAULT 'Russia',
        score INTEGER DEFAULT 0,risk TEXT DEFAULT 'REVIEW',status TEXT DEFAULT 'new',
        created TEXT NOT NULL,updated TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS earnings(
        id INTEGER PRIMARY KEY,source TEXT NOT NULL,amount REAL NOT NULL,currency TEXT NOT NULL DEFAULT 'RUB',
        note TEXT DEFAULT '',created TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS scans(
        id INTEGER PRIMARY KEY,source TEXT,found INTEGER,added INTEGER,error TEXT,created TEXT)""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_opp_score ON opportunities(score DESC)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_opp_status ON opportunities(status)")
    sales.init(DB)

def request(url,headers=None):
    h={"User-Agent":"Autoearn/1.0 (personal job search)","Accept":"application/json, application/rss+xml, application/xml"}
    if headers: h.update(headers)
    req=urllib.request.Request(url,headers=h)
    with urllib.request.urlopen(req,timeout=25) as r: return r.read()

def score(title,desc=""):
    text=(title+" "+desc).lower()
    good=["удаленно","удалённо","дистанционно","фриланс","подработка","без опыта","начинающий","контент","тексты","перевод","дизайн","разработка","python","бот","автоматизация","ассистент","оператор","поддержка","ввод данных","разметка","нейросет"]
    bad=["офис","вахта","переезд","обучение платное","взнос","оплатите регистрацию","покупка курса","безлимитный доход"]
    n=35+sum(9 for x in good if x in text)-sum(18 for x in bad if x in text)
    return max(0,min(100,n)), ("SUSPICIOUS" if any(x in text for x in ["взнос","оплатите регистрацию","покупка курса","гарантированный доход"]) else "REVIEW")

def hh_source():
    out=[]
    for page in range(int(CFG["hh_pages"])):
        q=urllib.parse.urlencode({"area":113,"schedule":"remote","per_page":100,"page":page,"order_by":"publication_time"})
        payload=json.loads(request("https://api.hh.ru/vacancies?"+q).decode())
        for x in payload.get("items",[]):
            url=x.get("alternate_url","")
            if url: out.append({"title":x.get("name","Без названия"),"url":url,"description":x.get("snippet",{}).get("requirement","") or "","salary":json.dumps(x.get("salary"),ensure_ascii=False) if x.get("salary") else ""})
    return out

def rss_source(name,url):
    root=ET.fromstring(request(url))
    out=[]
    for item in root.findall(".//item"):
        link=item.findtext("link","")
        if link: out.append({"title":item.findtext("title","Без названия"),"url":link,"description":item.findtext("description","")})
    for item in root.findall(".//{*}entry"):
        link=next((x.attrib.get("href","") for x in item.findall("{*}link") if x.attrib.get("href")),"")
        if link: out.append({"title":item.findtext("{*}title","Без названия"),"url":link,"description":item.findtext("{*}summary","")})
    return out

def sources():
    result={"hh.ru Россия":hh_source}
    for item in CFG.get("rss_feeds",[]):
        result[item["name"]]=lambda item=item: rss_source(item["name"],item["url"])
    return result

def save(source,item):
    title=(item.get("title") or "Без названия").strip()[:500]; url=item.get("url","").strip()
    if not url.startswith(("https://","http://")): return False
    desc=re.sub("<[^>]+>"," ",item.get("description",""))[:3000]
    points,risk=score(title,desc)
    with connect() as db:
        cur=db.execute("""INSERT OR IGNORE INTO opportunities(source,title,url,description,salary,currency,category,remote,region,score,risk,status,created,updated)
        VALUES(?,?,?,?,?,'RUB','job',1,'Russia',?,?,'new',?,?)""",(source,title,url,desc,item.get("salary",""),points,risk,now(),now()))
        return cur.rowcount==1

def scan_all():
    if not LOCK.acquire(blocking=False): return {"busy":True}
    STATE["running"]=True; total=0; report=[]
    try:
        for name,fn in sources().items():
            found=added=0; error=""
            try:
                items=fn(); found=len(items)
                for item in items: added+=int(save(name,item))
                total+=added
            except Exception as e: error=f"{type(e).__name__}: {e}"
            with connect() as db: db.execute("INSERT INTO scans(source,found,added,error,created) VALUES(?,?,?,?,?)",(name,found,added,error,now()))
            report.append({"source":name,"found":found,"added":added,"error":error})
        STATE.update(last_scan=now(),last_error=None,added=total)
        return {"added":total,"sources":report}
    except Exception as e:
        STATE["last_error"]=str(e); raise
    finally:
        STATE["running"]=False; LOCK.release()

def payload():
    with connect() as db:
        jobs=[dict(x) for x in db.execute("SELECT * FROM opportunities ORDER BY score DESC,id DESC LIMIT 500")]
        earnings=[dict(x) for x in db.execute("SELECT * FROM earnings ORDER BY id DESC LIMIT 100")]
        counts={x["status"]:x["n"] for x in db.execute("SELECT status,COUNT(*) n FROM opportunities GROUP BY status")}
        total=db.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
    return {"jobs":jobs,"earnings":earnings,"counts":counts,"total":total,"state":STATE,"config":CFG,"leads":sales.list_leads(DB)}

PAGE="""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Autoearn MAX Россия</title>
<style>body{font:16px system-ui;background:#101827;color:#eef2ff;margin:0;padding:20px}main{max-width:1000px;margin:auto}.card{background:#1d2a3e;border-radius:14px;padding:16px;margin:12px 0}button,select,input{padding:10px;border:0;border-radius:8px;margin:4px}button{background:#6ee7b7;color:#10251e;font-weight:bold}.muted{color:#aab8ca}.job{border-top:1px solid #40516b;padding:12px 0}a{color:#7dd3fc}.pill{padding:3px 8px;background:#334155;border-radius:8px}</style>
<main><h1>AUTO MONEY AI MAX · Россия</h1><p class=muted>Российские удалённые вакансии · RUB · ручное подтверждение внешних действий</p>
<div class=card><b id=total>—</b> возможностей · <span id=state></span><p><button onclick=scan()>Сканировать сейчас</button><button onclick=load()>Обновить</button></p><div id=report></div></div>
<div class=card><h3>Фильтр и заявки</h3><input id=q placeholder='Поиск по названию' oninput=render()><select id=st onchange=render()><option value=all>Все статусы</option><option>new</option><option>review</option><option>applied</option><option>rejected</option><option>done</option></select><div id=jobs></div></div>
<div class=card><h3>Учёт выплат</h3><input id=amount type=number min=0 step=.01 placeholder='Сумма RUB'><input id=origin placeholder='Источник выплаты'><button onclick=earning()>Записать выплату</button><div id=earnings></div></div>
<div class=card><h3>Поиск клиентов · AI-автоматизация</h3><p class=muted>CRM клиентов и подготовка коммерческих предложений. Отправка вручную.</p><input id=company placeholder='Компания / клиент'><input id=contact placeholder='Контакт / ссылка'><input id=niche placeholder='Ниша бизнеса'><input id=need placeholder='Задача клиента'><input id=channel placeholder='Канал связи'><button onclick=addLead()>Добавить клиента</button><button onclick=makeProposal()>Составить предложение</button><textarea id=proposal style='width:95%;min-height:130px' placeholder='Черновик предложения'></textarea><div id=leads></div></div>
<script>let data={jobs:[]};async function api(path,body){let r=await fetch(path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});let j=await r.json();if(!r.ok)throw Error(j.error||'Ошибка');return j}
async function load(){data=await api('/api');document.getElementById('total').textContent=data.total;document.getElementById('state').textContent=data.state.running?'Сканирование…':'Готов';render();document.getElementById('leads').innerHTML=(data.leads||[]).map(x=>'<div class=job><b>'+esc(x.company)+'</b> · '+esc(x.status)+'<p>'+esc(x.need)+'</p><select id=l'+x.id+'><option>new</option><option>contacted</option><option>replied</option><option>meeting</option><option>proposal</option><option>won</option><option>lost</option></select><button onclick=leadStatus('+x.id+')>Статус</button></div>').join('')||'Клиентов пока нет';document.getElementById('earnings').innerHTML=data.earnings.map(x=>'<p>'+x.amount+' '+x.currency+' · '+esc(x.source)+'</p>').join('')||'Выплат пока нет'}
async function addLead(){await api('/api/leads',{company:document.getElementById('company').value,contact:document.getElementById('contact').value,niche:document.getElementById('niche').value,need:document.getElementById('need').value,channel:document.getElementById('channel').value});await load()}
async function makeProposal(){let r=await api('/api/proposal',{company:document.getElementById('company').value,need:document.getElementById('need').value,niche:document.getElementById('niche').value});document.getElementById('proposal').value=r.proposal}
async function leadStatus(id){await api('/api/lead-status',{id,status:document.getElementById('l'+id).value});await load()}
function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function render(){let q=document.getElementById('q').value.toLowerCase(),st=document.getElementById('st').value;document.getElementById('jobs').innerHTML=data.jobs.filter(x=>(st==='all'||x.status===st)&&(x.title+' '+x.source).toLowerCase().includes(q)).map(x=>'<div class=job><b>'+esc(x.title)+'</b><p class=muted>'+esc(x.source)+' · '+x.score+'/100 · '+x.risk+' · '+x.status+'</p><a target=_blank rel=noopener href="'+esc(x.url)+'">Открыть источник ↗</a><p><select id=s'+x.id+'><option>new</option><option>review</option><option>applied</option><option>rejected</option><option>done</option></select><button onclick="status('+x.id+')">Сохранить статус</button></p></div>').join('')||'Нет совпадений'}
async function scan(){let r=await api('/api/scan',{});document.getElementById('report').textContent=JSON.stringify(r);await load()}
async function status(id){await api('/api/status',{id,status:document.getElementById('s'+id).value});await load()}
async function earning(){await api('/api/earning',{amount:Number(document.getElementById('amount').value),source:document.getElementById('origin').value});await load()}
load();</script></main></html>"""

class Handler(BaseHTTPRequestHandler):
    def send(self,obj,status=200,ctype="application/json; charset=utf-8"):
        b=obj.encode() if isinstance(obj,str) else json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status); self.send_header("Content-Type",ctype); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path=="/": return self.send(PAGE,ctype="text/html; charset=utf-8")
        if self.path=="/api": return self.send(payload())
        if self.path=="/api/leads": return self.send({"leads":sales.list_leads(DB)})
        self.send({"error":"not found"},404)
    def do_POST(self):
        try: d=json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or b"{}")
        except Exception: return self.send({"error":"invalid json"},400)
        try:
            if self.path=="/api/scan": return self.send(scan_all())
            if self.path=="/api/status":
                if d.get("status") not in {"new","review","applied","rejected","done"}: return self.send({"error":"invalid status"},400)
                with connect() as db: db.execute("UPDATE opportunities SET status=?,updated=? WHERE id=?",(d["status"],now(),int(d["id"])))
                return self.send({"ok":True})
            if self.path=="/api/earning":
                amount=float(d["amount"])
                if amount<=0: raise ValueError("Сумма должна быть положительной")
                with connect() as db: db.execute("INSERT INTO earnings(source,amount,currency,note,created) VALUES(?,?,'RUB','',?)",(d.get("source","Выплата")[:200],amount,now()))
                return self.send({"ok":True})
            if self.path=="/api/leads":
                lead_id=sales.add_lead(DB,d)
                return self.send({"ok":True,"id":lead_id},201)
            if self.path=="/api/lead-status":
                sales.update_lead(DB,d)
                return self.send({"ok":True})
            if self.path=="/api/proposal":
                return self.send({"proposal":sales.proposal(d)})
            return self.send({"error":"not found"},404)
        except Exception as e: return self.send({"error":str(e)},400)
    def log_message(self,*args): pass

def scheduler():
    interval=max(1,int(CFG.get("scan_interval_hours",6)))*3600
    while True:
        time.sleep(interval)
        try:
            print("Плановое сканирование:",scan_all(),flush=True)
        except Exception as e:
            print("Ошибка планового сканирования:",e,flush=True)

def main():
    init_db()
    if os.environ.get("AUTOEARN_SCAN_ON_START","1")=="1":
        try: print("Первое сканирование:",scan_all(),flush=True)
        except Exception as e: print("Ошибка сканирования:",e,flush=True)
    threading.Thread(target=scheduler,daemon=True,name="autoearn-scheduler").start()
    host=CFG.get("host","127.0.0.1"); port=int(CFG.get("port",8765))
    print(f"AUTO MONEY AI MAX Россия · http://{host}:{port}",flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=="__main__": main()
