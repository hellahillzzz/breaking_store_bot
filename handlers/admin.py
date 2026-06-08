# handlers/admin.py
import datetime
import io
import zipfile
from html import escape
from aiogram import Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS
from database import (
    get_categories, get_category_name, get_products_by_category, get_single_product,
    add_product_to_db, update_product_price, reset_product_promo,
    reduce_product_stock, delete_full_product, get_analytics_report, clear_analytics
)

admin_router = Router()

def html_escape(value) -> str:
    return escape(str(value), quote=False)

def xml_escape(value) -> str:
    return escape(str(value), quote=True)

class AddProductStates(StatesGroup):
    choosing_category = State()
    waiting_for_title = State()
    waiting_for_price = State()
    waiting_for_description = State()
    waiting_for_size_name = State()
    waiting_for_size_count = State()
    waiting_for_photo = State()

class ManageStockStates(StatesGroup):
    choosing_category = State()
    choosing_item = State()
    choosing_size = State()
    waiting_for_reduce_count = State()

class ChangePriceStates(StatesGroup):
    choosing_category = State()
    choosing_item = State()
    choosing_mode = State()
    waiting_for_new_price = State()

CLOTHES_SIZES = ["XXS", "XS", "S", "M", "L", "XL", "2XL"]
SHOES_SIZES = ["36", "37", "38", "39", "40", "41", "42", "43", "44", "45"]

def get_admin_menu():
    kb = [
        [types.KeyboardButton(text="📦 Инвентаризация")],
        [types.KeyboardButton(text="📊 Аналитика трафика")],
        [types.KeyboardButton(text="🏷 Изменение цены / скидка")],
        [types.KeyboardButton(text="⬅️ Выйти из админки")]
    ]
    return types.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_inventory_menu():
    kb = [
        [types.KeyboardButton(text="📋 Товары в наличии")],
        [types.KeyboardButton(text="➕ Добавить товар"), types.KeyboardButton(text="📉 Списать остатки")],
        [types.KeyboardButton(text="📤 Экспорт остатков Excel")],
        [types.KeyboardButton(text="⬅️ Назад в админку")]
    ]
    return types.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_analytics_menu():
    kb = [
        [types.KeyboardButton(text="📈 Показать аналитику")],
        [types.KeyboardButton(text="🧹 Очистить мониторинг")],
        [types.KeyboardButton(text="⬅️ Назад в админку")]
    ]
    return types.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def column_letter(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result

def make_xlsx(rows: list[list[object]]) -> bytes:
    sheet_rows = []
    for row_index, row in enumerate(rows, 1):
        cells = []
        for col_index, value in enumerate(row, 1):
            cell_ref = f"{column_letter(col_index)}{row_index}"
            if isinstance(value, int):
                cells.append(f'<c r="{cell_ref}"><v>{value}</v></c>')
            else:
                cells.append(
                    f'<c r="{cell_ref}" t="inlineStr"><is><t>{xml_escape(value)}</t></is></c>'
                )
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<cols>'
        '<col min="1" max="1" width="18" customWidth="1"/>'
        '<col min="2" max="2" width="10" customWidth="1"/>'
        '<col min="3" max="3" width="34" customWidth="1"/>'
        '<col min="4" max="4" width="14" customWidth="1"/>'
        '<col min="5" max="8" width="14" customWidth="1"/>'
        '</cols>'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        '</worksheet>'
    )
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '</Types>'
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>'
        ),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Остатки" sheetId="1" r:id="rId1"/></sheets>'
            '</workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '</Relationships>'
        ),
        "xl/worksheets/sheet1.xml": sheet_xml,
    }

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue()

def get_sizes_setup_keyboard(category_id: str):
    builder = InlineKeyboardBuilder()
    sizes_list = SHOES_SIZES if category_id == "sneakers" else CLOTHES_SIZES
    for s in sizes_list:
        builder.button(text=s, callback_data=f"setup_size_{s}")
    builder.adjust(4)
    builder.row(types.InlineKeyboardButton(text="✅ Закончить добавление размеров", callback_data="finish_sizes_input"))
    return builder.as_markup()

