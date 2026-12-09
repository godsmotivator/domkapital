# Domkapital — Telegram-бот учёта расходов

Траты текстом или голосом → категории → статистика. Стек: Python 3.12, aiogram 3, SQLite, Docker Compose.

Простые фразы («кофе 8», «такси 12 и продукты 64») разбираются локально. Сложные и голос — через
OpenAI-совместимый API (`LLM_API_KEY`, Whisper для голоса). Без ключа работает только простой разбор.

Команды: `/stats`, `/last`, `/undo`, `/export`.

## Запуск
```
cp .env.example .env   # впишите BOT_TOKEN (и LLM_API_KEY)
docker compose up -d --build
docker compose logs -f
```
Данные лежат в `./data` (SQLite) — не удаляйте при обновлении.

## Тесты
```
pip install -r requirements-dev.txt && pytest
```

## Автодеплой (GitHub Actions)
Push в `main` → тесты → SSH на сервер → `git pull --ff-only` → `docker compose up -d --build`.

Секреты репозитория (Settings → Secrets and variables → Actions):
`SSH_HOST`, `SSH_PORT` (обычно 22), `SSH_USER`, `SSH_PRIVATE_KEY`, `DEPLOY_PATH` (папка проекта на сервере).

Отдельный deploy-ключ:
1. Локально: `ssh-keygen -t ed25519 -f domkapital_deploy -C "domkapital-deploy" -N ""`
2. `domkapital_deploy.pub` → `~/.ssh/authorized_keys` на сервере.
3. Содержимое `domkapital_deploy` (приватный) → секрет `SSH_PRIVATE_KEY`. Файлы ключа в репозиторий не добавлять.
4. Для `git pull` на сервере репозиторий приватный? Добавьте read-only Deploy key (Settings → Deploy keys) с отдельным ключом сервера.

## Откат
`.previous_commit` на сервере хранит предыдущий коммит:
`git reset --hard $(cat .previous_commit) && docker compose up -d --build`
