# handlers/admin.py
from aiogram import Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from config import ADMIN_IDS
# Импортируем асинхронные интерфейсы к Redis
from database import (
    get_categories, get_category_name, get_products_by_category, get_single_product,
    add_product_to_db, update_product_price, reset_product_promo,
    reduce_product_stock, delete_full_product
)

# 1. Инициализация роутера
admin_router = Router()


# 2. Группы состояний (FSM)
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


# 3. Приоритетный хэндлер отмены (сброс любых состояний)
@admin_router.message(Command("cancel"))
@admin_router.message(lambda message: message.text == "⬅️ Выйти из админки")
async def admin_cancel_handler(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is not None:
        await state.clear()

    # Локальный импорт для предотвращения циклической зависимости
    from handlers.client import get_main_menu
    await message.answer("Режим администратора закрыт. Состояние сброшено.", reply_markup=get_main_menu())


# --- РАЗМЕРНЫЕ СЕТКИ ПО КАТЕГОРИЯМ ---
CLOTHES_SIZES = ["XXS", "XS", "S", "M", "L", "XL", "2XL"]
SHOES_SIZES = ["36", "37", "38", "39", "40", "41", "42", "43", "44", "45"]


# --- КЛАВИАТУРЫ АДМИНА ---

def get_admin_menu():
    kb = [
        [types.KeyboardButton(text="➕ Добавить товар"), types.KeyboardButton(text="📉 Списать остатки")],
        [types.KeyboardButton(text="🏷 Изменить цену / Акция"), types.KeyboardButton(text="📦 Инвентаризация")],
        [types.KeyboardButton(text="⬅️ Выйти из админки")]
    ]
    return types.ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_sizes_setup_keyboard(category_id: str):
    builder = InlineKeyboardBuilder()

    # Динамически подкидываем нужную сетку в зависимости от категории
    if category_id == "sneakers":
        sizes_list = SHOES_SIZES
    else:
        sizes_list = CLOTHES_SIZES

    for s in sizes_list:
        builder.button(text=s, callback_data=f"setup_size_{s}")

    builder.adjust(4)
    builder.row(types.InlineKeyboardButton(text="✅ Закончить добавление размеров", callback_data="finish_sizes_input"))
    return builder.as_markup()

def get_skip_description_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="⏭ Пропустить описание", callback_data="skip_description")
    return builder.as_markup()


# --- БАЗОВЫЕ КОМАНДЫ И ИНВЕНТАРИЗАЦИЯ ---

@admin_router.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    await message.answer(text="⚠️ <b>Панель администратора Breaking Store</b>", parse_mode="HTML", reply_markup=get_admin_menu())

