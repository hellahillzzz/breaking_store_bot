# main.py
import asyncio
from aiogram import Bot, Dispatcher
from config import BOT_TOKEN
from handlers.client import client_router
from handlers.admin import admin_router
from logger_config import init_logger
# Импортируем инициализацию базы данных Redis
from database import init_db 

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

async def main():
    # Инициализация логов перед стартом бота
    init_logger()

    # ОБЯЗАТЕЛЬНО: Автоматически создаем категории в Redis, если база пустая
    await init_db()

    # Порядок роутеров важен! Сначала админка, потом клиент
    dp.include_router(admin_router)
    dp.include_router(client_router)

    print("🤖 Бот Breaking Store успешно запущен в модульном режиме...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
