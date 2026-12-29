from .memory import connect, record_decision

def build_plan(limit=10):
    with connect() as db:
        rows = db.execute("""
            SELECT id,source,title,url,reward,status,priority_score,
                   priority_level,eligibility,category,risk
            FROM opportunities
            WHERE lower(COALESCE(status,'new')) IN
                  ('new','pending','saved')
            ORDER BY COALESCE(priority_score,0) DESC, id DESC
            LIMIT ?
        """, (int(limit),)).fetchall()

    plan = []

    for r in rows:
        item = dict(r)
        eligibility = str(item.get("eligibility") or "").upper()
        risk = str(item.get("risk") or "").upper()
        score = int(item.get("priority_score") or 0)

        if eligibility in ("REGION_RESTRICTED", "NOT_ELIGIBLE"):
            continue

        if risk in ("HIGH", "SCAM", "FINANCIAL_RISK", "UNKNOWN"):
            score -= 20

        score = max(0, score)

        item["adjusted_score"] = score
        item["next_step"] = (
            "Проверить требования и доступность вручную"
            if eligibility in ("CHECK_LOCATION", "UNKNOWN", "")
            else "Подготовить план выполнения и проверить условия"
        )

        # Reuse an existing pending decision for this opportunity.
        with connect() as db:
            old = db.execute("""
                SELECT id FROM ai_decisions
                WHERE task_id=?
                  AND decision='review_opportunity'
                  AND outcome='pending'
                ORDER BY id DESC LIMIT 1
            """, (item["id"],)).fetchone()

        if old:
            item["decision_id"] = old["id"]
        else:
            item["decision_id"] = record_decision(
                item["id"],
                "review_opportunity",
                item["next_step"],
                score
            )

        plan.append(item)

    plan.sort(key=lambda x: x["adjusted_score"], reverse=True)
    return plan
