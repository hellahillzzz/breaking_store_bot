# database.py
import os
import json  # Добавили для упаковки и распаковки списков фотографий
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
            "jackets": "Куртки",
            "hoodies": "Худи / Свитшоты",
            "sneakers": "Обувь"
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