@admin_router.message(lambda message: message.text == "📦 Инвентаризация")
async def admin_stock_take(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    report = "📋 <b>ОТЧЕТ ПО СКЛАДСКИМ ОСТАТКАМ:</b>\n\n"
    total_items_in_db = 0

    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        report += f"📂 <b>{cat_name}</b>\n"
        goods = await get_products_by_category(cat_id)

        # ФИЛЬТР: Берем только те товары, у которых сумма остатков больше нуля
        active_goods = [item for item in goods if sum(item["sizes"].values()) > 0]

        if not active_goods:
            report += "  └ ❌ Товаров нет\n\n"
            continue

        for item in active_goods:
            total_items_in_db += 1
            sizes_str = ", ".join([f"{size} ({count}шт)" for size, count in item["sizes"].items() if count > 0])

            if item.get("old_price"):
                price_info = f"<s>{item['old_price']}</s> {item['price']} KGS (АКЦИЯ)"
            else:
                price_info = f"{item['price']} KGS"

            report += f"  ├ <code>[{item['id']}]</code> <b>{item['title']}</b> — {price_info}\n"
            report += f"  │   └ Остатки: {sizes_str}\n"
        report += "\n"

    if total_items_in_db == 0:
        report = "📋 <b>На складе сейчас абсолютно пусто! Все товары распроданы.</b>"
    await message.answer(text=report, parse_mode="HTML")


# --- МОДУЛЬ: ДОБАВЛЕНИЕ ТОВАРОВ ---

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
    await state.update_data(chosen_category=cat_id, temp_sizes={})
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
    await message.answer(
        text="Введите ОПИСАНИЕ товара (или нажмите кнопку ниже, чтобы оставить пустое):",
        reply_markup=get_skip_description_keyboard()
    )
    await state.set_state(AddProductStates.waiting_for_description)

@admin_router.message(AddProductStates.waiting_for_description)
async def admin_save_description_text(message: types.Message, state: FSMContext):
    await state.update_data(description=message.text)
    user_data = await state.get_data()
    cat_id = user_data["chosen_category"]

    if cat_id == "accessories":
        await state.update_data(temp_sizes={"One Size": 1})
        await message.answer("Для аксессуаров размерная сетка пропущена.\nОтправьте ФОТОГРАФИЮ товара для завершения:")
        await state.set_state(AddProductStates.waiting_for_photo)
    else:
        await message.answer(
            text="Описание сохранено. Теперь введите ДОСТУПНЫЕ РАЗМЕРЫ товара:",
            reply_markup=get_sizes_setup_keyboard(cat_id)
        )
        await state.set_state(AddProductStates.waiting_for_size_name)

@admin_router.callback_query(lambda call: call.data == "skip_description", AddProductStates.waiting_for_description)
async def admin_skip_description(call: types.CallbackQuery, state: FSMContext):
    # ПУСТОЕ ОПИСАНИЕ НА СЛУЧАЙ ПРОПУСКА
    await state.update_data(description="")
    await call.answer("Шаг пропущен")

    user_data = await state.get_data()
    cat_id = user_data["chosen_category"]

    if cat_id == "accessories":
        await state.update_data(temp_sizes={"One Size": 1})
        await call.message.answer("Товар будет добавлен без описания.\nОтправьте ФОТОГРАФИЮ товара для завершения:")
        await state.set_state(AddProductStates.waiting_for_photo)
    else:
        await call.message.answer(
            text="Товар будет добавлен без описания.\nТеперь введите ДОСТУПНЫЕ РАЗМЕРЫ товара:",
            reply_markup=get_sizes_setup_keyboard(cat_id)
        )
        await state.set_state(AddProductStates.waiting_for_size_name)

@admin_router.callback_query(lambda call: call.data.startswith("setup_size_"), AddProductStates.waiting_for_size_name)
async def admin_select_size_button(call: types.CallbackQuery, state: FSMContext):
    selected_size = call.data.replace("setup_size_", "")
    await state.update_data(current_editing_size=selected_size)
    await call.message.answer(text=f"Сколько позиций с размером <b>{selected_size}</b> добавить на склад?", parse_mode="HTML")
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

    if size_name in temp_sizes:
        temp_sizes[size_name] += count
    else:
        temp_sizes[size_name] = count

    await state.update_data(temp_sizes=temp_sizes)
    await message.answer(text=f"Отлично! Всего в этой сессии добавлено {temp_sizes[size_name]} шт для размера {size_name}.")
    await message.answer("Введите СЛЕДУЮЩИЕ РАЗМЕРЫ (или завершите ввод):", reply_markup=get_sizes_setup_keyboard(cat_id))
    await state.set_state(AddProductStates.waiting_for_size_name)

@admin_router.callback_query(lambda call: call.data == "finish_sizes_input", AddProductStates.waiting_for_size_name)
async def admin_finish_sizes(call: types.CallbackQuery, state: FSMContext):
    user_data = await state.get_data()
    temp_sizes = user_data["temp_sizes"]
    if not temp_sizes:
        await call.answer("Вы не добавили ни одного размера!", show_alert=True)
        return
    await call.message.answer("Отправьте ФОТОГРАФИЮ товара для завершения:")
    await state.set_state(AddProductStates.waiting_for_photo)
    await call.answer()

@admin_router.message(AddProductStates.waiting_for_photo, lambda message: message.photo)
async def admin_save_photo(message: types.Message, state: FSMContext):
    photo_file_id = message.photo[-1].file_id
    user_data = await state.get_data()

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
        image_id=photo_file_id,
        sizes=product_sizes
    )

    cat_name = await get_category_name(cat_id)
    summary_sizes = ", ".join([f"{k} ({v}шт)" for k, v in product_sizes.items()])

    await message.answer(
        text=f"✅ <b>Товар успешно добавлен в Redis!</b>\n\nID в базе: <code>{product_id}</code>\nРаздел: {cat_name}\nНазвание: {product_title}\nСклад: <code>{summary_sizes}</code>",
        parse_mode="HTML",
        reply_markup=get_admin_menu()
    )
    await state.clear()


