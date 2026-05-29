import os
import json
import datetime
from redis.asyncio import Redis

# Конфиг подключения
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", None)

# Инициализация клиента
redis_client = Redis(host=REDIS_HOST, port=REDIS_PORT, password=REDIS_PASSWORD, decode_responses=True)

async def init_db():
    """Проверяет существование хэша категорий, если его нет — создает дефолтные"""
    categories_exist = await redis_client.exists("categories")
    if not categories_exist:
        await redis_client.hset("categories", mapping={
            "jackets": "🧥 Верхняя одежда / Куртки",
            "hoodies": "🧥 Худи / Свитшоты",
            "sneakers": "👟 Обувь / Кроссовки",
            "tshirts": "👕 Футболки / Майки",
            "jeans": "👖 Брюки / Джинсы / Шорты",
            "accessories": "🎒 Аксессуары / Кепки / Сумки"
        })
        print("[DB] Базовые категории инициализированы в Redis!")

async def get_categories():
    """Возвращает словарь всех категорий {id: name}"""
    return await redis_client.hgetall("categories")

async def get_category_name(category_id: str) -> str:
    """Возвращает название конкретной категории по её ID"""
    return await redis_client.hget("categories", category_id)

def _parse_image_field(image_data: str):
    """Внутренний хелпер: безопасно парсит поле картинки.
    Если там JSON-массив — возвращает список, иначе — строку (для старых товаров)"""
    if not image_data:
        return ""
    if image_data.startswith("[") and image_data.endswith("]"):
        try:
            return json.loads(image_data)
        except Exception:
            return image_data
    return image_data

async def get_products_by_category(category_id: str):
    """Собирает список всех товаров в категории"""
    product_ids = await redis_client.smembers(f"category_items:{category_id}")
    products = []
    for p_id in product_ids:
        p_data = await redis_client.hgetall(f"product:{p_id}")
        if not p_data:
            continue
        sizes_data = await redis_client.hgetall(f"stock:{p_id}")
        sizes_processed = {size: int(count) for size, count in sizes_data.items()}

        products.append({
            "id": p_id,
            "title": p_data["title"],
            "price": int(p_data["price"]),
            "old_price": int(p_data["old_price"]) if p_data.get("old_price") else None,
            "description": p_data["description"],
            "image": _parse_image_field(p_data.get("image", "")),  # Парсим массив/строку фоток
            "sizes": sizes_processed
        })
    return products

async def get_single_product(product_id: str):
    """Получает один товар по его ID"""
    p_data = await redis_client.hgetall(f"product:{product_id}")
    if not p_data:
        return None
    sizes_data = await redis_client.hgetall(f"stock:{product_id}")
    return {
        "id": product_id,
        "title": p_data["title"],
        "price": int(p_data["price"]),
        "old_price": int(p_data["old_price"]) if p_data.get("old_price") else None,
        "description": p_data["description"],
        "image": _parse_image_field(p_data.get("image", "")),  # Парсим массив/строку фоток
        "sizes": {k: int(v) for k, v in sizes_data.items()}
    }

async def add_product_to_db(category_id: str, title: str, price: int, description: str, image_id, sizes: dict):
    """Добавляет товар на склад Redis. image_id может быть как строкой, так и списком строк"""
    product_id = await redis_client.incr("global:product_id")
    p_key = f"product:{product_id}"

    # Если прилетел список (массив фоток), пакуем его в JSON-строку для хранения в Redis
    if isinstance(image_id, list):
        image_value = json.dumps(image_id)
    else:
        image_value = str(image_id)

    await redis_client.hset(p_key, mapping={
        "title": title,
        "price": str(price),
        "description": description,
        "image": image_value,
        "old_price": ""
    })
    if sizes:
        await redis_client.hset(f"stock:{product_id}", mapping={k: str(v) for k, v in sizes.items()})
    await redis_client.sadd(f"category_items:{category_id}", product_id)
    return product_id

async def update_product_price(product_id: str, new_price: int, is_promo: bool):
    """Обновляет прайс или запускает акцию"""
    p_key = f"product:{product_id}"
    current_price = await redis_client.hget(p_key, "price")
    if is_promo:
        await redis_client.hset(p_key, mapping={"old_price": str(current_price), "price": str(new_price)})
    else:
        await redis_client.hset(p_key, mapping={"old_price": "", "price": str(new_price)})