def get_skip_description_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="⏭ Пропустить описание", callback_data="skip_description")
    return builder.as_markup()

def get_finish_photos_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Завершить отправку фото", callback_data="finish_photos_input")
    return builder.as_markup()

def get_stock_sizes_keyboard(cat_id: str, item_id: str, sizes_dict: dict):
    builder = InlineKeyboardBuilder()
    has_sizes = False
    for size, count in sizes_dict.items():
        if count > 0:
            has_sizes = True
            builder.button(text=f"Размер {size} ({count} шт)", callback_data=f"stock_size:{size}")
    builder.adjust(1)
    builder.row(types.InlineKeyboardButton(text="🗑 УДАЛИТЬ КАРТОЧКУ ТОВАРА", callback_data="stock_delete_full_item"))
    return builder.as_markup(), has_sizes

def format_stock_summary(sizes_dict: dict) -> str:
    available_sizes = [
        f"{size}: {count} шт"
        for size, count in sizes_dict.items()
        if count > 0
    ]
    return ", ".join(available_sizes) if available_sizes else "нет в наличии"

def compact_button_text(text: str, max_length: int = 52) -> str:
    return text if len(text) <= max_length else text[:max_length - 1].rstrip() + "…"

async def build_category_products_overview(show_prices: bool = False) -> str:
    categories = await get_categories()
    lines = []
    max_chars = 3200
    for cat_id, cat_name in categories.items():
        goods = await get_products_by_category(cat_id)
        lines.append(f"📂 <b>{html_escape(cat_name)}</b>")
        if not goods:
            lines.append("  └ товаров нет")
            continue

        for item in goods:
            total_stock = sum(item.get("sizes", {}).values())
            stock_summary = format_stock_summary(item.get("sizes", {}))
            if show_prices:
                price = html_escape(item["price"])
                old_price = html_escape(item["old_price"]) if item.get("old_price") else None
                price_text = f"<s>{old_price}</s> {price} KGS 🔥" if old_price else f"{price} KGS"
                lines.append(
                    f"  • <b>{html_escape(item['title'])}</b> — "
                    f"{price_text}; остаток: <code>{html_escape(total_stock)}</code> шт"
                )
            else:
                lines.append(
                    f"  • <b>{html_escape(item['title'])}</b> — "
                    f"<code>{html_escape(stock_summary)}</code>"
                )
            if len("\n".join(lines)) > max_chars:
                lines.append("…")
                lines.append("Список сокращён. Для полной выгрузки используйте 📤 Экспорт остатков Excel.")
                return "\n".join(lines).strip()
        lines.append("")
    return "\n".join(lines).strip()

