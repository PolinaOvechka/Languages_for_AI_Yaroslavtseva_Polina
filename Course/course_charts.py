"""Готовые графики, которые сохраняет ноутбук анализа"""

from pathlib import Path


CHART_FOLDER = Path(__file__).with_name("analysis_charts")
CHART_FILES = {
    "Корреляции признаков с прочностью": "01_correlations.png",
    "Средняя прочность по возрасту": "02_strength_by_age.png",
    "Средняя прочность по цементу": "03_strength_by_cement.png",
    "Связь состава, возраста и прочности": "04_recipe_scatter.png",
    "Измеренная и прогнозная прочность": "05_model_predictions.png",
    "Важность признаков по моделям": "06_feature_importance_app.png",
}
CHARTS = list(CHART_FILES)
CHART_NOTES = {
    CHARTS[0]: "График показывает направление и силу линейной связи признаков с прочностью",
    CHARTS[1]: "Точки показывают среднюю измеренную прочность для образцов каждого возраста",
    CHARTS[2]: "Точки показывают среднюю измеренную прочность для разных дозировок цемента",
    CHARTS[3]: "Каждая точка показывает один образец из очищенных данных",
    CHARTS[4]: "Точки сравнивают измеренную прочность и прогноз четырёх обучаемых моделей",
    CHARTS[5]: "Столбцы показывают рост MAE после перемешивания каждого признака для четырёх моделей приложения",
}


def chart_path(title):
    return CHART_FOLDER / CHART_FILES[title]


def chart_bytes(title):
    path = chart_path(title)
    if not path.is_file():
        raise FileNotFoundError(
            "Не найдены PNG графики анализа. Открой ноутбук "
            "concrete_strength_variant19.ipynb и запусти ячейки с графиками"
        )
    image = path.read_bytes()
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Файл {path.name} не является PNG графиком")
    return image
