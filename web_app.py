import hashlib
import hmac
import json
import os
import time
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import ClientSession, web

from config import BOT_TOKEN, ORDER_CHAT_ID
from database import get_categories, get_products_by_category, get_single_product

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "mini_app"


def verify_init_data(init_data: str) -> dict:
    if not init_data:
        raise web.HTTPUnauthorized(text="Missing Telegram initData")

    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise web.HTTPUnauthorized(text="Missing initData hash")

    auth_date = int(pairs.get("auth_date", "0") or "0")
    if auth_date and time.time() - auth_date > 7 * 24 * 60 * 60:
        raise web.HTTPUnauthorized(text="Expired initData")

    data_check_string = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash):
        raise web.HTTPUnauthorized(text="Bad initData hash")

    user = json.loads(pairs.get("user", "{}") or "{}")
    return user


def public_product(product: dict) -> dict:
    images = product.get("image") or []
    if isinstance(images, str):
        images = [images] if images else []
    return {
        "id": product["id"],
        "title": product["title"],
        "description": product.get("description") or "",
        "price": product["price"],
        "old_price": product.get("old_price"),
        "images": images,
        "sizes": [
            {"name": size, "count": count}
            for size, count in product.get("sizes", {}).items()
            if count > 0
        ],
    }


async def index(_request: web.Request):
    return web.FileResponse(STATIC_DIR / "index.html")


async def catalog(_request: web.Request):
    categories = await get_categories()
    payload = []
    for category_id, category_name in categories.items():
        products = await get_products_by_category(category_id)
        available_products = [
            public_product(product)
            for product in products
            if sum(product.get("sizes", {}).values()) > 0
        ]
        payload.append({
            "id": category_id,
            "name": category_name,
            "products": available_products,
        })
    return web.json_response({"categories": payload})


async def photo(request: web.Request):
    file_id = request.match_info["file_id"]
    async with ClientSession() as session:
        file_resp = await session.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getFile",
            params={"file_id": file_id},
        )
        file_data = await file_resp.json()
        if not file_data.get("ok"):
            raise web.HTTPNotFound(text="Photo not found")
        file_path = file_data["result"]["file_path"]

        image_resp = await session.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}")
        image_bytes = await image_resp.read()
        content_type = image_resp.headers.get("Content-Type", "image/jpeg")
    return web.Response(body=image_bytes, content_type=content_type)


async def create_order(request: web.Request):
    body = await request.json()
    user = verify_init_data(body.get("initData", ""))
    product_id = str(body.get("product_id", ""))
    size = str(body.get("size", ""))

    product = await get_single_product(product_id)
    if not product:
        raise web.HTTPNotFound(text="Product not found")
    if product.get("sizes", {}).get(size, 0) <= 0:
        raise web.HTTPBadRequest(text="Size is not available")

    username = user.get("username")
    username_text = f"@{username}" if username else "нет username"
    full_name = " ".join(filter(None, [user.get("first_name"), user.get("last_name")])) or "Клиент"
    price = product["price"]
    old_price = product.get("old_price")
    price_line = f"<s>{old_price}</s> <b>{price} сом</b>" if old_price else f"<b>{price} сом</b>"
    profile_link = f"tg://user?id={user.get('id')}" if user.get("id") else ""

    message = (
        "⚡️ <b>ЗАКАЗ ИЗ MINI APP!</b>\n"
        f"👤 Клиент: {escape(full_name)} ({escape(username_text)})\n"
        f"🔗 Профиль: {profile_link}\n"
        f"👕 Товар: {escape(product['title'])}\n"
        f"📏 Размер: {escape(size)}\n"
        f"💰 Цена: {price_line}"
    )

    async with ClientSession() as session:
        resp = await session.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": ORDER_CHAT_ID, "text": message, "parse_mode": "HTML"},
        )
        result = await resp.json()
        if not result.get("ok"):
            raise web.HTTPBadGateway(text="Telegram sendMessage failed")

    return web.json_response({"ok": True})


def make_app():
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/api/catalog", catalog)
    app.router.add_get("/api/photo/{file_id:.*}", photo)
    app.router.add_post("/api/order", create_order)
    app.router.add_static("/static", STATIC_DIR)
    return app


if __name__ == "__main__":
    port = int(os.getenv("WEB_PORT", "8080"))
    web.run_app(make_app(), host="0.0.0.0", port=port)
