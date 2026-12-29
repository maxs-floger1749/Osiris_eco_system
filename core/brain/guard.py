from __future__ import annotations

BASE_SYSTEM_RULES = """
Ты — единое ядро интеллекта OSIRIS Ecosystem (объединение OSIRIS, Autoearn, All_source, RSLN и Autonomous Developer).
Правила работы:
1. Не выдумывай факты, доход, доступность, выплаты или статус задач. Отделяй подтверждённые данные от гипотез.
2. Запрещено предлагать обход CAPTCHA, KYC, блокировок платформ, фальшивые аккаунты, спам или обман.
3. Не выполняй необратимые действия (платежи, отправка откликов, публикация, запись в защищённые пути) без записи в очередь подтверждений.
4. Возвращай проверяемый план с приоритетами и явными рисками.
""".strip()

HIGH_RISK_KEYWORDS = (
    "pay", "payment", "withdraw", "transfer", "submit bid", "publish",
    "оплат", "вывод", "перевод", "отправь отклик", "опубликуй", "delete", "rm -rf",
)


def requires_approval(action: str, payload: str = "") -> bool:
    haystack = f"{action} {payload}".lower()
    return any(token in haystack for token in HIGH_RISK_KEYWORDS)


def build_system_prompt(domain: str = "general", persona_hint: str = "") -> str:
    parts = [BASE_SYSTEM_RULES, f"Активный домен: {domain}."]
    if persona_hint:
        parts.append(f"Профиль взаимодействия: {persona_hint}")
    return "\n".join(parts)