async def reset_product_promo(product_id: str):
    """Сбрасывает скидку"""
    p_key = f"product:{product_id}"
    old_price = await redis_client.hget(p_key, "old_price")
    if old_price:
        await redis_client.hset(p_key, mapping={"price": old_price, "old_price": ""})
        return True
    return False

async def reduce_product_stock(product_id: str, size_name: str, reduce_count: int):
    """Вычитает проданный размер из остатков"""
    await redis_client.hincrby(f"stock:{product_id}", size_name, -reduce_count)

async def delete_full_product(category_id: str, product_id: str):
    """Полностью удаляет карточку товара"""
    await redis_client.delete(f"product:{product_id}")
    await redis_client.delete(f"stock:{product_id}")
    await redis_client.srem(f"category_items:{category_id}", product_id)


# --- БЛОК САМОПИСНОЙ АНАЛИТИКИ ТРАФИКА ---

async def log_user_activity(user_id: int, action_type: str, detail: str = ""):
    """
    Автоматически трекает действия пользователей в боте.
    Использует pipeline для атомарной и быстрой отправки пачки команд.
    """
    pipe = redis_client.pipeline()

    # Фиксируем пользователя в глобальный Set уникальных клиентов за всё время
    is_known = await redis_client.sismember("analytics:all_time_users_set", user_id)
    if not is_known:
        pipe.sadd("analytics:all_time_users_set", user_id)
        pipe.incr("analytics:total:new_user")

    # 1. Считаем общее количество этого действия за всё время
    pipe.incr(f"analytics:total:{action_type}")
    if detail:
        pipe.incr(f"analytics:total:{action_type}:{detail}")

    # 2. Считаем уникальных пользователей за сегодняшний день
    today = datetime.date.today().isoformat()
    pipe.sadd(f"analytics:daily_users:{today}", user_id)

    # 3. Считаем действие в разрезе сегодняшнего дня
    pipe.incr(f"analytics:daily:{today}:{action_type}")
    if detail:
        pipe.incr(f"analytics:daily:{today}:{action_type}:{detail}")

    await pipe.execute()

async def get_analytics_report() -> dict:
    """Собирает метрики трафика из Redis за сегодня и за всё время"""
    today = datetime.date.today().isoformat()
    week_dates = [
        (datetime.date.today() - datetime.timedelta(days=offset)).isoformat()
        for offset in range(7)
    ]

    # Запрашиваем текущие метрики
    daily_users_count = await redis_client.scard(f"analytics:daily_users:{today}") or 0
    daily_catalog_views = await redis_client.get(f"analytics:daily:{today}:catalog_view") or 0
    daily_orders = await redis_client.get(f"analytics:daily:{today}:order_success") or 0

    weekly_user_keys = [f"analytics:daily_users:{day}" for day in week_dates]
    weekly_users_set = await redis_client.sunion(*weekly_user_keys)
    weekly_users_count = len(weekly_users_set)
    weekly_catalog_views = 0
    weekly_orders = 0
    for day in week_dates:
        weekly_catalog_views += int(await redis_client.get(f"analytics:daily:{day}:catalog_view") or 0)
        weekly_orders += int(await redis_client.get(f"analytics:daily:{day}:order_success") or 0)

    total_users_ever = await redis_client.get("analytics:total:new_user") or 0
    total_catalog_views = await redis_client.get("analytics:total:catalog_view") or 0
    total_orders = await redis_client.get("analytics:total:order_success") or 0

    # Высчитываем популярность разделов среди клиентов за всё время
    categories = await get_categories()
    cat_stats = {}
    for cat_id, cat_name in categories.items():
        views = await redis_client.get(f"analytics:total:category_click:{cat_id}") or 0
        if int(views) > 0:
            cat_stats[cat_name] = int(views)

    # Сортируем категории по убыванию кликов
    top_categories = sorted(cat_stats.items(), key=lambda x: x[1], reverse=True)

    return {
        "today_users": int(daily_users_count),
        "today_catalog": int(daily_catalog_views),
        "today_orders": int(daily_orders),
        "week_users": int(weekly_users_count),
        "week_catalog": int(weekly_catalog_views),
        "week_orders": int(weekly_orders),
        "total_users": int(total_users_ever),
        "total_catalog": int(total_catalog_views),
        "total_orders": int(total_orders),
        "top_categories": top_categories
    }

async def clear_analytics():
    """Удаляет все ключи мониторинга трафика."""
    keys = []
    async for key in redis_client.scan_iter("analytics:*"):
        keys.append(key)
    if keys:
        await redis_client.delete(*keys)
    return len(keys)
