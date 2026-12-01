from datetime import datetime
from functools import lru_cache

import pandas as pd

from concrete_analysis import METRIC_TITLES
from concrete_model import (
    DEFAULT_MODEL,
    FEATURES,
    LABELS,
    predict_strength,
    train_model,
    validate_recipe,
)
from course_examples import EXAMPLES
from course_storage import CourseStorage, forecast_details, load_version


EXAMPLE = " ".join(str(value) for value in next(iter(EXAMPLES.values())))
HELP = (
    "Введите восемь чисел через пробел в таком порядке\n"
    "Цемент, шлак, зола-унос, вода, суперпластификатор, "
    "крупный заполнитель, мелкий заполнитель, возраст\n"
    "Дозировки указаны в кг/м^3, возраст в днях\n"
    "Для прогноза используйте /predict, примеры доступны в /example\n"
    f"Пример\n{EXAMPLE}"
)


def parse_recipe(text):
    """Проверяет восемь чисел, которые отправил пользователь"""
    fields = text.strip().replace(",", ".").split()
    if len(fields) != len(FEATURES):
        raise ValueError("Введите семь дозировок и возраст через пробел")

    recipe = dict(zip(FEATURES, fields))
    values = validate_recipe(recipe)
    if not any(values[name] for name in FEATURES[:-1]):
        raise ValueError("Введите дозировку хотя бы одного компонента смеси")
    return values


def prediction_result(recipe, model, ranges=None):
    """Возвращает прогноз и поля, нужные экрану и тестам"""
    values = validate_recipe(recipe)
    if not any(values[name] for name in FEATURES[:-1]):
        raise ValueError("Введите дозировку хотя бы одного компонента смеси")

    strength = predict_strength(model, values)
    outside = []
    for name, limits in (ranges or {}).items():
        if name in values and not limits[0] <= values[name] <= limits[1]:
            outside.append(name)

    strength_text = f"{strength:.2f}".replace(".", ",")
    text = f"Прогноз прочности {strength_text} МПа"
    if outside:
        labels = ", ".join(LABELS[name].lower() for name in outside)
        text += f"\nВне диапазона данных модели: {labels}"

    return {
        "strength": strength,
        "recipe": values,
        "forecast": forecast_details(values, strength),
        "outside_ranges": outside,
        "text": text,
    }


def filter_table(table, query):
    """Оставляет строки, где встречается введённый текст"""
    query = query.strip()
    if not query:
        return table.copy()
    matches = table.astype(str).apply(
        lambda column: column.str.contains(query, case=False, regex=False, na=False)
    )
    return table.loc[matches.any(axis=1)].reset_index(drop=True)


def version_summary(version):
    trained_at = datetime.fromisoformat(version["trained_at"])
    metrics = version["metrics"]
    rows = [
        f"Модель: {version['name']}",
        f"Дата обучения: {trained_at:%d.%m.%Y %H:%M}",
        f"Образцов в обучающих данных: {version['rows']}",
        f"Образцов для проверки: {version['test_rows']}",
    ]
    for key in ("mae", "rmse", "r2"):
        value = f"{metrics[key]:.3f}".replace(".", ",")
        rows.append(f"{METRIC_TITLES[key]}: {value}")
    return "\n".join(rows)


@lru_cache(maxsize=32)
def version_model(path):
    return load_version(path)["model"] if path else train_model()


def current_model():
    versions = CourseStorage().versions(DEFAULT_MODEL)
    return version_model(versions[0] if versions else None)


def answer(text, get_model=current_model):
    fields = text.strip().split()
    if not fields:
        return "Введите состав смеси или команду /help"
    command = fields[0].lower().split("@")[0]
    if command in ("/start", "/help"):
        return HELP
    if command == "/example":
        return EXAMPLE
    if command == "/predict":
        fields = fields[1:]
    elif command.startswith("/"):
        return "Команда неизвестна, список команд в /help"
    try:
        recipe = parse_recipe(" ".join(fields))
        return prediction_result(recipe, get_model())["text"]
    except ValueError as error:
        return f"Ошибка ввода: {error}"


def handle_update(update, get_model=current_model):
    message = update.get("message", {})
    text = message.get("text")
    chat_id = message.get("chat", {}).get("id")
    if not isinstance(text, str) or not isinstance(chat_id, int):
        return None
    return {"method": "sendMessage", "chat_id": chat_id, "text": answer(text, get_model)}