# --- ВХОД В АДМИНКУ ---
@admin_router.message(Command("admin"))
async def admin_mode_command(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    await message.answer(
        text="⚙️ <b>Режим администратора активирован!</b>\nВыберите действие на клавиатуре ниже:",
        parse_mode="HTML",
        reply_markup=get_admin_menu()
    )

@admin_router.message(Command("clear"))
async def clear_chat_command(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    parts = (message.text or "").split(maxsplit=1)
    limit = 100
    if len(parts) == 2 and parts[1].isdigit():
        limit = max(1, min(int(parts[1]), 300))

    deleted = 0
    start_id = message.message_id
    for message_id in range(start_id, max(0, start_id - limit), -1):
        try:
            await message.bot.delete_message(chat_id=message.chat.id, message_id=message_id)
            deleted += 1
        except Exception:
            continue

    await message.answer(
        f"🧹 Очищено сообщений: {deleted}",
        reply_markup=get_admin_menu()
    )

@admin_router.message(lambda message: message.text == "⬅️ Назад в админку")
async def admin_back_to_main_menu(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("Главное меню админки:", reply_markup=get_admin_menu())

@admin_router.message(lambda message: message.text == "📦 Инвентаризация")
async def admin_inventory_menu(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    await message.answer("📦 Инвентаризация: выберите действие", reply_markup=get_inventory_menu())

@admin_router.message(lambda message: message.text == "📊 Аналитика трафика")
async def admin_analytics_menu(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    await state.clear()
    await message.answer("📊 Аналитика трафика: выберите действие", reply_markup=get_analytics_menu())

# --- ВЫХОД / ОТМЕНА ---
@admin_router.message(Command("cancel"))
@admin_router.message(lambda message: message.text == "⬅️ Выйти из админки")
async def admin_cancel_handler(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is not None:
        await state.clear()
    from handlers.client import get_main_menu
    await message.answer("Режим администратора закрыт.", reply_markup=get_main_menu())

# --- ИНВЕНТАРИЗАЦИЯ ---
@admin_router.message(lambda message: message.text == "📋 Товары в наличии")
async def admin_stock_take(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    report = "📋 <b>ОТЧЕТ ПО СКЛАДСКИМ ОСТАТКАМ:</b>\n\n"
    total_items_in_db = 0
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        report += f"📂 <b>{html_escape(cat_name)}</b>\n"
        goods = await get_products_by_category(cat_id)
        active_goods = [item for item in goods if sum(item["sizes"].values()) > 0]
        if not active_goods:
            report += "  └ ❌ Товаров нет\n\n"
            continue
        for item in active_goods:
            total_items_in_db += 1
            sizes_str = ", ".join([f"{html_escape(size)} ({html_escape(count)}шт)" for size, count in item["sizes"].items() if count > 0])
            price = html_escape(item["price"])
            old_price = html_escape(item["old_price"]) if item.get("old_price") else None
            price_info = f"<s>{old_price}</s> {price} KGS (СКИДКА)" if old_price else f"{price} KGS"
            report += f"  ├ <code>[{html_escape(item['id'])}]</code> <b>{html_escape(item['title'])}</b> — {price_info}\n"
            report += f"  │   └ Остатки: {sizes_str}\n"
        report += "\n"
    if total_items_in_db == 0:
        report = "📋 <b>На складе сейчас абсолютно пусто! Все товары распроданы.</b>"
    await message.answer(text=report, parse_mode="HTML", reply_markup=get_inventory_menu())

@admin_router.message(Command("stock_export"))
@admin_router.message(lambda message: message.text == "📤 Экспорт остатков Excel")
async def admin_export_stock(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    rows = [[
        "Категория", "ID", "Товар", "Размер", "Остаток",
        "Цена", "Старая цена", "Скидка"
    ]]
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        goods = await get_products_by_category(cat_id)
        for item in goods:
            sizes = item.get("sizes") or {"": 0}
            for size, count in sizes.items():
                rows.append([
                    cat_name,
                    item["id"],
                    item["title"],
                    size or "Без размера",
                    count,
                    item["price"],
                    item["old_price"] or "",
                    "Да" if item.get("old_price") else "Нет"
                ])

    if len(rows) == 1:
        await message.answer("На складе пока нет товаров для экспорта.", reply_markup=get_inventory_menu())
        return

    report_date = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
    file_bytes = make_xlsx(rows)
    document = types.BufferedInputFile(
        file_bytes,
        filename=f"stock_export_{report_date}.xlsx"
    )
    await message.answer_document(
        document=document,
        caption=f"📤 Экспорт остатков: {len(rows) - 1} строк",
        reply_markup=get_inventory_menu()
    )

# --- ДОБАВЛЕНИЕ ТОВАРА ---
@admin_router.message(lambda message: message.text == "➕ Добавить товар")
async def admin_add_product(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    builder = InlineKeyboardBuilder()
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        builder.button(text=cat_name, callback_data=f"admin_add_to_{cat_id}")
    builder.adjust(1)
    await message.answer("В какую категорию добавить новый товар?", reply_markup=builder.as_markup())
    await state.set_state(AddProductStates.choosing_category)

@admin_router.callback_query(lambda call: call.data.startswith("admin_add_to_"), AddProductStates.choosing_category)
async def admin_save_category(call: types.CallbackQuery, state: FSMContext):
    cat_id = call.data.replace("admin_add_to_", "")
    await state.update_data(chosen_category=cat_id, temp_sizes={}, product_photos=[])
    await call.message.answer(f"Введите НАЗВАНИЕ товара:")
    await state.set_state(AddProductStates.waiting_for_title)
    await call.answer()

@admin_router.message(AddProductStates.waiting_for_title)
async def admin_save_title(message: types.Message, state: FSMContext):
    await state.update_data(title=message.text)
    await message.answer("Введите ЦЕНУ товара в сом (только число):")
    await state.set_state(AddProductStates.waiting_for_price)

@admin_router.message(AddProductStates.waiting_for_price)
async def admin_save_price(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Ошибка! Введите цену цифрами:")
        return
    await state.update_data(price=int(message.text))
    await message.answer(text="Введите ОПИСАНИЕ товара (или пропустите):", reply_markup=get_skip_description_keyboard())
    await state.set_state(AddProductStates.waiting_for_description)

@admin_router.message(AddProductStates.waiting_for_description)
async def admin_save_description_text(message: types.Message, state: FSMContext):
    await state.update_data(description=message.text)
    user_data = await state.get_data()
    cat_id = user_data["chosen_category"]
    if cat_id == "accessories":
        await state.update_data(temp_sizes={"One Size": 1})
        msg = await message.answer("Отправьте ФОТОГРАФИИ товара (от 1 до 5 штук):")
        await state.update_data(photo_msg_id=msg.message_id)
        await state.set_state(AddProductStates.waiting_for_photo)
    else:
        await message.answer(text="Описание сохранено. Введите РАЗМЕРЫ:", reply_markup=get_sizes_setup_keyboard(cat_id))
        await state.set_state(AddProductStates.waiting_for_size_name)

@admin_router.callback_query(lambda call: call.data == "skip_description", AddProductStates.waiting_for_description)
async def admin_skip_description(call: types.CallbackQuery, state: FSMContext):
    await state.update_data(description="")
    await call.answer("Шаг пропущен")
    user_data = await state.get_data()
    cat_id = user_data["chosen_category"]
    if cat_id == "accessories":
        await state.update_data(temp_sizes={"One Size": 1})
        msg = await call.message.answer("Отправьте ФОТОГРАФИИ товара (от 1 до 5 штук):")
        await state.update_data(photo_msg_id=msg.message_id)
        await state.set_state(AddProductStates.waiting_for_photo)
    else:
        await call.message.answer(text="Без описания. Введите РАЗМЕРЫ:", reply_markup=get_sizes_setup_keyboard(cat_id))
        await state.set_state(AddProductStates.waiting_for_size_name)

@admin_router.callback_query(lambda call: call.data.startswith("setup_size_"), AddProductStates.waiting_for_size_name)
async def admin_select_size_button(call: types.CallbackQuery, state: FSMContext):
    selected_size = call.data.replace("setup_size_", "")
    await state.update_data(current_editing_size=selected_size)
    await call.message.answer(text=f"Количество для размера {selected_size}:")
    await state.set_state(AddProductStates.waiting_for_size_count)
    await call.answer()

@admin_router.message(AddProductStates.waiting_for_size_count)
async def admin_save_size_count(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введите количество ЦИФРАМИ:")
        return
    count = int(message.text)
    user_data = await state.get_data()
    size_name = user_data["current_editing_size"]
    temp_sizes = user_data["temp_sizes"]
    cat_id = user_data["chosen_category"]
    temp_sizes[size_name] = temp_sizes.get(size_name, 0) + count
    await state.update_data(temp_sizes=temp_sizes)
    await message.answer(f"Добавлено размеров (всего {temp_sizes[size_name]} шт). Следующие размеры или завершите:", reply_markup=get_sizes_setup_keyboard(cat_id))
    await state.set_state(AddProductStates.waiting_for_size_name)

@admin_router.callback_query(lambda call: call.data == "finish_sizes_input", AddProductStates.waiting_for_size_name)
async def admin_finish_sizes(call: types.CallbackQuery, state: FSMContext):
    user_data = await state.get_data()
    if not user_data["temp_sizes"]:
        await call.answer("Вы не добавили ни одного размера!", show_alert=True)
        return
    msg = await call.message.answer("Отправьте ФОТОГРАФИИ товара (от 1 до 5 штук):")
    await state.update_data(photo_msg_id=msg.message_id)
    await state.set_state(AddProductStates.waiting_for_photo)
    await call.answer()

# --- СБОР ФОТО БЕЗ СПАМА УВЕДОМЛЕНИЯМИ ---
@admin_router.message(AddProductStates.waiting_for_photo, lambda message: message.photo)
async def admin_save_photo(message: types.Message, state: FSMContext):
    photo_file_id = message.photo[-1].file_id
    user_data = await state.get_data()
    photos_list = user_data.get("product_photos", [])
    photo_msg_id = user_data.get("photo_msg_id")

    if len(photos_list) >= 5:
        await message.delete()
        return

    photos_list.append(photo_file_id)
    await state.update_data(product_photos=photos_list)
    await message.delete()  # Моментально стираем сырое фото админа, чтобы не захламлять чат

    try:
        # Редактируем ОДНО базовое сообщение счетчиком
        await message.bot.edit_message_text(
            chat_id=message.chat.id,
            message_id=photo_msg_id,
            text=f"📸 <b>{len(photos_list)} фотографии успешно загружены.</b>\nВы можете отправить еще или завершить добавление.",
            parse_mode="HTML",
            reply_markup=get_finish_photos_keyboard()
        )
    except Exception:
        pass

@admin_router.callback_query(lambda call: call.data == "finish_photos_input", AddProductStates.waiting_for_photo)
async def admin_execute_save_product(call: types.CallbackQuery, state: FSMContext):
    user_data = await state.get_data()
    photos_list = user_data.get("product_photos", [])

    if not photos_list:
        await call.answer("Вы не прислали ни одной фотографии!", show_alert=True)
        return

    cat_id = user_data["chosen_category"]
    product_title = user_data["title"]
    product_price = user_data["price"]
    product_description = user_data["description"]
    product_sizes = user_data["temp_sizes"]

    product_id = await add_product_to_db(
        category_id=cat_id,
        title=product_title,
        price=product_price,
        description=product_description,
        image_id=photos_list,
        sizes=product_sizes
    )

    cat_name = await get_category_name(cat_id)
    summary_sizes = ", ".join([f"{k} ({v}шт)" for k, v in product_sizes.items()])

    await call.message.answer(
        text=f"✅ <b>Товар успешно добавлен в  Базу данных!</b>\n\nID: <code>{html_escape(product_id)}</code>\nРаздел: {html_escape(cat_name)}\nНазвание: {html_escape(product_title)}\nФотографий загружено: {html_escape(len(photos_list))}\nСклад: <code>{html_escape(summary_sizes)}</code>",
        parse_mode="HTML",
        reply_markup=get_inventory_menu()
    )
    await call.message.delete()
    await state.clear()

# --- ИЗМЕНЕНИЕ ЦЕН / АКЦИИ ---
@admin_router.message(lambda message: message.text == "🏷 Изменить цену / Акция")
@admin_router.message(lambda message: message.text == "🏷 Изменение цены / скидка")
async def admin_change_price_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    builder = InlineKeyboardBuilder()
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        builder.button(text=f"В разделе {cat_name}", callback_data=f"price_cat:{cat_id}")
    builder.adjust(1)
    overview = await build_category_products_overview(show_prices=True)
    await message.answer(
        f"🏷 <b>Товары по категориям:</b>\n\n{overview}\n\nВыберите категорию:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await state.set_state(ChangePriceStates.choosing_item)

@admin_router.callback_query(lambda call: call.data.startswith("price_cat:"), ChangePriceStates.choosing_item)
async def admin_price_choose_item(call: types.CallbackQuery, state: FSMContext):
    cat_id = call.data.split(":")[1]
    goods = await get_products_by_category(cat_id)
    if not goods:
        await call.answer("В этой категории нет товаров!", show_alert=True)
        return
    await call.answer()
    builder = InlineKeyboardBuilder()
    for item in goods:
        builder.button(text=f"💰 {item['title']} ({item['price']} сом)", callback_data=f"price_item:{cat_id}:{item['id']}")
    builder.adjust(1)
    await call.message.answer("Выберите ТОВАР:", reply_markup=builder.as_markup())
    await state.set_state(ChangePriceStates.choosing_mode)

@admin_router.callback_query(lambda call: call.data.startswith("price_item:"), ChangePriceStates.choosing_mode)
async def admin_price_choose_mode(call: types.CallbackQuery, state: FSMContext):
    _, cat_id, item_id = call.data.split(":")
    await state.update_data(pr_cat=cat_id, pr_item=item_id)
    await call.answer()
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Изменить цену", callback_data="price_mode:normal")
    builder.button(text="🔥 Сделать АКЦИЮ", callback_data="price_mode:promo")
    builder.button(text="❌ Сбросить акцию", callback_data="price_mode:reset")
    builder.adjust(1)
    item = await get_single_product(item_id)
    await call.message.answer(text=f"Товар: <b>{html_escape(item['title'])}</b>\nЦена: {html_escape(item['price'])} KGS", parse_mode="HTML", reply_markup=builder.as_markup())
    await state.set_state(ChangePriceStates.waiting_for_new_price)

@admin_router.callback_query(lambda call: call.data.startswith("price_mode:"), ChangePriceStates.waiting_for_new_price)
async def admin_price_process_mode(call: types.CallbackQuery, state: FSMContext):
    mode = call.data.split(":")[1]
    user_data = await state.get_data()
    item_id = user_data["pr_item"]
    await call.answer()
    if mode == "reset":
        await reset_product_promo(item_id)
        item = await get_single_product(item_id)
        await call.message.answer(f"✅ Акция сброшена! Цена: {item['price']} KGS", reply_markup=get_admin_menu())
        await state.clear()
        return
    await state.update_data(pr_mode=mode)
    item = await get_single_product(item_id)
    if mode == "promo":
        await call.message.answer(f"Введите НОВУЮ АКЦИОННУЮ цену (текущая {item['price']} станет старой):")
    else:
        await call.message.answer("Введите новую цену:")

@admin_router.message(ChangePriceStates.waiting_for_new_price)
async def admin_price_execute(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введите число:")
        return
    new_price = int(message.text)
    user_data = await state.get_data()
    item_id = user_data["pr_item"]
    mode = user_data["pr_mode"]
    is_promo = (mode == "promo")
    await update_product_price(item_id, new_price, is_promo)
    item = await get_single_product(item_id)
    msg = f"🔥 Скидка! <s>{html_escape(item['old_price'])}</s> {html_escape(item['price'])} KGS" if is_promo else f"✅ Цена: {html_escape(item['price'])} KGS"
    await message.answer(text=msg, parse_mode="HTML", reply_markup=get_admin_menu())
    await state.clear()

# --- СПИСАНИЕ ОСТАТКОВ ---
@admin_router.message(lambda message: message.text == "📉 Списать остатки")
async def admin_manage_stock_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    builder = InlineKeyboardBuilder()
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        builder.button(text=f"В разделе {cat_name}", callback_data=f"stock_cat:{cat_id}")
    builder.adjust(1)
    overview = await build_category_products_overview(show_prices=False)
    await message.answer(
        f"📉 <b>Остатки по категориям:</b>\n\n{overview}\n\nВыберите категорию для списания:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await state.set_state(ManageStockStates.choosing_item)

@admin_router.callback_query(lambda call: call.data.startswith("stock_cat:"), ManageStockStates.choosing_item)
async def admin_stock_choose_item(call: types.CallbackQuery, state: FSMContext):
    cat_id = call.data.split(":")[1]
    goods = await get_products_by_category(cat_id)
    if not goods:
        await call.answer("В этой категории нет товаров!", show_alert=True)
        return
    await call.answer()
    builder = InlineKeyboardBuilder()
    summary_lines = ["📦 <b>Остатки в выбранной категории:</b>\n"]
    for item in goods:
        total_stock = sum(item.get("sizes", {}).values())
        stock_summary = format_stock_summary(item.get("sizes", {}))
        summary_lines.append(
            f"• <b>{html_escape(item['title'])}</b> — "
            f"<code>{html_escape(stock_summary)}</code>"
        )
        button_title = compact_button_text(item["title"])
        builder.button(
            text=f"📦 {button_title} — {total_stock} шт",
            callback_data=f"stock_item:{cat_id}:{item['id']}"
        )
    builder.adjust(1)
    await call.message.answer(
        "\n".join(summary_lines) + "\n\nВыберите товар для списания:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await state.set_state(ManageStockStates.choosing_size)

@admin_router.callback_query(lambda call: call.data.startswith("stock_item:"), ManageStockStates.choosing_size)
async def admin_stock_choose_size(call: types.CallbackQuery, state: FSMContext):
    _, cat_id, item_id = call.data.split(":")
    item = await get_single_product(item_id)
    await state.update_data(sc_cat=cat_id, sc_item=item_id)
    await call.answer()
    
    markup, _ = get_stock_sizes_keyboard(cat_id, item_id, item["sizes"])
    msg = await call.message.answer(f"Какой размер у {item['title']} хотите настроить?", reply_markup=markup)
    await state.update_data(last_stock_msg_id=msg.message_id)
    await state.set_state(ManageStockStates.waiting_for_reduce_count)

@admin_router.callback_query(lambda call: call.data.startswith("stock_size:"), ManageStockStates.waiting_for_reduce_count)
async def admin_stock_get_reduce_count(call: types.CallbackQuery, state: FSMContext):
    size_to_reduce = call.data.split(":")[1]
    await state.update_data(sc_size=size_to_reduce)
    await call.answer()
    # ЧИСТЫЙ РАЗМЕР БЕЗ ТЕГОВ СТРОГО ПО ЗАПРОСУ
    await call.message.answer(text=f"Сколько штук размера {size_to_reduce} продано?")

# --- БЕСШОВНОЕ НЕПРЕРЫВНОЕ СПИСАНИЕ ---
@admin_router.message(ManageStockStates.waiting_for_reduce_count)
async def admin_stock_execute_reduce(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введите число:")
        return
    reduce_by = int(message.text)
    user_data = await state.get_data()
    item_id = user_data["sc_item"]
    cat_id = user_data["sc_cat"]
    size_name = user_data["sc_size"]
    last_msg_id = user_data.get("last_stock_msg_id")
    
    item = await get_single_product(item_id)
    current_stock = item["sizes"][size_name]
    
    if reduce_by > current_stock:
        await message.answer(f"На складе всего {current_stock} шт. Введите заново:")
        return
        
    await reduce_product_stock(item_id, size_name, reduce_by)
    
    # Стираем прошлое сообщение со старыми остатками кнопок, чтобы чат оставался чистым
    if last_msg_id:
        try:
            await message.bot.delete_message(chat_id=message.chat.id, message_id=last_msg_id)
        except Exception:
            pass
            
    await message.answer("📉 Остатки обновлены!")
    
    # Вытягиваем свежие остатки из базы данных и динамически перевыводим инлайн-клавиатуру размеров
    updated_item = await get_single_product(item_id)
    markup, has_sizes = get_stock_sizes_keyboard(cat_id, item_id, updated_item["sizes"])
    
    if has_sizes:
        msg = await message.answer(f"Выберите следующий размер у {updated_item['title']}:", reply_markup=markup)
        await state.update_data(last_stock_msg_id=msg.message_id)
    else:
        await message.answer("📦 Все размеры этого товара полностью списаны в ноль!", reply_markup=get_inventory_menu())
        await state.clear()

# --- ПОЛНОЕ УДАЛЕНИЕ КАРТОЧКИ ---
@admin_router.callback_query(lambda call: call.data == "stock_delete_full_item", ManageStockStates.waiting_for_reduce_count)
async def admin_stock_delete_full(call: types.CallbackQuery, state: FSMContext):
    user_data = await state.get_data()
    cat_id = user_data["sc_cat"]
    item_id = user_data["sc_item"]
    
    item = await get_single_product(item_id)
    product_title = item["title"] if item else "Товар"

    await delete_full_product(cat_id, item_id)
    await call.answer(f"🗑 Карточка «{product_title}» полностью удалена!", show_alert=True)
    await call.message.delete()
    
    goods = await get_products_by_category(cat_id)
    
    if not goods:
        await call.message.answer(text="📦 В этой категории больше нет товаров.", reply_markup=get_inventory_menu())
    else:
        builder = InlineKeyboardBuilder()
        for remaining_item in goods:
            builder.button(text=f"📦 {remaining_item['title']}", callback_data=f"stock_item:{cat_id}:{remaining_item['id']}")
        builder.adjust(1)
        await call.message.answer(text="✅ Карточка удалена.\n\nДоступные товары в категории:", reply_markup=builder.as_markup())
        
    await state.clear()

# --- ОТЧЕТ САМОПИСНОЙ АНАЛИТИКИ ТРАФИКА ---
@admin_router.message(lambda message: message.text == "📈 Показать аналитику")
async def admin_show_analytics(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
        
    data = await get_analytics_report()
    
    conversion_today = 0.0
    if data["today_users"] > 0 and data["today_orders"] > 0:
        conversion_today = (data["today_orders"] / data["today_users"]) * 100
    conversion_week = 0.0
    if data["week_users"] > 0 and data["week_orders"] > 0:
        conversion_week = (data["week_orders"] / data["week_users"]) * 100
    conversion_total = 0.0
    if data["total_users"] > 0 and data["total_orders"] > 0:
        conversion_total = (data["total_orders"] / data["total_users"]) * 100

    report = (
        "📊 <b>МОНИТОРИНГ ТРАФИКА И КОНВЕРСИИ</b>\n\n"
        f"📅 <b>За сегодня ({datetime.date.today().strftime('%d.%m.%Y')}):</b>\n"
        f"• Активных клиентов в боте: <code>{data['today_users']}</code> чел.\n"
        f"• Просмотров каталога: <code>{data['today_catalog']}</code> раз\n"
        f"• Оформлено заказов: <code>{data['today_orders']}</code> шт.\n"
        f"• Конверсия за смену: <code>{conversion_today:.1f}%</code>\n\n"

        f"🗓 <b>За последние 7 дней:</b>\n"
        f"• Уникальных клиентов: <code>{data['week_users']}</code> чел.\n"
        f"• Просмотров каталога: <code>{data['week_catalog']}</code> раз\n"
        f"• Оформлено заказов: <code>{data['week_orders']}</code> шт.\n"
        f"• Конверсия за неделю: <code>{conversion_week:.1f}%</code>\n\n"
        
        f"📈 <b>За всё время работы:</b>\n"
        f"• Всего уникальных клиентов: <code>{data['total_users']}</code> чел.\n"
        f"• Общих просмотров каталога: <code>{data['total_catalog']}</code>\n"
        f"• Всего успешных заказов: <code>{data['total_orders']}</code>\n"
        f"• Общая конверсия: <code>{conversion_total:.1f}%</code>\n\n"
        
        "🔥 <b>Рейтинг популярности разделов:</b>\n"
    )
    
    if data["top_categories"]:
        for idx, (cat_name, views) in enumerate(data["top_categories"], 1):
            report += f" {idx}. {html_escape(cat_name)} — <code>{html_escape(views)}</code> переходов\n"
    else:
        report += "  └ <i>Данных по кликам пока нет</i>\n"
        
    await message.answer(text=report, parse_mode="HTML", reply_markup=get_analytics_menu())

@admin_router.message(lambda message: message.text == "🧹 Очистить мониторинг")
async def admin_clear_analytics_prompt(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Да, очистить", callback_data="analytics_clear_confirm")
    builder.button(text="❌ Отмена", callback_data="analytics_clear_cancel")
    builder.adjust(1)
    await message.answer(
        "⚠️ Очистить весь мониторинг трафика? Это удалит статистику за сегодня, неделю и всё время.",
        reply_markup=builder.as_markup()
    )

@admin_router.callback_query(lambda call: call.data == "analytics_clear_cancel")
async def admin_clear_analytics_cancel(call: types.CallbackQuery):
    await call.answer("Отменено")
    await call.message.delete()

@admin_router.callback_query(lambda call: call.data == "analytics_clear_confirm")
async def admin_clear_analytics_confirm(call: types.CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer()
        return

    deleted = await clear_analytics()
    await call.answer("Мониторинг очищен", show_alert=True)
    await call.message.answer(
        f"🧹 Мониторинг очищен. Удалено ключей: <code>{deleted}</code>",
        parse_mode="HTML",
        reply_markup=get_analytics_menu()
    )
    await call.message.delete()
