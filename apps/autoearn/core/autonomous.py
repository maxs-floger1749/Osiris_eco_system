import json
import time
import traceback
from datetime import datetime
from pathlib import Path

from core.planner import build_plan

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "logs" / "autonomous.log"
STATE = ROOT / "data" / "autonomous_state.json"


def write_log(message):
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(
            f"[{datetime.now().isoformat(timespec='seconds')}] "
            f"{message}\n"
        )


def run_cycle():
    result = {
        "started": datetime.now().isoformat(),
        "scan": "not_run",
        "plan": "not_run",
        "error": None,
    }

    try:
        # Используем существующий сканер вакансий.
        import max
        max.init_db()
        max.scan_all()
        result["scan"] = "completed"

        # Формируем план на основе существующей базы.
        plan = build_plan()
        result["plan"] = "completed"
        result["candidates"] = len(plan) if plan is not None else 0

    except Exception as exc:
        result["error"] = str(exc)
        write_log(traceback.format_exc())

    result["finished"] = datetime.now().isoformat()

    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    write_log(json.dumps(result, ensure_ascii=False))
    return result


if __name__ == "__main__":
    print("AUTO MONEY AI — автономный цикл")
    print(json.dumps(run_cycle(), ensure_ascii=False, indent=2))
