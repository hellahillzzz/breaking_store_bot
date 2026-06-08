# config.py
import os
from dotenv import load_dotenv

# load_dotenv ищет файл .env в папке проекта и загружает переменные из него
load_dotenv()

# os.getenv вытаскивает значение BOT_TOKEN, которое мы только что сохранили
BOT_TOKEN = os.getenv("BOT_TOKEN")

# Эти данные не секретные, их можно оставить прямо в коде
ADMIN_IDS = [642038085, 892662579]  # Твой ID
ORDER_CHAT_ID = -5235423372
MINI_APP_URL = os.getenv("MINI_APP_URL")