# --- МОДУЛЬ: УПРАВЛЕНИЕ ЦЕНАМИ И АКЦИЯМИ ---

@admin_router.message(lambda message: message.text == "🏷 Изменить цену / Акция")
async def admin_change_price_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    builder = InlineKeyboardBuilder()
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        builder.button(text=f"В разделе {cat_name}", callback_data=f"price_cat:{cat_id}")
    builder.adjust(1)
    await message.answer("В какой категории находится товар для изменения цены?", reply_markup=builder.as_markup())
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
    await call.message.answer("Выберите ТОВАР для изменения стоимости:", reply_markup=builder.as_markup())
    await state.set_state(ChangePriceStates.choosing_mode)

@admin_router.callback_query(lambda call: call.data.startswith("price_item:"), ChangePriceStates.choosing_mode)
async def admin_price_choose_mode(call: types.CallbackQuery, state: FSMContext):
    _, cat_id, item_id = call.data.split(":")
    await state.update_data(pr_cat=cat_id, pr_item=item_id)
    await call.answer()

    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Просто изменить цену (без акции)", callback_data="price_mode:normal")
    builder.button(text="🔥 Сделать АКЦИЮ (старая цена зачеркнется)", callback_data="price_mode:promo")
    builder.button(text="❌ Сбросить акцию (вернуть старую цену)", callback_data="price_mode:reset")
    builder.adjust(1)

    item = await get_single_product(item_id)
    await call.message.answer(
        text=f"Выбран товар: <b>{item['title']}</b>\nТекущая цена: {item['price']} KGS\n\nВыберите режим изменения цены:",
        parse_mode="HTML",
        reply_markup=builder.as_markup()
    )
    await state.set_state(ChangePriceStates.waiting_for_new_price)

@admin_router.callback_query(lambda call: call.data.startswith("price_mode:"), ChangePriceStates.waiting_for_new_price)
async def admin_price_process_mode(call: types.CallbackQuery, state: FSMContext):
    mode = call.data.split(":")[1]
    user_data = await state.get_data()
    item_id = user_data["pr_item"]

    await call.answer()

    if mode == "reset":
        success = await reset_product_promo(item_id)
        item = await get_single_product(item_id)
        if success:
            await call.message.answer(f"✅ Акция сброшена! Цена товара '{item['title']}' вернулась к исходной: {item['price']} KGS", reply_markup=get_admin_menu())
        else:
            await call.message.answer("У этого товара и так не было активной акции.", reply_markup=get_admin_menu())
        await state.clear()
        return

    await state.update_data(pr_mode=mode)
    item = await get_single_product(item_id)
    if mode == "promo":
        await call.message.answer(f"Введите НОВУЮ АКЦИОННУЮ цену для товара. (Текущая цена {item['price']} станет зачеркнутой старой):")
    else:
        await call.message.answer("Введите новую цену товара (старая цена сотрется безвозвратно):")

