# logger_config.py
import logging
import os
from logging.handlers import RotatingFileHandler

def init_logger():
    # Создаем папку для логов, если её еще нет
    log_dir = "logs"
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)

    log_file = os.path.join(log_dir, "bot_errors.log")

    # Настраиваем ротацию логов (сисадминский must-have)
    # maxBytes=5*1024*1024 (5 Мегабайт) — при достижении этого размера файл уйдет в архив
    # backupCount=3 — бот будет хранить только 3 старых архивных файла (bot_errors.log.1, .2 и т.д.)
    file_handler = RotatingFileHandler(
        log_file, 
        maxBytes=5 * 1024 * 1024, 
        backupCount=3, 
        encoding="utf-8"
    )
    
    # Устанавливаем уровень логирования для файла (только ERROR и выше)
    file_handler.setLevel(logging.ERROR)

    # Также настроим вывод в консоль (stdout), чтобы при разработке видеть, что происходит
    # Но в консоль мы будем пускать уровень INFO (запуск бота, критические шаги)
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)

    # Красивое форматирование: [Дата Время] [Уровень] [Файл:Строка] -> Сообщение
    log_formatter = logging.Formatter(
        '[%(asctime)s] [%(levelname)s] [%(filename)s:%(lineno)d] -> %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    file_handler.setFormatter(log_formatter)
    console_handler.setFormatter(log_formatter)

    # Конфигурируем корневой логгер
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO) # Общий порог
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    
    # Глушим излишний спам от внутренних библиотек aiogram
    logging.getLogger("aiogram").setLevel(logging.WARNING)
