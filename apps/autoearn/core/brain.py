import os
import time
from .memory import recall
from .planner import build_plan

SYSTEM_RULES = """
Ты — аналитический модуль AUTO MONEY AI.
Твоя задача: анализировать возможности заработка, риски и результаты.
Не выдумывай доход, доступность, выплаты или факты.
Отличай подтверждённые данные от предположений.
Не предлагай обход CAPTCHA, KYC, ограничений платформ,
фальшивые аккаунты, спам или обман.
Не совершай платежи, не отправляй заявки и не публикуй
материалы самостоятельно. Предлагай такие действия на подтверждение.
Возвращай практичный план с приоритетами и проверяемыми шагами.
"""

def local_analysis(question, plan):
    if not plan:
        return (
            "Локальный анализ: подходящих новых возможностей в очереди нет. "
            "Нужно проверить источники сканирования и обновить данные."
        )

    lines = ["Локальный анализ AUTO MONEY AI:"]
    lines.append("Найдено кандидатов для проверки: %d." % len(plan))
    for i, item in enumerate(plan[:5], 1):
        lines.append(
            f"{i}. {item.get('title','Без названия')} "
            f"| score={item.get('adjusted_score',0)} "
            f"| источник={item.get('source','?')}"
        )
        lines.append("   Следующий шаг: " + item["next_step"])

    lines.append(
        "Важно: рейтинг — эвристическая оценка, а не гарантия "
        "получения работы или выплаты."
    )
    return "\n".join(lines)

def cloud_analysis(question, plan):
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return None, "API key not configured"

    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

        context = {
            "question": question,
            "opportunities": plan[:12],
            "recent_memory": recall(10)
        }

        prompt = (
            SYSTEM_RULES
            + "\n\nДанные для анализа:\n"
            + str(context)
        )

        last_error = None

        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                )
                answer = getattr(response, "text", None)

                if answer:
                    return answer, None

                return None, "Empty model response"

            except Exception as exc:
                last_error = exc
                message = str(exc).lower()

                temporary = any(x in message for x in (
                    "503", "429", "unavailable",
                    "resource_exhausted", "deadline",
                    "timeout", "temporarily"
                ))

                if not temporary or attempt == 2:
                    break

                time.sleep(2 ** (attempt + 1))

        return None, (
            f"{type(last_error).__name__}: {last_error}"
            if last_error else "Unknown cloud error"
        )

    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"

def think(question="Проанализируй текущие возможности и предложи следующий шаг.",
          use_cloud=True):
    plan = build_plan()
    local = local_analysis(question, plan)

    if use_cloud:
        cloud, error = cloud_analysis(question, plan)
        if cloud:
            return {
                "mode": "hybrid-cloud",
                "answer": cloud,
                "local_fallback": local,
                "candidates": len(plan)
            }
        return {
            "mode": "local-fallback",
            "answer": local,
            "cloud_status": error,
            "candidates": len(plan)
        }

    return {
        "mode": "local",
        "answer": local,
        "candidates": len(plan)
    }
