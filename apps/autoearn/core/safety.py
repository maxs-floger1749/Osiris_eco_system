"""Policy gate: planning is allowed; consequential actions need approval."""

APPROVAL_REQUIRED = {
    "submit_application",
    "send_message",
    "publish_content",
    "make_payment",
    "crypto_transaction",
    "create_account",
    "change_account_settings",
    "delete_data",
    "install_code",
    "deploy_code",
}

BLOCKED = {
    "bypass_captcha",
    "fake_identity",
    "evade_kyc",
    "steal_credentials",
    "malware",
    "spam",
}

def check_action(action):
    action = str(action).strip().lower()
    if action in BLOCKED:
        return {"allowed": False, "approval_required": False,
                "reason": "Запрещённое действие"}
    if action in APPROVAL_REQUIRED:
        return {"allowed": False, "approval_required": True,
                "reason": "Требуется подтверждение пользователя"}
    return {"allowed": True, "approval_required": False,
            "reason": "Разрешено политикой локального ядра"}
