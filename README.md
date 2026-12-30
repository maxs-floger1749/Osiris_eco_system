# Osiris_eco_system

Единый монорепозиторий экосистемы **Osiris** и **Autoearn (AUTO MONEY AI MAX)**.

## Архитектура проекта

- **apps/osiris/** — основной OSINT-дашборд и ядро ассистента (Next.js / TypeScript).
- **apps/autoearn/** — система автоматического поиска заказов, CRM, генерации откликов и учёта выплат (AUTO MONEY AI MAX).
- **apps/all-source/** — агрегатор источников данных.
- **platform/osiris-ultimate/** — нативный Android-клиент с локальным инференсом (llama.cpp / JNI) и HUD-интерфейсом.
- **platform/autonomous-developer/** — автономный агент разработки с политиками безопасности и контролем аренды задач.
- **platform/osiris-bridge/** — файловый протокол обмена сообщениями между узлами экосистемы.
- **platform/rsln/** — десктопный ассистент и плагинная система.
- **platform/titan-os/** — веб-оболочка TitanOS (rsl-v6).
- **platform/osirisa/** — пайплайн обучения и валидации моделей.
- **infrastructure/**, **shared/**, **docs/**, **tests/** — общие модули, деплой и документация.

> **Примечание:** Тяжёлый репозиторий OSIRIS-CORE (1,6 ГБ) подключается как внешний источник и не хранится внутри монорепозитория.


TitanOS is explicitly outside the OSIRIS ecosystem and is not an OSIRIS dependency. OSIRIS is the platform; task-execution agents are only one of its capabilities.\n\n## Product direction and AI-agent coordination

The canonical product intent and current long-term scope are maintained in:
- [OSIRIS Ecosystems Master Roadmap](docs/OSIRIS-ECOSYSTEM-ROADMAP.md)
- [OSIRIS Product and Architecture Charter](docs/architecture/OSIRIS-CHARTER.md)
- [Instructions for AI agents](AGENTS.md)

All agents must read these documents before making changes. Roadmap status must be evidence-based; unchecked items are not complete.
