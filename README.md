# «Армения изнутри»: Telegram-бот

Бесплатный путеводитель по Гюмри, Шираку и Лори.

## Первый запуск (Windows)

```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Откройте `.env` в Блокноте и впишите токен после `BOT_TOKEN=`. Затем:

```
python bot.py
```

Бот работает, пока открыто окно терминала. Остановить: Ctrl+C.

## Резервная копия

```
python scripts/backup.py
```

## Структура

- `bot.py`: запуск бота
- `app/config.py`: чтение настроек из `.env`
- `data.json`: временное хранилище контента (позже заменим на SQLite); заголовки и тексты можно писать сразу на трёх языках: `{"ru": "...", "en": "...", "hy": "..."}`
- `app/i18n/`: тексты интерфейса на русском, английском и армянском
- `app/db/`, `migrations/`, `alembic.ini`: база данных SQLite (`data/guide.db`) и её версии
- `templates/card_template.json`: пустой шаблон карточки
- `legacy/`: архив старых файлов
- `scripts/`: служебные скрипты
- `data/`, `media/`, `backups/`: база, фото и резервные копии (в Git не попадают)
