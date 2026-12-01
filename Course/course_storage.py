import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import joblib

from concrete_analysis import METRIC_TITLES, evaluate_model
from concrete_model import LABELS, MODEL_IDS, UNITS


RUNTIME = Path(__file__).with_name(".course_runtime")


class CourseStorage:
    def __init__(self, path=RUNTIME):
        self.path = Path(path)
        self.models = self.path / "models"
        self.models.mkdir(parents=True, exist_ok=True)

    def log(self, action, **details):
        try:
            with closing(sqlite3.connect(self.path / "actions.sqlite3")) as connection, connection:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS actions "
                    "(id INTEGER PRIMARY KEY, created_at TEXT, action TEXT, details TEXT)"
                )
                connection.execute(
                    "INSERT INTO actions (created_at, action, details) VALUES (?, ?, ?)",
                    (datetime.now().astimezone().isoformat(timespec="seconds"),
                     action, json.dumps(details, ensure_ascii=False)),
                )
        except sqlite3.Error as error:
            print(f"Не удалось записать действие {action}: {error}", file=sys.stderr)

    def versions(self, name):
        return sorted(self.models.glob(f"{MODEL_IDS[name]}_*.joblib"), reverse=True)

    def train(self, name, data):
        version = evaluate_model(name, data)
        now = datetime.now().astimezone()
        file_name = f"{MODEL_IDS[name]}_{now:%Y%m%d_%H%M%S_%f}"
        version.update(name=name, version=file_name, trained_at=now.isoformat(timespec="microseconds"))
        with NamedTemporaryFile(dir=self.models, delete=False) as file:
            temporary = Path(file.name)
        try:
            joblib.dump(version, temporary, compress=3)
            os.replace(temporary, self.models / f"{file_name}.joblib")
        finally:
            temporary.unlink(missing_ok=True)
        return version


def load_version(path):
    return joblib.load(path)


def export_analysis(path, version, table_name, table, forecast, chart_name=None, model_versions=None):
    report = {
        "model": version["name"],
        "version": version["version"],
        "trained_at": version["trained_at"],
        "dataset_rows": version["rows"],
        "train_rows": version["train_rows"],
        "test_rows": version["test_rows"],
        "metrics": {METRIC_TITLES[key]: value for key, value in version["metrics"].items()},
        "feature_importance": {
            "method": "Перемешивание значений признака на тестовой выборке",
            "unit": "МПа",
            "scores": {LABELS[key]: value for key, value in version["importance"].items()},
        },
        "feature_importance_by_model": {
            name: {
                "version": model_version["version"],
                "method": "Перемешивание значений признака на тестовой выборке",
                "unit": "МПа",
                "scores": {LABELS[key]: value for key, value in model_version["importance"].items()},
            }
            for name, model_version in (model_versions or {version["name"]: version}).items()
        },
        "test_predictions": [
            {"Измерено, МПа": measured, "Прогноз, МПа": predicted}
            for measured, predicted in zip(version["measured_mpa"], version["predicted_mpa"])
        ],
        "analysis_table": {
            "name": table_name,
            "columns": list(table.columns),
            "rows": json.loads(table.to_json(orient="records", force_ascii=False)),
        },
        "chart": chart_name,
        "forecast": forecast,
    }
    path = Path(path)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def forecast_details(recipe, strength):
    return {
        "strength_mpa": strength,
        "recipe": {key: {"value": value, "unit": UNITS[key]} for key, value in recipe.items()},
    }
