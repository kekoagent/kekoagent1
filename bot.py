import os
import json
import logging
from datetime import datetime
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove, InputMediaPhoto
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters, ConversationHandler
)
import anthropic

logging.basicConfig(format="%(asctime)s — %(levelname)s — %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
ANTHROPIC_KEY  = os.environ["ANTHROPIC_API_KEY"]
DATA_FILE      = "listings.json"

# ── СОСТОЯНИЯ ────────────────────────────────────────────────────
(IDLE, Q_TYPE, Q_ADDRESS, Q_PRICE, Q_BEDS, Q_BATHS, Q_AREA,
 Q_FLOOR, Q_TITLE, Q_TAXES, Q_YEAR, Q_PARKING, Q_FURNISHED,
 Q_CONDITION, Q_FEATURES, Q_PHOTOS, Q_NOTES, SEARCH) = range(18)

QUESTIONS = [
    {"state": Q_TYPE,      "key": "type",       "label": "Тип объекта",
     "text": "🏠 *Шаг 1/16 — Тип объекта*\n\nКакой тип недвижимости?",
     "kb": [["🏢 Квартира", "🏠 Дом"], ["🏡 Вилла", "🏗 Студия"], ["🏬 Коммерческая"]]},

    {"state": Q_ADDRESS,   "key": "address",    "label": "Адрес / Локация",
     "text": "📍 *Шаг 2/16 — Адрес*\n\nУкажите адрес или район _(город, район, улица)_:",
     "kb": None},

    {"state": Q_PRICE,     "key": "price",      "label": "Цена",
     "text": "💰 *Шаг 3/16 — Цена*\n\nЦена продажи или аренды?",
     "kb": None},

    {"state": Q_BEDS,      "key": "bedrooms",   "label": "Спальни",
     "text": "🛏 *Шаг 4/16 — Спальни*\n\nСколько спален?",
     "kb": [["Студия", "1", "2"], ["3", "4", "5+"]]},

    {"state": Q_BATHS,     "key": "bathrooms",  "label": "Ванные",
     "text": "🚿 *Шаг 5/16 — Ванные комнаты*\n\nСколько ванных комнат?",
     "kb": [["1", "2", "3", "4+"]]},

    {"state": Q_AREA,      "key": "area",       "label": "Площадь",
     "text": "📐 *Шаг 6/16 — Площадь*\n\nОбщая площадь? _(м² или кв. фут)_",
     "kb": None},

    {"state": Q_FLOOR,     "key": "floor",      "label": "Этаж",
     "text": "🏢 *Шаг 7/16 — Этаж*\n\nНа каком этаже и сколько этажей?\n_Пример: «5 из 12» или «н/д» для домов_",
     "kb": [["н/д"]]},

    {"state": Q_TITLE,     "key": "land_title", "label": "Право собственности",
     "text": "📜 *Шаг 8/16 — Право собственности*\n\nТип права собственности / земельный титул?",
     "kb": [["Фрихолд", "Лизхолд"], ["Долевая собственность", "Без документов"], ["Другое"]]},

    {"state": Q_TAXES,     "key": "taxes",      "label": "Налоги",
     "text": "🧾 *Шаг 9/16 — Налоги*\n\nНалоги на недвижимость оплачены?",
     "kb": [["✅ Да, оплачены"], ["❌ Нет, не оплачены"], ["⚠️ Частично"]]},

    {"state": Q_YEAR,      "key": "year",       "label": "Год постройки",
     "text": "📅 *Шаг 10/16 — Год постройки*\n\nГод постройки или последнего ремонта?",
     "kb": None},

    {"state": Q_PARKING,   "key": "parking",    "label": "Парковка",
     "text": "🚗 *Шаг 11/16 — Парковка*\n\nЕсть ли парковочное место?",
     "kb": [["✅ Гараж", "✅ Открытая"], ["❌ Нет"]]},

    {"state": Q_FURNISHED, "key": "furnished",  "label": "Мебель",
     "text": "🛋 *Шаг 12/16 — Мебель*\n\nМеблированность объекта?",
     "kb": [["Полностью меблирована"], ["Частично меблирована"], ["Без мебели"]]},

    {"state": Q_CONDITION, "key": "condition",  "label": "Состояние",
     "text": "🔧 *Шаг 13/16 — Состояние*\n\nВ каком состоянии объект?",
     "kb": [["Новостройка"], ["Отличное", "Хорошее"], ["Требует ремонта"]]},

    {"state": Q_FEATURES,  "key": "features",   "label": "Особенности",
     "text": "⭐ *Шаг 14/16 — Особенности*\n\nОсобенности и удобства:\n_бассейн, сад, вид на море, балкон, лифт..._\n\nИли напишите *нет*",
     "kb": [["нет"]]},

    {"state": Q_PHOTOS,    "key": "photos",     "label": "Фотографии",
     "text": "📸 *Шаг 15/16 — Фотографии*\n\nОтправьте фотографии объекта.\nМожно несколько подряд.\n\nКогда закончите — нажмите *Готово*",
     "kb": [["✅ Готово", "⏭ Пропустить фото"]]},

    {"state": Q_NOTES,     "key": "notes",      "label": "Дополнительно",
     "text": "📝 *Шаг 16/16 — Дополнительно*\n\nДоп. информация:\n_коммунальные платежи, причина продажи, HOA..._\n\nИли напишите *нет*",
     "kb": [["нет"]]},
]

STATE_TO_IDX = {q["state"]: i for i, q in enumerate(QUESTIONS)}

# ── ДАННЫЕ ────────────────────────────────────────────────────────
def load_listings():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def save_listings(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ── ФОРМАТИРОВАНИЕ ────────────────────────────────────────────────
def format_card(listing, short=False):
    d = listing.get("data", {})
    title = listing.get("title", "Объект")
    lid = listing.get("id", "")

    if short:
        parts = [
            d.get("type", "").replace("🏢","").replace("🏠","").replace("🏡","").replace("🏗","").replace("🏬","").strip(),
            (d.get("bedrooms","") + " сп.") if d.get("bedrooms") else "",
            d.get("area", ""),
            d.get("address", "").split(",")[0] if d.get("address") else "",
        ]
        meta = " · ".join(p for p in parts if p)
        price = d.get("price", "")
        text = f"🏡 *{title}*\n{meta}"
        if price:
            text += f"\n💰 {price}"
        return text

    rows = [
        ("🏠", "Тип",                 d.get("type")),
        ("📍", "Адрес",               d.get("address")),
        ("💰", "Цена",                d.get("price")),
        ("🛏", "Спальни",             d.get("bedrooms")),
        ("🚿", "Ванные",              d.get("bathrooms")),
        ("📐", "Площадь",             d.get("area")),
        ("🏢", "Этаж",                d.get("floor")),
        ("📜", "Право собственности", d.get("land_title")),
        ("🧾", "Налоги",              d.get("taxes")),
        ("📅", "Год постройки",       d.get("year")),
        ("🚗", "Парковка",            d.get("parking")),
        ("🛋", "Мебель",              d.get("furnished")),
        ("🔧", "Состояние",           d.get("condition")),
        ("⭐", "Особенности",         d.get("features")),
        ("📝", "Дополнительно",       d.get("notes")),
    ]
    lines = [f"🏡 *{title}*", f"_Добавлено: {listing.get('created','—')} · ID: {lid}_", ""]
    for icon, label, value in rows:
        if value and str(value).lower() not in ("нет", "н/д", "no", "none"):
            lines.append(f"{icon} *{label}:* {value}")
    return "\n".join(lines)

MAIN_KB = ReplyKeyboardMarkup(
    [["➕ Добавить объект", "🔍 Найти объект"], ["🗂 Моя база", "❓ Помощь"]],
    resize_keyboard=True
)

async def main_menu(update: Update, text: str):
    await update.message.reply_text(text, reply_markup=MAIN_KB, parse_mode="Markdown")

# ── СТАРТ ─────────────────────────────────────────────────────────
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await main_menu(update,
        "👋 Добро пожаловать в *KekoAgent*\\!\n\n"
        "Ваш личный агент по недвижимости\\.\n\n"
        "➕ *Добавить объект* — я задам вопросы и сохраню в базу\n"
        "🔍 *Найти объект* — опишите что ищете, найду из базы\n"
        "🗂 *Моя база* — все сохранённые объекты\n\n"
        "Выберите действие:"
    )
    return IDLE

# ── ДОБАВЛЕНИЕ ────────────────────────────────────────────────────
async def start_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["iv"] = {"data": {}, "photo_ids": []}
    q = QUESTIONS[0]
    kb = ReplyKeyboardMarkup(q["kb"], resize_keyboard=True, one_time_keyboard=True)
    await update.message.reply_text(q["text"], reply_markup=kb, parse_mode="Markdown")
    return Q_TYPE

async def _next(update, context, key, value, next_idx):
    context.user_data["iv"]["data"][key] = value
    if next_idx >= len(QUESTIONS):
        await finish_interview(update, context)
        return IDLE
    q = QUESTIONS[next_idx]
    kb = ReplyKeyboardMarkup(q["kb"], resize_keyboard=True, one_time_keyboard=True) if q["kb"] else ReplyKeyboardRemove()
    await update.message.reply_text(q["text"], reply_markup=kb, parse_mode="Markdown")
    return q["state"]

async def h_type(u, c):      return await _next(u, c, "type",       u.message.text, 1)
async def h_address(u, c):   return await _next(u, c, "address",    u.message.text, 2)
async def h_price(u, c):     return await _next(u, c, "price",      u.message.text, 3)
async def h_beds(u, c):      return await _next(u, c, "bedrooms",   u.message.text, 4)
async def h_baths(u, c):     return await _next(u, c, "bathrooms",  u.message.text, 5)
async def h_area(u, c):      return await _next(u, c, "area",       u.message.text, 6)
async def h_floor(u, c):     return await _next(u, c, "floor",      u.message.text, 7)
async def h_title(u, c):     return await _next(u, c, "land_title", u.message.text, 8)
async def h_taxes(u, c):     return await _next(u, c, "taxes",      u.message.text, 9)
async def h_year(u, c):      return await _next(u, c, "year",       u.message.text, 10)
async def h_parking(u, c):   return await _next(u, c, "parking",    u.message.text, 11)
async def h_furnished(u, c): return await _next(u, c, "furnished",  u.message.text, 12)
async def h_condition(u, c): return await _next(u, c, "condition",  u.message.text, 13)
async def h_features(u, c):  return await _next(u, c, "features",   u.message.text, 14)

async def h_photos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    if update.message.photo:
        fid = update.message.photo[-1].file_id
        context.user_data["iv"]["photo_ids"].append(fid)
        n = len(context.user_data["iv"]["photo_ids"])
        kb = ReplyKeyboardMarkup([["✅ Готово", "⏭ Пропустить фото"]], resize_keyboard=True, one_time_keyboard=True)
        await update.message.reply_text(f"📸 Фото {n} сохранено\\! Ещё или нажмите *Готово*", reply_markup=kb, parse_mode="Markdown")
        return Q_PHOTOS
    if text in ("✅ Готово", "⏭ Пропустить фото", "готово", "пропустить"):
        n = len(context.user_data["iv"]["photo_ids"])
        context.user_data["iv"]["data"]["photos"] = f"{n} фото" if n else "нет фото"
        q = QUESTIONS[15]  # Q_NOTES
        kb = ReplyKeyboardMarkup(q["kb"], resize_keyboard=True, one_time_keyboard=True)
        await update.message.reply_text(q["text"], reply_markup=kb, parse_mode="Markdown")
        return Q_NOTES
    kb = ReplyKeyboardMarkup([["✅ Готово", "⏭ Пропустить фото"]], resize_keyboard=True, one_time_keyboard=True)
    await update.message.reply_text("Отправьте фото или нажмите *Готово*", reply_markup=kb, parse_mode="Markdown")
    return Q_PHOTOS

async def h_notes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["iv"]["data"]["notes"] = update.message.text
    await finish_interview(update, context)
    return IDLE

async def finish_interview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ Сохраняю объект\\.\\.\\.", reply_markup=ReplyKeyboardRemove(), parse_mode="Markdown")
    iv = context.user_data.get("iv", {})
    d  = iv.get("data", {})
    ptype = d.get("type", "Объект")
    for ch in ["🏢","🏠","🏡","🏗","🏬"]:
        ptype = ptype.replace(ch, "").strip()
    addr  = d.get("address", "").split(",")[0].strip()
    title = f"{ptype}{' — ' + addr if addr else ''}"
    listing = {
        "id":        str(int(datetime.now().timestamp())),
        "title":     title,
        "data":      d,
        "photo_ids": iv.get("photo_ids", []),
        "created":   datetime.now().strftime("%d.%m.%Y"),
    }
    listings = load_listings()
    listings.append(listing)
    save_listings(listings)
    await update.message.reply_text(
        f"✅ *Объект сохранён\\!*\n\n{format_card(listing)}",
        reply_markup=MAIN_KB, parse_mode="Markdown"
    )
    pids = listing["photo_ids"]
    if pids:
        if len(pids) == 1:
            await update.message.reply_photo(pids[0], caption="📸 Фото сохранено")
        else:
            await update.message.reply_media_group([InputMediaPhoto(p) for p in pids[:10]])
    context.user_data.clear()

# ── БАЗА ──────────────────────────────────────────────────────────
async def show_vault(update: Update, context: ContextTypes.DEFAULT_TYPE):
    listings = load_listings()
    if not listings:
        await main_menu(update, "📭 База пуста\\. Добавьте первый объект\\!")
        return IDLE
    lines = [f"🗂 *Ваша база — {len(listings)} объект\\(ов\\):*\n"]
    for i, l in enumerate(listings, 1):
        lines.append(f"{i}\\. {format_card(l, short=True)}\n_ID: `{l['id']}`_\n")
    lines.append("─────────────────")
    lines.append("`/show ID` — полная карточка с фото")
    lines.append("`/delete ID` — удалить объект")
    await update.message.reply_text("\n".join(lines), reply_markup=MAIN_KB, parse_mode="MarkdownV2")
    return IDLE

async def cmd_show(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Использование: `/show ID`", parse_mode="Markdown")
        return IDLE
    lid = context.args[0]
    listing = next((l for l in load_listings() if l["id"] == lid), None)
    if not listing:
        await update.message.reply_text(f"❌ ID `{lid}` не найден\\.", parse_mode="MarkdownV2")
        return IDLE
    await update.message.reply_text(format_card(listing), reply_markup=MAIN_KB, parse_mode="Markdown")
    pids = listing.get("photo_ids", [])
    if pids:
        if len(pids) == 1:
            await update.message.reply_photo(pids[0])
        else:
            await update.message.reply_media_group([InputMediaPhoto(p) for p in pids[:10]])
    return IDLE

async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Использование: `/delete ID`", parse_mode="Markdown")
        return IDLE
    lid = context.args[0]
    listings = load_listings()
    new = [l for l in listings if l["id"] != lid]
    if len(new) == len(listings):
        await update.message.reply_text(f"❌ ID `{lid}` не найден\\.", parse_mode="MarkdownV2")
        return IDLE
    save_listings(new)
    await main_menu(update, f"🗑 Объект удалён\\. В базе осталось: *{len(new)}*")
    return IDLE

# ── ПОИСК ─────────────────────────────────────────────────────────
async def start_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    listings = load_listings()
    if not listings:
        await main_menu(update, "📭 База пуста\\. Сначала добавьте объекты\\!")
        return IDLE
    await update.message.reply_text(
        f"🔍 *Поиск по базе*\n\nВ базе *{len(listings)}* объект\\(ов\\)\\.\n\n"
        "Опишите что ищете:\n"
        "_Например: «2\\-комнатная до 200 тыс, фрихолд, с парковкой»_",
        reply_markup=ReplyKeyboardMarkup([["❌ Отмена"]], resize_keyboard=True),
        parse_mode="MarkdownV2"
    )
    return SEARCH

async def do_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.text == "❌ Отмена":
        await main_menu(update, "Поиск отменён\\.")
        return IDLE
    query = update.message.text
    listings = load_listings()
    await update.message.reply_text("🔍 Ищу подходящие объекты\\.\\.\\.", reply_markup=ReplyKeyboardRemove(), parse_mode="MarkdownV2")
    vault = "\n".join([
        f"[{i+1}] ID:{l['id']} | {l['title']} | "
        f"тип:{l['data'].get('type','?')} | спальни:{l['data'].get('bedrooms','?')} | "
        f"площадь:{l['data'].get('area','?')} | цена:{l['data'].get('price','?')} | "
        f"адрес:{l['data'].get('address','?')} | титул:{l['data'].get('land_title','?')} | "
        f"налоги:{l['data'].get('taxes','?')} | состояние:{l['data'].get('condition','?')} | "
        f"мебель:{l['data'].get('furnished','?')} | парковка:{l['data'].get('parking','?')} | "
        f"особенности:{l['data'].get('features','?')}"
        for i, l in enumerate(listings)
    ])
    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=600,
            system='Ты агент по недвижимости. Найди подходящие объекты. Отвечай ТОЛЬКО JSON без markdown: {"intent":"запрос","matches":[{"index":1,"why":"причина"}],"no_match":"сообщение если ничего"}',
            messages=[{"role":"user","content":f"Запрос: {query}\n\nБаза:\n{vault}"}]
        )
        result = json.loads(resp.content[0].text.replace("```json","").replace("```","").strip())
        if not result.get("matches"):
            await main_menu(update, f"🔍 _{result.get('intent', query)}_\n\n{result.get('no_match','Ничего не найдено.')}")
        else:
            matches = [(listings[m["index"]-1], m["why"]) for m in result["matches"] if m["index"]-1 < len(listings)]
            n = len(matches)
            suffix = "е" if n==1 else "я" if 1<n<5 else "й"
            lines = [f"🔍 Найдено *{n}* совпадени{suffix}:\n_{result.get('intent',query)}_\n"]
            for listing, why in matches:
                lines.append(f"{'—'*18}")
                lines.append(format_card(listing, short=True))
                lines.append(f"_ID: `{listing['id']}`_")
                lines.append(f"💡 _{why}_\n")
            lines.append("Подробнее: `/show ID`")
            await update.message.reply_text("\n".join(lines), reply_markup=MAIN_KB, parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Search error: {e}")
        await main_menu(update, "❌ Ошибка поиска\\. Попробуйте ещё раз\\.")
    return IDLE

# ── ПОМОЩЬ ────────────────────────────────────────────────────────
async def show_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await main_menu(update,
        "❓ *Помощь — KekoAgent*\n\n"
        "➕ *Добавить объект* — 16 вопросов, потом сохранение\n"
        "🔍 *Найти объект* — ИИ ищет по вашей базе\n"
        "🗂 *Моя база* — список всех объектов\n\n"
        "*Команды:*\n"
        "`/start` — главное меню\n"
        "`/base` — открыть базу\n"
        "`/show ID` — карточка с фото\n"
        "`/delete ID` — удалить объект\n\n"
        "_Фото хранятся в Telegram\\. Данные — на сервере Railway\\._"
    )
    return IDLE

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await main_menu(update, "❌ Действие отменено\\.")
    return IDLE

# ── ЗАПУСК ────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    TEXT = filters.TEXT & ~filters.COMMAND
    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            MessageHandler(filters.Regex("^➕ Добавить объект$"), start_add),
            MessageHandler(filters.Regex("^🔍 Найти объект$"), start_search),
            MessageHandler(filters.Regex("^🗂 Моя база$"), show_vault),
            MessageHandler(filters.Regex("^❓ Помощь$"), show_help),
        ],
        states={
            IDLE: [
                MessageHandler(filters.Regex("^➕ Добавить объект$"), start_add),
                MessageHandler(filters.Regex("^🔍 Найти объект$"), start_search),
                MessageHandler(filters.Regex("^🗂 Моя база$"), show_vault),
                MessageHandler(filters.Regex("^❓ Помощь$"), show_help),
            ],
            Q_TYPE:      [MessageHandler(TEXT, h_type)],
            Q_ADDRESS:   [MessageHandler(TEXT, h_address)],
            Q_PRICE:     [MessageHandler(TEXT, h_price)],
            Q_BEDS:      [MessageHandler(TEXT, h_beds)],
            Q_BATHS:     [MessageHandler(TEXT, h_baths)],
            Q_AREA:      [MessageHandler(TEXT, h_area)],
            Q_FLOOR:     [MessageHandler(TEXT, h_floor)],
            Q_TITLE:     [MessageHandler(TEXT, h_title)],
            Q_TAXES:     [MessageHandler(TEXT, h_taxes)],
            Q_YEAR:      [MessageHandler(TEXT, h_year)],
            Q_PARKING:   [MessageHandler(TEXT, h_parking)],
            Q_FURNISHED: [MessageHandler(TEXT, h_furnished)],
            Q_CONDITION: [MessageHandler(TEXT, h_condition)],
            Q_FEATURES:  [MessageHandler(TEXT, h_features)],
            Q_PHOTOS:    [MessageHandler(filters.PHOTO | TEXT, h_photos)],
            Q_NOTES:     [MessageHandler(TEXT, h_notes)],
            SEARCH:      [MessageHandler(TEXT, do_search)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    app.add_handler(conv)
    app.add_handler(CommandHandler("base",   show_vault))
    app.add_handler(CommandHandler("show",   cmd_show))
    app.add_handler(CommandHandler("delete", cmd_delete))
    logger.info("KekoAgent запущен!")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
