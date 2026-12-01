"""Telegram интерфейс к функциям курсового приложения"""

import asyncio
from datetime import datetime
from io import BytesIO
import os
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    BotCommand,
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from bot import filter_table, parse_recipe, prediction_result, version_summary
from concrete_analysis import data_tables, draw_forecast_chart
from concrete_model import DEFAULT_MODEL, FEATURES, MODEL_IDS, TARGET, load_data
from course_charts import CHARTS, CHART_NOTES, chart_bytes
from course_examples import EXAMPLES
from course_storage import CourseStorage, export_analysis, load_version


ROOT = Path(__file__).resolve().parent
USER_STATES = {}
TRAINING_TASKS = {}
DATA = None
TABLES = None
HELP_TEXT = """Справка по боту

Прогноз
Выберите модель и её версию, нажмите один из трёх примеров или введите состав вручную
Числа вводятся в порядке: цемент, шлак, зола-унос, вода, суперпластификатор, крупный и мелкий заполнитель, возраст
Дозировки указываются в кг/м^3, возраст в днях

Данные
Бот берёт очищенные данные из concrete_strength.csv, удаляет полные дубликаты и может отправить любую таблицу в CSV
Поиск работает по выбранной таблице

Анализ
Можно получить шесть готовых PNG графиков из ноутбука, включая важность признаков четырёх моделей приложения
Графики отправляются как PNG

Модели
Можно просмотреть сохранённые версии и метрики, выбрать версию или обучить новую на текущем CSV

Экспорт и журнал
Кнопка «Сохранить JSON» отправляет отчёт с выбранной моделью, метриками, важностью признаков, таблицей и последним прогнозом
Действия бота сохраняются в SQLite файл .course_runtime/actions.sqlite3"""


def read_token():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    settings = ROOT / ".env"

    if not token and settings.exists():
        for line in settings.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() == "TELEGRAM_BOT_TOKEN":
                token = value.strip().strip("\"'").strip()
                break

    if not token:
        raise SystemExit(
            "Не найден токен бота. Скопируйте .env.example в .env "
            "и вставьте токен от BotFather"
        )
    return token


def user_state(user_id):
    return USER_STATES.setdefault(user_id, {
        "model": DEFAULT_MODEL,
        "version": None,
        "table": "Чистые данные",
        "pending": None,
        "forecast": None,
        "chart": CHARTS[5],
    })


def log_action(storage, user, action, **details):
    person = getattr(user, "from_user", None)
    if person is None:
        person = user
    storage.log(
        action,
        channel="telegram",
        user_id=getattr(person, "id", None),
        username=getattr(person, "username", None),
        **details,
    )


def get_tables():
    global DATA, TABLES
    if DATA is None:
        DATA = load_data()
        TABLES = data_tables(DATA)
    return DATA, TABLES


def refresh_tables():
    global DATA, TABLES
    DATA = load_data()
    TABLES = data_tables(DATA)
    return DATA, TABLES


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="Прогноз", callback_data="menu:forecast"),
            InlineKeyboardButton(text="Данные", callback_data="menu:data"),
        ],
        [
            InlineKeyboardButton(text="Анализ", callback_data="menu:analysis"),
            InlineKeyboardButton(text="Модели", callback_data="menu:models"),
        ],
        [
            InlineKeyboardButton(text="Справка", callback_data="menu:help"),
            InlineKeyboardButton(text="Сохранить JSON", callback_data="export:json"),
        ],
    ])


def chunk_buttons(buttons, size=2):
    return [buttons[index:index + size] for index in range(0, len(buttons), size)]


