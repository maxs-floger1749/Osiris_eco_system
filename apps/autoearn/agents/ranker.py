import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "money.db"

TARGET_COUNTRY = "Germany"

GOOD = {
    "beginner": 18,
    "junior": 18,
    "entry level": 20,
    "no experience": 25,
    "virtual assistant": 18,
    "data entry": 15,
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
}

BAD = {
    "senior": -20,
    "principal": -25,
    "director": -20,
    "vice president": -25,
    "10 years": -20,
    "phd required": -20,
    "onsite": -25,
    "on-site": -25,
    "relocation required": -20,
}

FINANCIAL_RISK = [
    "trader",
    "trading",
    "forex",
    "stock options",
    "funded account",
    "profit share",
    "investment",
    "crypto trading",
]

RESTRICTED = [
    "us only",
    "usa only",
    "united states only",
    "canada only",
    "canadian residents",
    "uk only",
    "arizona residents only",
]

ACCESSIBLE_HINTS = [
    "worldwide",
    "work from anywhere",
    "anywhere in the world",
    "europe",
    "european union",
    "germany",
    "emea",
]

def evaluate(title, source):
    text = (title or "").lower()
    score = 35
    reasons = []

    for word, points in GOOD.items():
        if word in text:
            score += points
            reasons.append("+" + word)

    for word, points in BAD.items():
        if word in text:
            score += points
            reasons.append(str(points) + " " + word)

    score = max(0, min(100, score))

    if score >= 65:
        level = "HIGH"
    elif score >= 45:
        level = "MEDIUM"
    else:
        level = "LOW"

    if any(word in text for word in FINANCIAL_RISK):
        eligibility = "FINANCIAL_RISK"
        work_type = "TRADING_OR_INVESTMENT"
        reasons.append("Не обычная фриланс-работа")
    elif any(word in text for word in RESTRICTED):
        eligibility = "REGION_RESTRICTED"
        work_type = "JOB"
        reasons.append("Ограничение по стране/региону")
    elif any(word in text for word in ACCESSIBLE_HINTS):
        eligibility = "POSSIBLY_ACCESSIBLE"
        work_type = "JOB"
        reasons.append("Есть международная/европейская подсказка")
    else:
        eligibility = "CHECK_LOCATION"
        work_type = "JOB"
        reasons.append("Нужно проверить страну найма")

    return score, level, eligibility, work_type, "; ".join(reasons)

def main():
    if not DB.exists():
        print("Database not found:", DB)
        return

    with sqlite3.connect(DB) as db:
        columns = {
            row[1] for row in db.execute(
                "PRAGMA table_info(opportunities)"
            )
        }

        additions = {
            "priority_score": "INTEGER DEFAULT 0",
            "priority_level": "TEXT DEFAULT 'LOW'",
            "eligibility": "TEXT DEFAULT 'CHECK_LOCATION'",
            "work_type": "TEXT DEFAULT 'JOB'",
            "priority_reason": "TEXT DEFAULT ''",
        }

        for name, definition in additions.items():
            if name not in columns:
                db.execute(
                    f"ALTER TABLE opportunities ADD COLUMN {name} {definition}"
                )

        jobs = db.execute(
            "SELECT id, title, source FROM opportunities"
        ).fetchall()

        for job_id, title, source in jobs:
            score, level, eligibility, work_type, reason = evaluate(
                title, source
            )

            db.execute("""
                UPDATE opportunities
                SET priority_score=?,
                    priority_level=?,
                    eligibility=?,
                    work_type=?,
                    priority_reason=?
                WHERE id=?
            """, (
                score, level, eligibility, work_type, reason, job_id
            ))

        db.commit()

        print("\n===== AUTO MONEY AI v2.3 =====")
        print("Country setting:", TARGET_COUNTRY)
        print("Evaluated:", len(jobs))

        print("\n===== ELIGIBILITY REPORT =====")
        for status, count in db.execute("""
            SELECT eligibility, COUNT(*)
            FROM opportunities
            GROUP BY eligibility
            ORDER BY count(*) DESC
        """):
            print(status, count)

        print("\n===== TOP POSSIBLE MATCHES =====")
        rows = db.execute("""
            SELECT title, source, priority_score, eligibility
            FROM opportunities
            WHERE eligibility='POSSIBLY_ACCESSIBLE'
            ORDER BY priority_score DESC
            LIMIT 15
        """).fetchall()

        if not rows:
            print("No confirmed international hints found.")

        for title, source, score, status in rows:
            print(f"\n[{score}/100] [{status}] {title}")
            print("Source:", source)

        print("\n===== NEEDS MANUAL CHECK =====")
        rows = db.execute("""
            SELECT title, eligibility
            FROM opportunities
            WHERE eligibility IN (
                'CHECK_LOCATION', 'REGION_RESTRICTED', 'FINANCIAL_RISK'
            )
            ORDER BY priority_score DESC
            LIMIT 15
        """).fetchall()

        for title, status in rows:
            print(f"[{status}] {title}")

    print("\nRanking completed.")

if __name__ == "__main__":
    main()
