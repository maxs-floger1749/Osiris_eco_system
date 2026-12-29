# Запуск экосистемы через Docker Compose

Предназначено для запуска на ПК, VPS или в GitHub Codespaces.

1. Скопируйте шаблон переменных и заполните ключи:
   cp infrastructure/.env.example infrastructure/.env

2. Поднимите все сервисы одной командой из корня репозитория:
   docker compose -f infrastructure/docker-compose.yml up -d --build

Точки входа:
- OSIRIS Dashboard: http://localhost:3000
- Autoearn (AUTO MONEY AI MAX): http://localhost:8000
- All_source Web / API: http://localhost:3001 / http://localhost:8080
