import os
import sqlite3
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(ROOT, "data", "money.db")

os.makedirs(os.path.dirname(DB), exist_ok=True)

def connect():
    return sqlite3.connect(DB)

def initialize():
    with connect() as db:
        db.execute("""
        CREATE TABLE IF NOT EXISTS opportunities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            title TEXT,
            url TEXT,
            reward TEXT,
            status TEXT DEFAULT 'new',
            created TEXT
        )
        """)
        db.execute("""
        CREATE TABLE IF NOT EXISTS earnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            amount REAL,
            currency TEXT,
            note TEXT,
            date TEXT
        )
        """)
    print("Database initialized.")

def add_opportunity():
    source = input("Platform: ")
    title = input("Task title: ")
    url = input("Task URL: ")
    reward = input("Advertised reward: ")
    with connect() as db:
        db.execute(
            "INSERT INTO opportunities VALUES (NULL,?,?,?,?,?,?)",
            (source, title, url, reward, "new", datetime.now().isoformat())
        )
    print("Opportunity saved.")

def show_opportunities():
    with connect() as db:
        rows = db.execute(
            "SELECT id,source,title,reward,status,url FROM opportunities ORDER BY id DESC"
        ).fetchall()
    if not rows:
        print("No opportunities yet.")
    for row in rows:
        print("\n", row)

def add_earning():
    source = input("Income source: ")
    amount = float(input("Received amount: "))
    currency = input("Currency (EUR/USD/BTC): ").upper()
    note = input("Payment note: ")
    with connect() as db:
        db.execute(
            "INSERT INTO earnings VALUES (NULL,?,?,?,?,?)",
            (source, amount, currency, note, datetime.now().isoformat())
        )
    print("Verified payment recorded.")

def report():
    with connect() as db:
        rows = db.execute("""
            SELECT currency, SUM(amount), COUNT(*)
            FROM earnings GROUP BY currency
        """).fetchall()
        total = db.execute(
            "SELECT COUNT(*) FROM opportunities"
        ).fetchone()[0]
    print("\n===== AUTO MONEY REPORT =====")
    print("Opportunities:", total)
    print("Recorded payments:")
    for currency, amount, count in rows:
        print(f"{currency}: {amount:.8f} ({count} payments)")
    print("=============================")

def menu():
    initialize()
    while True:
        print("""
================================
       AUTO MONEY AI v1.0
================================
1. Add earning opportunity
2. View opportunities
3. Record received payment
4. Financial report
5. Exit
================================
""")
        choice = input("Select: ").strip()
        try:
            if choice == "1":
                add_opportunity()
            elif choice == "2":
                show_opportunities()
            elif choice == "3":
                add_earning()
            elif choice == "4":
                report()
            elif choice == "5":
                print("AUTO MONEY AI stopped.")
                break
            else:
                print("Invalid choice.")
        except (ValueError, sqlite3.Error) as error:
            print("Error:", error)

if __name__ == "__main__":
    menu()
