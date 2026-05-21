# analytics_middleware.py
from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery

class TrafficAnalyticsMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Any, Dict[str, Any]], Awaitable[Any]],
        event: Any,
        data: Dict[str, Any]
    ) -> Any:
        
        user_id = event.from_user.id
        
        # Импортируем функцию прямо здесь, локально (это спасет от ImportError)
        from database import log_user_activity
        
        # Сценарий А: Пользователь прислал сообщение / команду
        if isinstance(event, Message):
            if event.text == "🛍 Смотреть Каталог":
                await log_user_activity(user_id, "catalog_view")
            elif event.text and event.text.startswith("/"):
                await log_user_activity(user_id, "command", event.text)

        # Сценарий Б: Пользователь нажал инлайн-кнопку
        elif isinstance(event, CallbackQuery) and event.data:
            data_str = event.data
            
            if data_str.startswith("category_"):
                cat_id = data_str.split("_")[1]
                await log_user_activity(user_id, "category_click", cat_id)
                
            elif data_str.startswith("buy_size:"):
                product_id = data_str.split(":")[1]
                await log_user_activity(user_id, "product_intent", product_id)

        return await handler(event, data)
