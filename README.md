# Tikit

## Запуск через Docker Compose

1. Установите Docker с Compose. Если файла `.env` ещё нет, создайте его командой `cp .env.example .env`. В существующий файл добавьте недостающие переменные из примера.
2. Укажите токен Discord в `BOT_TOKEN`. Задайте разные пароли для бота (`MONGODB_PASS`) и администратора MongoDB (`MONGO_INITDB_ROOT_PASSWORD`). Для генерации каждого пароля можно использовать `openssl rand -hex 32`. Имя `root` зарезервировано для администратора.
3. Включите привилегированные Gateway Intents в настройках бота Discord. Код использует `Intents.all()`.
4. Запустите сервисы из корня проекта.

```sh
docker compose up -d --build
docker compose ps
docker compose logs -f bot
```

Бот подключается к встроенной MongoDB по адресу `mongodb:27017`. Compose не передаёт боту локальный `MONGODB_URI`. Порт базы не публикуется на хосте.

Команда `docker compose down` останавливает сервисы и сохраняет данные в томе `mongo_data`. Пользователи создаются только при первом запуске с пустым томом. Для смены паролей в существующей базе обновите их в MongoDB и в `.env`.
