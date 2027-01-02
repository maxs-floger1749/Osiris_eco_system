# Osiris_eco_system

Единый монорепозиторий экосистемы **Osiris** и **Autoearn (AUTO MONEY AI MAX)**.

## Архитектура проекта

- **apps/osiris/** — основной OSINT-дашборд и ядро ассистента (Next.js / TypeScript).
- **apps/autoearn/** — система автоматического поиска заказов, CRM, генерации откликов и учёта выплат (AUTO MONEY AI MAX).
- **apps/all-source/** — агрегатор источников данных.
- **platform/osiris-ultimate/** — нативный Android-клиент с локальным инференсом (llama.cpp / JNI) и HUD-интерфейсом.
- **implementations/brain/** — единое ядро OSIRIS: планировщик, очередь задач с зависимостями, параллельный диспетчер, маршрутизатор моделей (free-first + учёт стоимости), память проекта с живой спецификацией (требования, ограничения, отклонённые варианты), проверка результатов, Approval Gate, песочница команд, цикл выполнения и операторский CLI. Индекс реализаций: [implementations/README.md](implementations/README.md). Контракты: [docs/architecture/BRAIN.md](docs/architecture/BRAIN.md).
- **implementations/autonomous_developer/** — автономный агент разработки с политиками безопасности и контролем аренды задач (исполняющая возможность платформы, не отдельный Brain).
- **platform/osiris-bridge/** — файловый протокол обмена сообщениями между узлами экосистемы.
- **platform/rsln/** — десктопный ассистент и плагинная система.
- **platform/osirisa/** — пайплайн обучения и валидации моделей.
- **infrastructure/** и **docs/** — деплой и документация. Каталоги `shared/` и `tests/` на верхнем уровне отсутствуют; тесты живут внутри модулей.

## Запуск ядра OSIRIS

```bash
pip install -r implementations/brain/requirements.txt
python -m pytest implementations/brain/tests -q          # 135 тестов
export OSIRIS_BRAIN_TOKEN=change-me           # без токена изменяющие запросы закрыты
python -m uvicorn implementations.brain.server:app --host 127.0.0.1 --port 8090

# операторский CLI без сервера и без сетевых моделей
python -m implementations.brain --db /tmp/brain.db --offline init demo
python -m implementations.brain --db /tmp/brain.db --offline goal demo "Подготовить план"
python -m implementations.brain --db /tmp/brain.db --offline run demo
python -m implementations.brain --db /tmp/brain.db metrics demo

# сквозная симуляция ядра: 10 сценариев, 101 инвариант, без сети
python -m implementations.brain --offline simulate
```

Полный набор переменных окружения и ограничения текущей реализации — в [docs/architecture/BRAIN.md](docs/architecture/BRAIN.md).

> **Примечание:** Тяжёлый репозиторий OSIRIS-CORE (1,6 ГБ) подключается как внешний источник и не хранится внутри монорепозитория.


TitanOS is explicitly outside the OSIRIS ecosystem and is not an OSIRIS dependency. OSIRIS is the platform; task-execution agents are only one of its capabilities.\n\n## Product direction and AI-agent coordination

The canonical product intent and current long-term scope are maintained in:
- [OSIRIS Ecosystems Master Roadmap](docs/OSIRIS-ECOSYSTEM-ROADMAP.md)
- [OSIRIS Product and Architecture Charter](docs/architecture/OSIRIS-CHARTER.md)
- [Instructions for AI agents](AGENTS.md)

All agents must read these documents before making changes. Roadmap status must be evidence-based; unchecked items are not complete.
