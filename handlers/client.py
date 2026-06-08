# handlers/client.py
from html import escape
import logging
from aiogram import Router, types, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.utils.media_group import MediaGroupBuilder

from config import ORDER_CHAT_ID, MINI_APP_URL
from database import (
    get_categories, get_products_by_category, get_single_product, 
    get_category_name, log_user_activity
)

client_router = Router()

class OrderProcessStates(StatesGroup):
    waiting_for_phone = State()

def html_escape(value) -> str:
    return escape(str(value), quote=False)

def get_main_menu():
    kb = [
        [KeyboardButton(text="🛍 Смотреть Каталог")],
        [KeyboardButton(text="📍 Адрес магазина"), KeyboardButton(text="📱 Наш Инстаграм")]
    ]
    if MINI_APP_URL:
        kb.insert(0, [KeyboardButton(text="📲 Открыть каталог", web_app=WebAppInfo(url=MINI_APP_URL))])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_catalog_nav_menu():
    kb = [
        [KeyboardButton(text="⬅️ Назад в главное меню")], 
        [KeyboardButton(text="📍 Адрес магазина"), KeyboardButton(text="📱 Наш Инстаграм")]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_phone_request_keyboard():
    kb = [
        [KeyboardButton(text="📱 Поделиться номером телефона", request_contact=True)], 
        [KeyboardButton(text="⏭ Продолжить без номера")],
        [KeyboardButton(text="⬅️ Назад в главное меню")]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True, one_time_keyboard=True)

async def get_categories_keyboard():
    builder = InlineKeyboardBuilder()
    categories = await get_categories()

    builder.button(text="🔥 Распродажа", callback_data="sale_items")
    for cat_id, cat_name in categories.items():
        # База теперь сама возвращает "🧥 Верхняя одежда / Куртки"
        # Нам остаётся только добавить шаблон "В разделе " перед этим
        button_text = f"В разделе {cat_name}"
        builder.button(text=button_text, callback_data=f"category_{cat_id}")
        
    builder.adjust(1)
    return builder.as_markup()

def get_product_sizes_keyboard(product_id: str, sizes_dict: dict):
    builder = InlineKeyboardBuilder()
    for size_name, count in sizes_dict.items():
        if count > 0:
            builder.button(text=f"{size_name}", callback_data=f"buy_size:{product_id}:{size_name}")
    builder.adjust(4)
    return builder.as_markup()

async def send_product_card(message: types.Message, item: dict):
    safe_title = html_escape(item["title"])
    safe_description = html_escape(item["description"])
    safe_price = html_escape(item["price"])
    safe_old_price = html_escape(item["old_price"]) if item.get("old_price") else None
    price_text = (
        f"🔥 <b>Скидка:</b> <s>{safe_old_price}</s> <b>{safe_price} сом</b>"
        if safe_old_price else f"<b>{safe_price} сом</b>"
    )
    desc_text = f"📝 {safe_description}\n\n" if safe_description else ""
    caption = f"🏷 <b>{safe_title}</b>\n\n{desc_text}💰 Цена: {price_text}\n👇 Выберите размер:"
    reply_markup = get_product_sizes_keyboard(item["id"], item["sizes"])

    images = item["image"]
    if isinstance(images, list) and len(images) > 1:
        media_group = MediaGroupBuilder()
        media_group.add_photo(media=images[0], caption=caption, parse_mode="HTML")
        for img_id in images[1:]:
            media_group.add_photo(media=img_id)
        try:
            await message.answer_media_group(media=media_group.build())
            await message.answer(
                text=f"👆 Выберите размер для заказа <b>{safe_title}</b>:",
                parse_mode="HTML",
                reply_markup=reply_markup
            )
        except Exception as e:
            logging.error(f"Ошибка вывода медиагруппы: {e}")
            await message.answer(text=caption, parse_mode="HTML", reply_markup=reply_markup)
    else:
        single_img = images[0] if isinstance(images, list) else images
        await message.answer_photo(photo=single_img, caption=caption, parse_mode="HTML", reply_markup=reply_markup)

# --- СТАРТ БОТА ---
@client_router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("🔥 <b>Добро пожаловать в Наш магазин!</b>", parse_mode="HTML", reply_markup=get_main_menu())

# --- НАВИГАЦИЯ НАЗАД ---
@client_router.message(lambda message: message.text == "⬅️ Назад в главное меню")
async def go_to_main_menu(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Вы вернулись в главное меню.", reply_markup=get_main_menu())
    markup = await get_categories_keyboard()
    if markup.inline_keyboard:
        await message.answer("Выберите категорию:", reply_markup=markup)

# --- ИНФОРМАЦИОННЫЕ КНОПКИ ---
@client_router.message(lambda message: message.text == "📍 Адрес магазина")
async def show_address(message: types.Message):
    address_text = (
        "📍 <b>Наш адрес:</b>\n"
        "г. Бишкек, ул Напримерная 174\n\n"
        "⏰ <b>Режим работы:</b> Каждый день с 10:00 до 21:00"
    )
    await message.answer(address_text, parse_mode="HTML")

@client_router.message(lambda message: message.text == "📱 Наш Инстаграм")
async def show_instagram(message: types.Message):
    insta_text = "📱 <b>Наш Инстаграм:</b>\n👉 <a href='https://instagram.com/instagram'>@instagram</a>"
    await message.answer(insta_text, parse_mode="HTML")

# --- ВЫВОД КАТЕГОРИЙ ---
@client_router.message(lambda message: message.text == "🛍 Смотреть Каталог")
async def show_catalog(message: types.Message):
    markup = await get_categories_keyboard()
    if markup.inline_keyboard:
        await message.answer("Выберите категорию:", reply_markup=markup)
    else:
        await message.answer("В каталоге пока нет доступных категорий.")

@client_router.callback_query(lambda call: call.data == "sale_items")
async def show_sale_products(call: types.CallbackQuery):
    categories = await get_categories()
    sale_goods = []
    for cat_id in categories:
        goods = await get_products_by_category(cat_id)
        sale_goods.extend([
            item for item in goods
            if item.get("old_price") and sum(item.get("sizes", {}).values()) > 0
        ])

    if not sale_goods:
        await call.answer("Сейчас товаров со скидкой нет.", show_alert=True)
        return

    await call.answer()
    await log_user_activity(call.from_user.id, "sale_view")
    await call.message.answer("🔥 <b>Распродажа:</b> товары со скидкой", parse_mode="HTML", reply_markup=get_catalog_nav_menu())
    for item in sale_goods:
        await send_product_card(call.message, item)

# --- ВЫВОД ТОВАРОВ В КАТЕГОРИИ ---
@client_router.callback_query(lambda call: call.data.startswith("category_"))
async def show_products_by_category(call: types.CallbackQuery):
    cat_id = call.data.split("_")[1]
    all_goods = await get_products_by_category(cat_id)
    cat_name = await get_category_name(cat_id)
    safe_cat_name = html_escape(cat_name)

    # Фильтруем только те товары, у которых физически есть размеры в наличии
    available_goods = [item for item in all_goods if sum(item.get("sizes", {}).values()) > 0]

    if not available_goods:
        await call.answer(f"В категории «{cat_name}» все товары распроданы.", show_alert=True)
        return

    await call.answer()
    await call.message.answer(f"📦 Показываем товары в категории: <b>{safe_cat_name}</b>", parse_mode="HTML", reply_markup=get_catalog_nav_menu())

    for item in available_goods:
        await send_product_card(call.message, item)

# --- ПРЕДВАРИТЕЛЬНЫЙ ВЫБОР РАЗМЕРА ---
@client_router.callback_query(lambda call: call.data.startswith("buy_size:"))
async def client_confirm_order(call: types.CallbackQuery):
    _, product_id, size_name = call.data.split(":")
    product = await get_single_product(product_id)
    safe_title = html_escape(product["title"])
    safe_size = html_escape(size_name)

    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, отправить менеджеру", callback_data=f"order_confirm:{product_id}:{size_name}")
    builder.button(text="❌ Отмена", callback_data="order_cancel")
    builder.adjust(1)

    await call.message.answer(f"🛒 <b>Подтверждение:</b> {safe_title}, размер {safe_size}. Передать менеджеру?", parse_mode="HTML", reply_markup=builder.as_markup())

# --- ЗАПРОС КОНТАКТНЫХ ДАННЫХ ---
@client_router.callback_query(lambda call: call.data.startswith("order_confirm:"))
async def request_phone(call: types.CallbackQuery, state: FSMContext):
    _, p_id, size = call.data.split(":")
    await state.update_data(order_product_id=p_id, order_size=size)
    await call.message.delete()
    
    await call.message.answer(
        "📱 <b>Пожалуйста, поделитесь номером телефона для связи:</b>\n\n"
        "⚠️ <i>Важно: убедитесь, что в ваших настройках конфиденциальности разрешены входящие сообщения от незнакомых аккаунтов. Если ваши личные сообщения закрыты, менеджер не сможет написать вам без номера!</i>",
        parse_mode="HTML",
        reply_markup=get_phone_request_keyboard()
    )
    await state.set_state(OrderProcessStates.waiting_for_phone)

# --- ОТМЕНА ОФОРМЛЕНИЯ ИЗ ИНЛАЙНА ---
@client_router.callback_query(lambda call: call.data == "order_cancel")
async def cancel_order_inline(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer("Оформление отменено", show_alert=True)
    await call.message.delete()

# --- ФИНАЛИЗАЦИЯ И ОТПРАВКА ЗАКАЗА В ЧАТ МЕНЕДЖЕРОВ ---
@client_router.message(OrderProcessStates.waiting_for_phone)
async def finalize_order(message: types.Message, state: FSMContext, bot: Bot):
    if message.text == "⬅️ Назад в главное меню":
        await state.clear()
        await message.answer("Заказ отменен. Вы вернулись в главное меню.", reply_markup=get_main_menu())
        markup = await get_categories_keyboard()
        if markup.inline_keyboard:
            await message.answer("Выберите категорию:", reply_markup=markup)
        return

    user_data = await state.get_data()
    product = await get_single_product(user_data["order_product_id"])

    # Обработка разных сценариев завершения (с номером или без)
    if message.contact:
        phone_info = message.contact.phone_number
    elif message.text == "⏭ Продолжить без номера":
        phone_info = "Не указан (связь строго по Telegram-аккаунту)"
    else:
        return await message.answer("Пожалуйста, используйте кнопки на клавиатуре ниже для отправки заказа!")

    username_str = f" (@{html_escape(message.from_user.username)})" if message.from_user.username else " (Нет юзернейма!)"
    msg = (
        f"⚡️ <b>ЗАКАЗ!</b>\n"
        f"👤 Клиент: {html_escape(message.from_user.full_name)}{username_str}\n"
        f"📞 Номер: <code>{html_escape(phone_info)}</code>\n"
        f"👕 Товар: {html_escape(product['title'])}\n"
        f"📏 Размер: {html_escape(user_data['order_size'])}\n"
        f"💰 Цена: {html_escape(product['price'])} сом"
    )

    try:
        await bot.send_message(chat_id=ORDER_CHAT_ID, text=msg, parse_mode="HTML")
        # Логируем успешную конверсию в аналитику Redis
        await log_user_activity(message.from_user.id, "order_success")
    except Exception:
        logging.error("Критическая ошибка при отправке сообщения в рабочий чат менеджеров", exc_info=True)

    await message.answer(
        "🎉 <b>Ваш заказ успешно передан менеджеру!</b>\nОжидайте, мы свяжемся с вами в ближайшее время.", 
        parse_mode="HTML", 
        reply_markup=get_main_menu()
    )
    await state.clear()
