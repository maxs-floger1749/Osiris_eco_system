import os
import sqlite3
import requests
import feedparser
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "money.db")

SOURCES = {
    "We Work Remotely": "rss",
    "Arbeitnow": "api",
}

HEADERS = {
    "User-Agent": "AUTO-MONEY-AI/2.1 (personal job discovery)"
}

def get_jobs(source):
    if source == "We Work Remotely":
        url = "https://weworkremotely.com/remote-jobs.rss"
        response = requests.get(url, headers=HEADERS, timeout=25)
        response.raise_for_status()
        feed = feedparser.parse(response.content)

        return [
            {
                "title": item.get("title", "Untitled"),
                "url": item.get("link", ""),
            }
            for item in feed.entries[:50]
        ]

    if source == "Arbeitnow":
        url = "https://www.arbeitnow.com/api/job-board-api?page=1"
        response = requests.get(url, headers=HEADERS, timeout=25)
        response.raise_for_status()
        payload = response.json()

        jobs = payload.get("data", [])
        if isinstance(payload, list):
            jobs = payload

        result = []
        for item in jobs[:100]:
            result.append({
                "title": item.get("title", "Untitled"),
                "url": item.get("url", ""),
            })
        return result

    return []

def scan():
    print("\n===== FREELANCE HUNTER v2.1 =====")
    total = 0

    with sqlite3.connect(DB) as db:
        for source in SOURCES:
            print(f"\nChecking: {source}")

            try:
                jobs = get_jobs(source)

                for item in jobs:
                    title = item["title"]
                    link = item["url"]

                    if not link:
                        continue

                    exists = db.execute(
                        "SELECT 1 FROM opportunities WHERE url=?",
                        (link,)
                    ).fetchone()

                    if exists:
                        continue

                    db.execute("""
                        INSERT INTO opportunities
                        (source,title,url,reward,status,created)
                        VALUES (?,?,?,?,?,?)
                    """, (
                        source,
                        title,
                        link,
                        "Not specified",
                        "new",
                        datetime.now().isoformat()
                    ))

                    print("[NEW]", title)
                    print(link)
                    total += 1

                db.commit()
                print("Fetched:", len(jobs))

            except Exception as error:
                print("[ERROR]", source, error)

    print("\n============================")
    print("New opportunities:", total)
    print("Scanner completed.")

if __name__ == "__main__":
    scan()