def forecast_menu():
    examples = list(EXAMPLES.items())
    buttons = [
        InlineKeyboardButton(text=title, callback_data=f"example:{index}")
        for index, (title, _) in enumerate(examples)
    ]
    rows = chunk_buttons(buttons, 1)
    rows.extend([
        [InlineKeyboardButton(text="Ввести состав вручную", callback_data="predict:custom")],
        [
            InlineKeyboardButton(text="Выбрать модель", callback_data="forecast:model"),
            InlineKeyboardButton(text="Выбрать версию", callback_data="forecast:version"),
        ],
        [InlineKeyboardButton(text="Главное меню", callback_data="menu:home")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def models_menu():
    names = list(MODEL_IDS)
    buttons = [
        InlineKeyboardButton(text=name, callback_data=f"model:{index}:0")
        for index, name in enumerate(names)
    ]
    rows = chunk_buttons(buttons, 1)
    rows.append([InlineKeyboardButton(text="Главное меню", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def charts_menu():
    buttons = [
        InlineKeyboardButton(text=title, callback_data=f"chart:{index}")
        for index, title in enumerate(CHARTS)
    ]
    rows = chunk_buttons(buttons, 1)
    rows.append([InlineKeyboardButton(text="Главное меню", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def data_menu():
    _, tables = get_tables()
    buttons = [
        InlineKeyboardButton(text=title, callback_data=f"table:{index}")
        for index, title in enumerate(tables)
    ]
    rows = chunk_buttons(buttons, 1)
    rows.extend([
        [
            InlineKeyboardButton(text="Сводка данных", callback_data="data:summary"),
            InlineKeyboardButton(text="Поиск", callback_data="data:search"),
        ],
        [InlineKeyboardButton(text="Главное меню", callback_data="menu:home")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def model_versions(storage, name):
    found = []
    for path in storage.versions(name):
        try:
            version = load_version(path)
        except Exception:
            continue
        found.append((path, version))
    return found


def latest_versions(storage):
    found = {}
    for name in MODEL_IDS:
        paths = storage.versions(name)
        if not paths:
            continue
        try:
            found[name] = load_version(paths[0])
        except Exception:
            continue
    return found


def selected_version(storage, state):
    name = state.get("model", DEFAULT_MODEL)
    versions = model_versions(storage, name)
    if not versions:
        state["version"] = None
        return None

    wanted = state.get("version")
    for path, version in versions:
        if path.stem == wanted:
            return path, version

    path, version = versions[0]
    state["version"] = path.stem
    return path, version


def image_bytes(draw, *args):
    figure = Figure(figsize=(10, 6), layout="constrained")
    FigureCanvasAgg(figure)
    draw(figure, *args)
    stream = BytesIO()
    figure.savefig(stream, format="png", dpi=160)
    return stream.getvalue()


def chart_image(title):
    return chart_bytes(title)


def forecast_image(model, recipe):
    return image_bytes(draw_forecast_chart, model, recipe)


def data_summary_text(data):
    low, high = int(data["age"].min()), int(data["age"].max())
    mean = f"{data[TARGET].mean():.2f}".replace(".", ",")
    return (
        "Используются очищенные данные из concrete_strength.csv\n"
        f"Строк после удаления полных дубликатов: {len(data)}\n"
        f"Средняя прочность: {mean} МПа\n"
        f"Возраст образцов: {low}-{high} дней"
    )


async def send_forecast(message, user, recipe, storage, state, example_name=None):
    chosen = selected_version(storage, state)
    if chosen is None:
        log_action(storage, user, "prediction_failed", reason="model_not_trained")
        await message.answer(
            "У выбранной модели пока нет сохранённой версии\n"
            "Открой раздел «Модели» и нажми «Обучить модель»",
            reply_markup=models_menu(),
        )
        return

    path, version = chosen
    try:
        result = prediction_result(recipe, version["model"], version.get("ranges"))
    except ValueError as error:
        log_action(storage, user, "prediction_failed", error=str(error))
        await message.answer(f"Проверь состав смеси\n{error}", reply_markup=forecast_menu())
        return

    state["forecast"] = result["forecast"]
    caption = f"Модель: {version['name']}\nВерсия: {version['version']}"
    if example_name:
        caption = f"{example_name}\n{caption}"
    log_action(
        storage,
        user,
        "prediction",
        model=version["name"],
        version=version["version"],
        outside_ranges=bool(result["outside_ranges"]),
        **result["forecast"],
    )
    await message.answer(f"{result['text']}\n{caption}")
    image = forecast_image(version["model"], result["recipe"])
    await message.answer_photo(
        BufferedInputFile(image, filename="прогноз_по_возрасту.png"),
        caption="Прогноз прочности при разном возрасте бетона",
    )
    await message.answer("Выбери следующее действие", reply_markup=main_menu())


async def send_csv(message, table, title):
    safe_title = "".join(char if char.isalnum() else "_" for char in title).strip("_")
    content = table.to_csv(index=False).encode("utf-8-sig")
    file = BufferedInputFile(content, filename=f"{safe_title}.csv")
    await message.answer_document(
        file,
        caption=f"{title}\nСтрок: {len(table)}\nСтолбцов: {len(table.columns)}",
    )


async def send_json(message, user, storage, state):
    chosen = selected_version(storage, state)
    if chosen is None:
        await message.answer(
            "Для JSON отчёта сначала нужна сохранённая версия модели",
            reply_markup=models_menu(),
        )
        return

    _, tables = get_tables()
    table_name = state.get("table", "Чистые данные")
    if table_name not in tables:
        table_name = "Чистые данные"
    path, version = chosen
    export_folder = storage.path / "telegram_exports"
    export_folder.mkdir(parents=True, exist_ok=True)
    filename = f"анализ_{datetime.now():%Y%m%d_%H%M%S}_{path.stem}.json"
    report_path = export_folder / filename
    try:
        export_analysis(
            report_path,
            version,
            table_name,
            tables[table_name],
            state.get("forecast"),
            state.get("chart"),
            latest_versions(storage),
        )
        await message.answer_document(
            FSInputFile(report_path, filename="анализ_бетона.json"),
            caption="JSON отчёт по выбранной версии модели",
        )
        log_action(storage, user, "export_saved", file=filename, version=version["version"])
    except (OSError, ValueError, KeyError) as error:
        log_action(storage, user, "export_failed", error=str(error))
        await message.answer(f"Не получилось собрать JSON отчёт\n{error}")
    finally:
        report_path.unlink(missing_ok=True)


async def show_model_versions(message, user, storage, state, name, page=0):
    state["model"] = name
    versions = model_versions(storage, name)
    if versions and state.get("version") not in {path.stem for path, _ in versions}:
        state["version"] = versions[0][0].stem

    rows = []
    page_size = 6
    start = page * page_size
    current = versions[start:start + page_size]
    for path, version in current:
        date = datetime.fromisoformat(version["trained_at"]).strftime("%d.%m.%Y %H:%M")
        mae = f"{version['metrics']['mae']:.2f}".replace(".", ",")
        rows.append([InlineKeyboardButton(
            text=f"{date} · MAE {mae}",
            callback_data=f"version:{path.stem}",
        )])

    if page > 0 or start + page_size < len(versions):
        buttons = []
        if page > 0:
            buttons.append(InlineKeyboardButton(
                text="Назад", callback_data=f"modelpage:{list(MODEL_IDS).index(name)}:{page - 1}"
            ))
        if start + page_size < len(versions):
            buttons.append(InlineKeyboardButton(
                text="Ещё версии", callback_data=f"modelpage:{list(MODEL_IDS).index(name)}:{page + 1}"
            ))
        rows.append(buttons)

    rows.append([InlineKeyboardButton(
        text="Переобучить модель",
        callback_data=f"retrain:{list(MODEL_IDS).index(name)}",
    )])
    rows.append([InlineKeyboardButton(text="К списку моделей", callback_data="menu:models")])
    rows.append([InlineKeyboardButton(text="Главное меню", callback_data="menu:home")])

    if versions:
        summary = version_summary(versions[0][1])
        text = f"{name}\nПоследняя версия\n{summary}\n\nНажми на строку версии, чтобы выбрать её"
    else:
        text = f"{name}\nСохранённых версий пока нет\nНажми кнопку, чтобы обучить модель"
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def train_one_model(name, storage, user=None):
    existing = TRAINING_TASKS.get(name)
    if existing is not None:
        return await existing

    async def train():
        log_action(storage, user, "training_started", model=name)
        try:
            version = await asyncio.to_thread(lambda: storage.train(name, load_data()))
        except Exception as error:
            log_action(storage, user, "training_failed", model=name, error=str(error))
            raise
        refresh_tables()
        log_action(
            storage,
            user,
            "training_finished",
            model=name,
            version=version["version"],
        )
        return version

    task = asyncio.create_task(train())
    TRAINING_TASKS[name] = task
    try:
        return await task
    finally:
        if TRAINING_TASKS.get(name) is task:
            TRAINING_TASKS.pop(name, None)


async def prepare_missing_models(storage):
    for name in MODEL_IDS:
        if not storage.versions(name):
            try:
                await train_one_model(name, storage)
            except Exception:
                # Ошибка одной модели не мешает запуску остальных
                continue


async def show_forecast(message, user, storage, state):
    chosen = selected_version(storage, state)
    if chosen:
        _, version = chosen
        summary = f"Выбрана модель: {version['name']}\nВерсия: {version['version']}"
    else:
        summary = f"Выбрана модель: {state['model']}\nДля неё пока нет сохранённых версий"
    log_action(storage, user, "tab_selected", section="Прогноз")
    await message.answer(
        f"{summary}\nВыбери готовый состав или введи свой",
        reply_markup=forecast_menu(),
    )


async def show_data(message, user, storage):
    data, _ = get_tables()
    log_action(storage, user, "tab_selected", section="Данные")
    await message.answer(data_summary_text(data), reply_markup=data_menu())


async def show_analysis(message, user, storage):
    log_action(storage, user, "tab_selected", section="Анализ")
    await message.answer(
        "Выбери график для выгрузки в PNG\n"
        "График важности сравнивает последние версии всех сохранённых моделей",
        reply_markup=charts_menu(),
    )


async def show_models(message, user, storage):
    rows = []
    for name in MODEL_IDS:
        versions = model_versions(storage, name)
        if versions:
            latest = versions[0][1]
            mae = f"{latest['metrics']['mae']:.2f}".replace(".", ",")
            rows.append(f"{name}: {len(versions)} версий, MAE {mae} МПа")
        else:
            rows.append(f"{name}: ещё не обучена")
    log_action(storage, user, "tab_selected", section="Модели")
    await message.answer(
        "Сохранённые модели\n" + "\n".join(rows) + "\n\nВыбери модель",
        reply_markup=models_menu(),
    )


async def handle_callback(callback: CallbackQuery, storage):
    await callback.answer()
    user_id = callback.from_user.id
    state = user_state(user_id)
    data = callback.data or ""
    message = callback.message
    log_action(storage, callback.from_user, "telegram_action", callback=data)

    if data == "menu:home":
        await message.answer("Главное меню", reply_markup=main_menu())
    elif data == "menu:forecast":
        await show_forecast(message, callback.from_user, storage, state)
    elif data == "menu:data":
        await show_data(message, callback.from_user, storage)
    elif data == "menu:analysis":
        await show_analysis(message, callback.from_user, storage)
    elif data == "menu:models":
        await show_models(message, callback.from_user, storage)
    elif data == "menu:help":
        log_action(storage, callback.from_user, "help_opened")
        await message.answer(HELP_TEXT, reply_markup=main_menu())
    elif data == "export:json":
        await send_json(message, callback.from_user, storage, state)
    elif data == "forecast:model":
        await message.answer("Выбери модель", reply_markup=models_menu())
    elif data == "forecast:version":
        await show_model_versions(message, callback.from_user, storage, state, state["model"])
    elif data == "predict:custom":
        state["pending"] = "recipe"
        log_action(storage, callback.from_user, "prediction_input_started")
        await message.answer(
            "Отправь восемь чисел через пробел\n"
            "Цемент, шлак, зола-унос, вода, суперпластификатор, "
            "крупный заполнитель, мелкий заполнитель, возраст\n"
            "Дозировки в кг/м^3, возраст в днях\n"
            "Можно использовать запятую в десятичной дроби",
        )
    elif data.startswith("example:"):
        index = int(data.split(":", 1)[1])
        title, values = list(EXAMPLES.items())[index]
        state["pending"] = None
        await send_forecast(
            message,
            callback.from_user,
            dict(zip(FEATURES, values)),
            storage,
            state,
            title,
        )
    elif data.startswith("model:"):
        _, index, page = data.split(":")
        name = list(MODEL_IDS)[int(index)]
        state["model"] = name
        versions = model_versions(storage, name)
        state["version"] = versions[0][0].stem if versions else None
        log_action(storage, callback.from_user, "model_selected", model=name)
        await show_model_versions(message, callback.from_user, storage, state, name, int(page))
    elif data.startswith("modelpage:"):
        _, index, page = data.split(":")
        name = list(MODEL_IDS)[int(index)]
        await show_model_versions(message, callback.from_user, storage, state, name, int(page))
    elif data.startswith("version:"):
        stem = data.split(":", 1)[1]
        path = next((path for path in storage.models.glob("*.joblib") if path.stem == stem), None)
        try:
            if path is None:
                raise ValueError("Сохранённая версия не найдена")
            version = load_version(path)
            if version["name"] not in MODEL_IDS:
                raise ValueError("В файле указана неизвестная модель")
        except (OSError, ValueError, KeyError, EOFError) as error:
            await message.answer(f"Не получилось открыть версию\n{error}")
        else:
            state["model"] = version["name"]
            state["version"] = stem
            state["forecast"] = None
            log_action(
                storage,
                callback.from_user,
                "version_selected",
                model=version["name"],
                version=version["version"],
            )
            await message.answer(
                f"Выбрана версия модели\n{version_summary(version)}",
                reply_markup=forecast_menu(),
            )
    elif data.startswith("retrain:"):
        index = int(data.split(":", 1)[1])
        name = list(MODEL_IDS)[index]
        state["model"] = name
        await message.answer(f"Обучаю модель «{name}», это может занять несколько минут")
        try:
            version = await train_one_model(name, storage, callback.from_user)
        except Exception as error:
            await message.answer(f"Не получилось обучить модель\n{error}")
        else:
            state["version"] = version["version"]
            state["forecast"] = None
            await message.answer(
                f"Модель обучена, новая версия сохранена\n{version_summary(version)}",
                reply_markup=main_menu(),
            )
    elif data.startswith("chart:"):
        index = int(data.split(":", 1)[1])
        title = CHARTS[index]
        state["chart"] = title
        try:
            png = chart_image(title)
            await message.answer_photo(
                BufferedInputFile(png, filename=f"chart_{index + 1}.png"),
                caption=f"{title}\n{CHART_NOTES[title]}",
            )
            log_action(storage, callback.from_user, "chart_export_saved", chart=title)
        except (OSError, ValueError, KeyError) as error:
            log_action(storage, callback.from_user, "chart_export_failed", chart=title, error=str(error))
            await message.answer(f"Не получилось построить график\n{error}")
        await message.answer("Выбери ещё один график", reply_markup=charts_menu())
    elif data.startswith("table:"):
        _, tables = get_tables()
        index = int(data.split(":", 1)[1])
        title = list(tables)[index]
        state["table"] = title
        log_action(storage, callback.from_user, "table_selected", table=title)
        await send_csv(message, tables[title], title)
        await message.answer("Выбери таблицу или задай поиск", reply_markup=data_menu())
    elif data == "data:summary":
        dataset, _ = get_tables()
        log_action(storage, callback.from_user, "data_summary_opened")
        await message.answer(data_summary_text(dataset), reply_markup=data_menu())
    elif data == "data:search":
        state["pending"] = "search"
        log_action(storage, callback.from_user, "table_search_started", table=state["table"])
        await message.answer(f"Напиши текст для поиска в таблице «{state['table']}»")


async def handle_message(message: Message, storage):
    text = (message.text or "").strip()
    state = user_state(message.from_user.id)
    command = text.split(maxsplit=1)[0].lower().split("@")[0] if text else ""
    log_action(storage, message.from_user, "telegram_message", command=command, pending=state.get("pending"))

    args = text.split(maxsplit=1)[1] if len(text.split(maxsplit=1)) == 2 else ""
    if command in ("/start", "/menu"):
        state["pending"] = None
        log_action(storage, message.from_user, "menu_opened")
        await message.answer(
            "Привет, здесь доступны основные разделы приложения",
            reply_markup=main_menu(),
        )
        return
    if command == "/help":
        state["pending"] = None
        log_action(storage, message.from_user, "help_opened")
        await message.answer(HELP_TEXT, reply_markup=main_menu())
        return
    if command in ("/predict", "/example"):
        if args:
            try:
                recipe = parse_recipe(args)
            except ValueError as error:
                await message.answer(f"Проверь состав смеси\n{error}", reply_markup=forecast_menu())
                return
            await send_forecast(message, message.from_user, recipe, storage, state)
        else:
            await show_forecast(message, message.from_user, storage, state)
        return
    if command == "/data":
        await show_data(message, message.from_user, storage)
        return
    if command == "/analysis":
        await show_analysis(message, message.from_user, storage)
        return
    if command == "/models":
        await show_models(message, message.from_user, storage)
        return
    if command == "/export":
        await send_json(message, message.from_user, storage, state)
        return

    pending = state.get("pending")
    if pending == "search":
        state["pending"] = None
        _, tables = get_tables()
        table_name = state.get("table", "Чистые данные")
        filtered = filter_table(tables[table_name], text)
        log_action(
            storage,
            message.from_user,
            "table_search",
            table=table_name,
            query=text,
            matches=len(filtered),
        )
        if filtered.empty:
            await message.answer("Совпадений нет", reply_markup=data_menu())
        else:
            await send_csv(message, filtered, f"Результаты поиска · {table_name}")
            await message.answer("Поиск завершён", reply_markup=data_menu())
        return

    try:
        recipe = parse_recipe(text)
    except ValueError as error:
        if pending == "recipe":
            await message.answer(f"Проверь числа и попробуй ещё раз\n{error}")
        else:
            await message.answer(
                "Выбери раздел в меню или отправь восемь чисел для прогноза\n"
                f"{error}",
                reply_markup=main_menu(),
            )
        return
    state["pending"] = None
    await send_forecast(message, message.from_user, recipe, storage, state)


async def main():
    bot = Bot(token=read_token())
    dispatcher = Dispatcher()
    storage = CourseStorage()

    await bot.set_my_commands([
        BotCommand(command="start", description="Открыть главное меню"),
        BotCommand(command="menu", description="Показать разделы"),
        BotCommand(command="predict", description="Посчитать прогноз"),
        BotCommand(command="example", description="Выбрать готовый состав"),
        BotCommand(command="data", description="Открыть данные"),
        BotCommand(command="analysis", description="Открыть графики"),
        BotCommand(command="models", description="Выбрать модель"),
        BotCommand(command="export", description="Скачать JSON отчёт"),
        BotCommand(command="help", description="Открыть справку"),
    ])

    async def on_message(message):
        await handle_message(message, storage)

    async def on_callback(callback):
        await handle_callback(callback, storage)

    dispatcher.message.register(on_message, F.text)
    dispatcher.callback_query.register(on_callback, F.data)

    # Как и приложение, бот создаёт версии моделей, которых ещё нет на диске
    startup_task = asyncio.create_task(prepare_missing_models(storage))
    try:
        await dispatcher.start_polling(bot)
    finally:
        if not startup_task.done():
            startup_task.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
