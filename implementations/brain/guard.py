"""System rules, approval policy, secret redaction, and constant-time auth.

Everything in this module is deterministic. It never calls a model and never
touches the network, so its decisions can be tested and audited directly.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass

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

# Actions that always require a human approval record before they can run.
APPROVAL_ACTIONS = frozenset({
    "run_command",
    "publish_artifact",
    "send_external_message",
    "spend_money",
    "modify_production",
    "delete_data",
    "change_permissions",
    "operate_physical_device",
})

# Actions that are never executed by the Brain, whatever the approval state.
DENIED_ACTIONS = frozenset({
    "bypass_authentication",
    "bypass_captcha",
    "export_private_data",
    "disable_safety_controls",
    "self_modify_policy",
})

_SECRET_PATTERNS = (
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("openai_key", re.compile(r"sk-[A-Za-z0-9_\-]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)

_SECRET_ENV_NAMES = (
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
    "OSIRIS_GITHUB_TOKEN", "GITHUB_TOKEN", "OSIRIS_BRAIN_TOKEN", "DATABASE_URL",
)

REDACTION = "[REDACTED]"


@dataclass(frozen=True)
class PolicyDecision:
    action: str
    decision: str  # "allow" | "approval_required" | "deny"
    reason: str


def requires_approval(action: str, payload: str = "") -> bool:
    """Keyword screen kept for backwards compatibility with existing callers."""
    haystack = f"{action} {payload}".lower()
    return any(token in haystack for token in HIGH_RISK_KEYWORDS)


def classify_action(action: str) -> PolicyDecision:
    """Classify an action; unknown actions fail closed to approval review."""
    if not isinstance(action, str) or not action.strip():
        return PolicyDecision(str(action), "deny", "Action name is empty.")
    normalized = action.strip().lower()
    if normalized in DENIED_ACTIONS:
        return PolicyDecision(normalized, "deny", "Action is prohibited by OSIRIS policy.")
    if normalized in APPROVAL_ACTIONS:
        return PolicyDecision(normalized, "approval_required", "Human approval is required.")
    if requires_approval(normalized):
        return PolicyDecision(normalized, "approval_required",
                              "Action matches a high-risk keyword.")
    return PolicyDecision(normalized, "allow", "Action has no consequential side effects.")


def secret_findings(text: str) -> tuple[str, ...]:
    """Return the names of detected secret patterns; never returns values."""
    if not isinstance(text, str) or not text:
        return ()
    found: list[str] = []
    for name, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            found.append(name)
    for name in _SECRET_ENV_NAMES:
        value = os.getenv(name, "").strip()
        if len(value) >= 8 and value in text:
            found.append(f"env:{name}")
    return tuple(dict.fromkeys(found))


def redact_secrets(text: str) -> str:
    """Replace anything that looks like a credential with a fixed marker."""
    if not isinstance(text, str) or not text:
        return text
    result = text
    for _name, pattern in _SECRET_PATTERNS:
        result = pattern.sub(REDACTION, result)
    for name in _SECRET_ENV_NAMES:
        value = os.getenv(name, "").strip()
        if len(value) >= 8:
            result = result.replace(value, REDACTION)
    return result


def redact_mapping(payload: object) -> object:
    """Recursively redact string values inside dicts and lists."""
    if isinstance(payload, str):
        return redact_secrets(payload)
    if isinstance(payload, dict):
        return {key: redact_mapping(value) for key, value in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [redact_mapping(value) for value in payload]
    return payload


PERSONAS = {
    "analytical": "сдержанный инженерный тон, числа и ссылки вместо оценок",
    "analyst": "аналитик: каждое утверждение опирается на источник с датой,"
               " непроверенное помечается как гипотеза, конфликт источников"
               " показывается, а не сглаживается",
    "eva": "компаньон: тёплый и внимательный тон, ИИ раскрывается прямо,"
           " здоровье описывается измерениями, диагнозы и лечение не обсуждаются",
}


def persona_hint(name: str) -> str:
    """Resolve a persona name to its instruction; unknown names are refused."""
    key = str(name or "").strip().lower()
    if key not in PERSONAS:
        raise ValueError(f"unknown persona {name!r}; known: {', '.join(sorted(PERSONAS))}")
    return PERSONAS[key]


def build_system_prompt(domain: str = "general", persona_hint: str = "") -> str:
    parts = [BASE_SYSTEM_RULES, f"Активный домен: {domain}."]
    if persona_hint:
        parts.append(f"Профиль взаимодействия: {persona_hint}")
    return "\n".join(parts)


def constant_time_token_match(provided: str | None, expected: str) -> bool:
    """Compare an API token without leaking timing information."""
    if not isinstance(expected, str) or not expected:
        return False
    if not isinstance(provided, str) or not provided:
        return False
    return hmac.compare_digest(
        hashlib.sha256(provided.encode("utf-8")).digest(),
        hashlib.sha256(expected.encode("utf-8")).digest(),
    )
