# Domkapital — Telegram-бот учёта расходов

Траты текстом или голосом → категории → статистика. Стек: Python 3.12, aiogram 3, SQLite, Docker Compose.

Простые фразы («кофе 8», «такси 12 и продукты 64») разбираются локально. Сложные и голос — через
OpenAI-совместимый API (`LLM_API_KEY`, Whisper для голоса). Без ключа работает только простой разбор.

Возможности: траты и доходы (`+50000 зарплата`), день в тексте (`вчера обед 350`), несколько трат в одной фразе,
кнопки под записью (отменить, сменить категорию), статистика за сегодня/неделю/месяц/год, лимиты по категориям
с предупреждениями, часовой пояс, выгрузка в CSV.

Ещё: список оплат с напоминаниями; долги (`дал в долг Гиоргию 100 до пятницы`, `занял у Нино 200`, `Гиоргий вернул 40`) —
меняют баланс, но не считаются расходом или доходом; цель копилки; раз в неделю владельцу приходит файлом копия
только его данных (`/backup` — сразу). Восстановление: остановить службу, положить файл на место базы
(`data/domkapital.db`), запустить.

Команды: `/stats`, `/last`, `/undo`, `/budget`, `/tz`, `/export`.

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
Push в `main` → тесты → SSH на сервер → `git pull --ff-only` → `deploy/deploy.sh` (обновляет зависимости и перезапускает службу `domkapital`).

Секреты репозитория (Settings → Secrets and variables → Actions):
`SSH_HOST`, `SSH_PORT` (обычно 22), `SSH_USER`, `SSH_PRIVATE_KEY`, `DEPLOY_PATH` (папка проекта на сервере).

Отдельный deploy-ключ:
1. Локально: `ssh-keygen -t ed25519 -f domkapital_deploy -C "domkapital-deploy" -N ""`
2. `domkapital_deploy.pub` → `~/.ssh/authorized_keys` на сервере.
3. Содержимое `domkapital_deploy` (приватный) → секрет `SSH_PRIVATE_KEY`. Файлы ключа в репозиторий не добавлять.
4. Для `git pull` на сервере репозиторий приватный? Добавьте read-only Deploy key (Settings → Deploy keys) с отдельным ключом сервера.

## Мини-приложение (Telegram Mini App)
Вкладки: Обзор (расходы, доходы, баланс, сравнение с прошлым периодом, прогноз, кольцевая диаграмма по категориям,
график по дням/месяцам, крупные траты), История (поиск, фильтры, группировка по дням, правка и удаление с отменой),
Лимиты (создание и правка), Ещё (часовой пояс, отправка CSV в чат). Кнопка «+»: быстрая запись текстом или формой.
Периоды: день, неделя, месяц, год, всё, со стрелками на прошлые периоды.

Страница и API работают внутри бота (`app/api.py`, `app/web/index.html`) и включаются, когда задан `WEBAPP_URL`.
Каждый запрос подписан Telegram (`initData`, проверка по токену бота), доступ только из `ALLOWED_USERS`.
Публикация: DNS A-запись на сервер, затем под root `bash deploy/setup-webapp.sh app.example.com`
(создаёт отдельный сайт nginx и HTTPS, чужие сайты не трогает), затем `WEBAPP_URL=https://app.example.com` в `.env`.

## Запуск на сервере без Docker
Бот работает как systemd-служба пользователя `domkapital` (`deploy/domkapital.service`), папка `~/domkapital`.
Нужен один раз от root: `loginctl enable-linger domkapital`.
Логи: `journalctl --user -u domkapital -f` (с `export XDG_RUNTIME_DIR=/run/user/$(id -u)`).

## Откат
`.previous_commit` хранит коммит, который был до последнего деплоя: `bash deploy/rollback.sh`.
