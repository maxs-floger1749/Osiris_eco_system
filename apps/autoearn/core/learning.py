from .memory import connect, remember

def report():
    with connect() as db:
        total = db.execute(
            "SELECT COUNT(*) FROM ai_decisions"
        ).fetchone()[0]

        completed = db.execute("""
            SELECT COUNT(*) FROM ai_decisions
            WHERE outcome IN ('success','failure')
        """).fetchone()[0]

        groups = db.execute("""
            SELECT
                COALESCE(o.source, 'Unknown') AS source,
                COUNT(*) AS attempts,
                SUM(CASE WHEN d.outcome='success' THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN d.outcome='failure' THEN 1 ELSE 0 END) AS losses,
                SUM(CASE WHEN d.outcome='pending' THEN 1 ELSE 0 END) AS pending,
                AVG(d.actual_value) AS avg_amount
            FROM ai_decisions d
            LEFT JOIN opportunities o ON o.id=d.task_id
            GROUP BY COALESCE(o.source, 'Unknown')
            ORDER BY wins DESC, attempts DESC
        """).fetchall()

    print("===== AUTO MONEY AI LEARNING REPORT =====")
    print("Decision records:", total)
    print("Decisions with confirmed outcomes:", completed)

    if completed == 0:
        print("\nПока нет подтвержденных результатов.")
        print("Отмечай задания как success или failure после проверки.")
        return

    for row in groups:
        source, attempts, wins, losses, pending, avg_amount = row
        judged = wins + losses
        rate = (wins / judged * 100) if judged else 0

        print(f"\nSource: {source}")
        print(f"  Attempts: {attempts}")
        print(f"  Success: {wins}")
        print(f"  Failure: {losses}")
        print(f"  Pending: {pending}")
        if judged:
            print(f"  Confirmed success rate: {rate:.1f}%")
        if avg_amount is not None:
            print(f"  Average recorded amount: {avg_amount:.2f}")

        if judged < 3:
            print("  Recommendation: collect more evidence")
        elif rate >= 60:
            print("  Recommendation: consider higher priority")
        elif rate <= 25:
            print("  Recommendation: investigate source quality")
        else:
            print("  Recommendation: keep monitoring")

def record_feedback(decision_id, outcome, amount=None):
    if outcome not in ("success", "failure", "skipped"):
        raise ValueError("Outcome must be success, failure or skipped")

    with connect() as db:
        row = db.execute(
            "SELECT id FROM ai_decisions WHERE id=?",
            (decision_id,)
        ).fetchone()

        if not row:
            raise ValueError("Decision ID not found")

        db.execute("""
            UPDATE ai_decisions
            SET outcome=?, actual_value=?, updated=datetime('now')
            WHERE id=?
        """, (outcome, amount, decision_id))

    remember(
        f"Decision {decision_id}: {outcome}; actual amount={amount}",
        kind="feedback"
    )
    print("Feedback saved.")

def recommendations():
    with connect() as db:
        rows = db.execute("""
            SELECT
                COALESCE(o.source,'Unknown') AS source,
                SUM(CASE WHEN d.outcome='success' THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN d.outcome='failure' THEN 1 ELSE 0 END) AS losses
            FROM ai_decisions d
            LEFT JOIN opportunities o ON o.id=d.task_id
            WHERE d.outcome IN ('success','failure')
            GROUP BY COALESCE(o.source,'Unknown')
        """).fetchall()

    print("===== STRATEGY SUGGESTIONS =====")
    for source, wins, losses in rows:
        total = wins + losses
        if total < 3:
            continue
        rate = wins / total
        if rate >= 0.6:
            print(f"{source}: candidate for increased priority ({rate:.0%} success)")
        elif rate <= 0.25:
            print(f"{source}: investigate or reduce priority ({rate:.0%} success)")
        else:
            print(f"{source}: continue monitoring ({rate:.0%} success)")

    print("\nSuggestions only. No ranking or source settings were changed.")