@admin_router.message(ChangePriceStates.waiting_for_new_price)
async def admin_price_execute(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введите корректное число цифрами:")
        return

    new_price = int(message.text)
    user_data = await state.get_data()
    item_id = user_data["pr_item"]
    mode = user_data["pr_mode"]

    is_promo = (mode == "promo")
    await update_product_price(item_id, new_price, is_promo)

    item = await get_single_product(item_id)
    if is_promo:
        msg = f"🔥 <b>Акция успешно запущена!</b>\n\nТовар: {item['title']}\nСтарая цена: <s>{item['old_price']}</s> KGS\nНовая цена: {item['price']} KGS"
    else:
        msg = f"✅ <b>Цена успешно изменена!</b>\n\nТовар: {item['title']}\nНовая стоимость: {item['price']} KGS"

    await message.answer(text=msg, parse_mode="HTML", reply_markup=get_admin_menu())
    await state.clear()


# --- МОДУЛЬ: СПИСАНИЕ ОСТАТКОВ ---

@admin_router.message(lambda message: message.text == "📉 Списать остатки")
async def admin_manage_stock_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return
    builder = InlineKeyboardBuilder()
    categories = await get_categories()
    for cat_id, cat_name in categories.items():
        builder.button(text=f"В разделе {cat_name}", callback_data=f"stock_cat:{cat_id}")
    builder.adjust(1)
    await message.answer("Из какой категории вы хотите списать проданный товар?", reply_markup=builder.as_markup())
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
    for item in goods:
        builder.button(text=f"📦 {item['title']}", callback_data=f"stock_item:{cat_id}:{item['id']}")
    builder.adjust(1)
    await call.message.answer("Выберите ТОВАР для изменения остатков:", reply_markup=builder.as_markup())
    await state.set_state(ManageStockStates.choosing_size)

@admin_router.callback_query(lambda call: call.data.startswith("stock_item:"), ManageStockStates.choosing_size)
async def admin_stock_choose_size(call: types.CallbackQuery, state: FSMContext):
    _, cat_id, item_id = call.data.split(":")
    item = await get_single_product(item_id)
    if not item:
        await call.answer("Товар не найден!", show_alert=True)
        return
    await call.answer()
    await state.update_data(sc_cat=cat_id, sc_item=item_id)
    builder = InlineKeyboardBuilder()
    for size, count in item["sizes"].items():
        if count > 0:
            builder.button(text=f"Размер {size} (остаток: {count} шт)", callback_data=f"stock_size:{size}")

    builder.adjust(1)
    builder.row(types.InlineKeyboardButton(text="🗑 УДАЛИТЬ КАРТОЧКУ ТОВАРА ПОЛНОСТЬЮ", callback_data="stock_delete_full_item"))
    await call.message.answer(f"Какой именно размер у товара <b>{item['title']}</b> вы хотите списать?", parse_mode="HTML", reply_markup=builder.as_markup())
    await state.set_state(ManageStockStates.waiting_for_reduce_count)

@admin_router.callback_query(lambda call: call.data.startswith("stock_size:"), ManageStockStates.waiting_for_reduce_count)
async def admin_stock_get_reduce_count(call: types.CallbackQuery, state: FSMContext):
    size_to_reduce = call.data.split(":")[1]
    await state.update_data(sc_size=size_to_reduce)
    await call.answer()
    await call.message.answer(text=f"Сколько штук размера <b>{size_to_reduce}</b> было продано? (Введите число)", parse_mode="HTML")

@admin_router.message(ManageStockStates.waiting_for_reduce_count)
async def admin_stock_execute_reduce(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Введите число цифрами:")
        return
    reduce_by = int(message.text)
    user_data = await state.get_data()
    item_id = user_data["sc_item"]
    size_name = user_data["sc_size"]

    item = await get_single_product(item_id)
    if not item or size_name not in item["sizes"]:
        await message.answer("Ошибка! Товар или размер не найден.")
        await state.clear()
        return

    current_stock = item["sizes"][size_name]
    if reduce_by > current_stock:
        await message.answer(f"Ошибка! На складе всего {current_stock} шт. Введите корректное число:")
        return

    await reduce_product_stock(item_id, size_name, reduce_by)
    updated_item = await get_single_product(item_id)
    new_stock = updated_item["sizes"][size_name]

    await message.answer(text=f"📉 <b>Остатки обновлены в Redis!</b>\n\nТовар: {item['title']}\nРазмер {size_name}: Списано {reduce_by} шт. Осталось: {new_stock} шт.", parse_mode="HTML", reply_markup=get_admin_menu())
    await state.clear()

@admin_router.callback_query(lambda call: call.data == "stock_delete_full_item", ManageStockStates.waiting_for_reduce_count)
async def admin_stock_delete_full(call: types.CallbackQuery, state: FSMContext):
    user_data = await state.get_data()
    cat_id = user_data["sc_cat"]
    item_id = user_data["sc_item"]

    await delete_full_product(cat_id, item_id)
    await call.answer("Карточка товара полностью удалена из Redis!", show_alert=True)
    await call.message.delete()
    await state.clear()
