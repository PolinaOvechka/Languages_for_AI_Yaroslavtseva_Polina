"""Обучение модели и прогноз прочности бетона"""

from math import isfinite
from pathlib import Path

import pandas as pd
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeRegressor


DATA_FILE = Path(__file__).with_name("concrete_strength.csv")
FEATURES = [
    "cement", "slag", "fly_ash", "water", "superplasticizer",
    "coarse_aggregate", "fine_aggregate", "age",
]
TARGET = "strength_mpa"
DEFAULT_MODEL = "Случайный лес"
MODEL_IDS = {
    DEFAULT_MODEL: "random_forest",
    "Линейная регрессия": "linear_regression",
    "Дерево решений": "decision_tree",
    "Нейросеть": "neural_network",
    "Средний прогноз": "mean_baseline",
}
LABELS = dict(zip(FEATURES + [TARGET], [
    "Цемент", "Доменный шлак", "Зола-унос", "Вода", "Суперпластификатор",
    "Крупный заполнитель", "Мелкий заполнитель", "Возраст", "Прочность",
]))
UNITS = {name: "кг/м^3" for name in FEATURES[:-1]}
UNITS.update(age="дни", strength_mpa="МПа")


def load_data():
    """Читает данные и удаляет полные дубликаты"""
    data = pd.read_csv(DATA_FILE)
    columns = FEATURES + [TARGET]
    if not set(columns).issubset(data.columns):
        raise ValueError("В CSV не хватает столбцов с составом, возрастом или прочностью")
    data = data[columns].apply(pd.to_numeric)
    if data.empty or not data.map(isfinite).all().all():
        raise ValueError("CSV должен содержать конечные числовые значения во всех столбцах")
    return data.drop_duplicates().reset_index(drop=True)


def make_model(name):
    models = {
        DEFAULT_MODEL: RandomForestRegressor(n_estimators=150, min_samples_leaf=2, random_state=42),
        "Линейная регрессия": LinearRegression(),
        "Дерево решений": DecisionTreeRegressor(max_depth=7, min_samples_leaf=4, random_state=42),
        "Нейросеть": make_pipeline(StandardScaler(), MLPRegressor(
            hidden_layer_sizes=(32, 16), learning_rate_init=0.005,
            tol=0.01, max_iter=2500, random_state=42,
        )),
        "Средний прогноз": DummyRegressor(strategy="mean"),
    }
    return models[name]


def train_model(data=None, name=DEFAULT_MODEL):
    """Обучает выбранную модель на данных"""
    if data is None:
        data = load_data()

    model = make_model(name)
    model.fit(data[FEATURES], data[TARGET])
    return model


def validate_recipe(recipe):
    values = {}
    for name in FEATURES:
        if name not in recipe:
            raise ValueError(f"Нет значения для поля «{name}»")

        try:
            number = float(recipe[name])
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"В поле «{name}» должно быть число") from None

        if not isfinite(number) or number < 0:
            raise ValueError(f"В поле «{name}» нужно указать конечное число от нуля")
        values[name] = number

    age = values["age"]
    if age < 1 or not age.is_integer():
        raise ValueError("Возраст бетона должен быть целым числом от 1 дня")

    return values


def predict_strength(model, recipe):
    """Принимает словарь с дозировками и возрастом и возвращает прогноз в МПа"""
    values = validate_recipe(recipe)
    # Передаём значения модели в том же порядке, что при обучении
    row = pd.DataFrame([values], columns=FEATURES)
    return float(model.predict(row)[0])
