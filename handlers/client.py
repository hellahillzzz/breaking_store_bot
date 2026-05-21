# handlers/client.py
import logging
from aiogram import Router, types, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.utils.media_group import MediaGroupBuilder

from config import ORDER_CHAT_ID
from database import (
    get_categories, get_products_by_category, get_single_product, 
    get_category_name, log_user_activity
)

client_router = Router()

class OrderProcessStates(StatesGroup):
    waiting_for_phone = State()

def get_main_menu():
    kb = [
        [KeyboardButton(text="🛍 Смотреть Каталог")], 
        [KeyboardButton(text="📍 Адрес магазина"), KeyboardButton(text="📱 Наш Инстаграм")]
    ]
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
    for cat_id, cat_name in categories.items():
        builder.button(text=cat_name, callback_data=f"category_{cat_id}")
    builder.adjust(1)
    return builder.as_markup()

def get_product_sizes_keyboard(product_id: str, sizes_dict: dict):
    builder = InlineKeyboardBuilder()
    for size_name, count in sizes_dict.items():
        if count > 0:
            builder.button(text=f"{size_name}", callback_data=f"buy_size:{product_id}:{size_name}")
    builder.adjust(4)
    return builder.as_markup()

# --- СТАРТ БОТА ---
@client_router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("🔥 <b>Добро пожаловать в Breaking Store!</b>", parse_mode="HTML", reply_markup=get_main_menu())

# --- НАВИГАЦИЯ НАЗАД ---
@client_router.message(lambda message: message.text == "⬅️ Назад в главное меню")
async def go_to_main_menu(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Вы вернулись в главное меню. Выберите действие:", reply_markup=get_main_menu())

# --- ИНФОРМАЦИОННЫЕ КНОПКИ ---
@client_router.message(lambda message: message.text == "📍 Адрес магазина")
async def show_address(message: types.Message):
    address_text = (
        "📍 <b>Наш address:</b>\n"
        "г. Бишкек, ул. Примерная, 123 (ТЦ 'Breaking', 2 этаж)\n\n"
        "⏰ <b>Режим работы:</b> Каждый день с 10:00 до 21:00"
    )
    await message.answer(address_text, parse_mode="HTML")

@client_router.message(lambda message: message.text == "📱 Наш Инстаграм")
async def show_instagram(message: types.Message):
    insta_text = "📱 <b>Наш Инстаграм:</b>\n👉 <a href='https://instagram.com/breaking_store'>@breaking_store</a>"
    await message.answer(insta_text, parse_mode="HTML")

# --- ВЫВОД КАТЕГОРИЙ ---
@client_router.message(lambda message: message.text == "🛍 Смотреть Каталог")
async def show_catalog(message: types.Message):
    markup = await get_categories_keyboard()
    if markup.inline_keyboard:
        await message.answer("Выбери интересующий раздел:", reply_markup=markup)
    else:
        await message.answer("В каталоге пока нет доступных категорий.")

# --- ВЫВОД ТОВАРОВ В КАТЕГОРИИ ---
@client_router.callback_query(lambda call: call.data.startswith("category_"))
async def show_products_by_category(call: types.CallbackQuery):
    cat_id = call.data.split("_")[1]
    all_goods = await get_products_by_category(cat_id)
    cat_name = await get_category_name(cat_id)

    # Фильтруем только те товары, у которых физически есть размеры в наличии
    available_goods = [item for item in all_goods if sum(item.get("sizes", {}).values()) > 0]

    if not available_goods:
        await call.answer(f"В категории «{cat_name}» все товары распроданы.", show_alert=True)
        return

    await call.answer()
    await call.message.answer(f"📦 Показываем товары в категории: <b>{cat_name}</b>", parse_mode="HTML", reply_markup=get_catalog_nav_menu())

    for item in available_goods:
        price_text = f"<s>{item['old_price']}</s> <b>{item['price']} сом</b> 🔥" if item.get("old_price") else f"<b>{item['price']} сом</b>"
        desc_text = f"📝 {item['description']}\n\n" if item.get("description") else ""
        caption = f"🏷 <b>{item['title']}</b>\n\n{desc_text}💰 Цена: {price_text}\n👇 Выберите размер:"

        images = item["image"]
        
        # Если загружено несколько фоток (альбом)
        if isinstance(images, list) and len(images) > 1:
            media_group = MediaGroupBuilder()
            media_group.add_photo(media=images[0], caption=caption, parse_mode="HTML")
            for img_id in images[1:]:
                media_group.add_photo(media=img_id)
            try:
                await call.message.answer_media_group(media=media_group.build())
                # Кнопки размеров привязываем к отдельному текстовому сообщению под альбомом
                await call.message.answer(
                    text=f"👆 Выберите размер для заказа <b>{item['title']}</b>:", 
                    parse_mode="HTML", 
                    reply_markup=get_product_sizes_keyboard(item["id"], item["sizes"])
                )
            except Exception as e:
                logging.error(f"Ошибка вывода медиагруппы: {e}")
                await call.message.answer(text=caption, parse_mode="HTML", reply_markup=get_product_sizes_keyboard(item["id"], item["sizes"]))
        else:
            # Если фотка всего одна
            single_img = images[0] if isinstance(images, list) else images
            await call.message.answer_photo(photo=single_img, caption=caption, parse_mode="HTML", reply_markup=get_product_sizes_keyboard(item["id"], item["sizes"]))

# --- ПРЕДВАРИТЕЛЬНЫЙ ВЫБОР РАЗМЕРА ---
@client_router.callback_query(lambda call: call.data.startswith("buy_size:"))
async def client_confirm_order(call: types.CallbackQuery):
    _, product_id, size_name = call.data.split(":")
    product = await get_single_product(product_id)

    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, отправить менеджеру", callback_data=f"order_confirm:{product_id}:{size_name}")
    builder.button(text="❌ Отмена", callback_data="order_cancel")
    builder.adjust(1)

    await call.message.answer(f"🛒 <b>Подтверждение:</b> {product['title']}, размер {size_name}. Передать менеджеру?", parse_mode="HTML", reply_markup=builder.as_markup())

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
        return await message.answer("Заказ отменен. Вы вернулись в главное меню.", reply_markup=get_main_menu())

    user_data = await state.get_data()
    product = await get_single_product(user_data["order_product_id"])

    # Обработка разных сценариев завершения (с номером или без)
    if message.contact:
        phone_info = message.contact.phone_number
    elif message.text == "⏭ Продолжить без номера":
        phone_info = "Не указан (связь строго по Telegram-аккаунту)"
    else:
        return await message.answer("Пожалуйста, используйте кнопки на клавиатуре ниже для отправки заказа!")

    username_str = f" (@{message.from_user.username})" if message.from_user.username else " (Нет юзернейма!)"
    msg = (
        f"⚡️ <b>ЗАКАЗ!</b>\n"
        f"👤 Клиент: {message.from_user.full_name}{username_str}\n"
        f"📞 Номер: <code>{phone_info}</code>\n"
        f"👕 Товар: {product['title']}\n"
        f"📏 Размер: {user_data['order_size']}\n"
        f"💰 Цена: {product['price']} сом"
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
