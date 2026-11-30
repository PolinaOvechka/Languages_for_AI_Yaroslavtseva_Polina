from functools import lru_cache

from concrete_model import DEFAULT_MODEL, FEATURES, predict_strength, train_model
from course_storage import CourseStorage, load_version


EXAMPLE = "326 90 75 182 6 1000 770 28"
HELP = (
    "Введите дозировки через пробел в таком порядке\n"
    "Цемент, шлак, зола-унос, вода, суперпластификатор, "
    "крупный заполнитель, мелкий заполнитель, возраст\n"
    "Дозировки в кг/м^3, возраст в днях\n"
    "Команда /example показывает пример, /predict принимает состав\n"
    f"Пример\n{EXAMPLE}"
)


@lru_cache(maxsize=1)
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
    if len(fields) != len(FEATURES):
        return "Введите семь дозировок и возраст через пробел, пример в /example"

    recipe = {key: value.replace(",", ".") for key, value in zip(FEATURES, fields)}
    try:
        strength = predict_strength(get_model(), recipe)
        if not any(float(recipe[name]) for name in FEATURES[:-1]):
            raise ValueError("Введите дозировки компонентов смеси")
    except ValueError as error:
        return f"Ошибка ввода: {error}"
    value = f"{strength:.2f}".replace(".", ",")
    return f"Прогноз прочности {value} МПа"


def handle_update(update, get_model=current_model):
    message = update.get("message", {})
    text = message.get("text")
    chat_id = message.get("chat", {}).get("id")
    if not isinstance(text, str) or not isinstance(chat_id, int):
        return None
    return {"method": "sendMessage", "chat_id": chat_id, "text": answer(text, get_model)}
