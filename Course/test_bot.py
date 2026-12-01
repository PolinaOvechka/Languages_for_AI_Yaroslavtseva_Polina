import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace

import pandas as pd

from bot import EXAMPLE, answer, filter_table, handle_update, parse_recipe, prediction_result
from concrete_model import DEFAULT_MODEL, FEATURES, load_data, train_model
from course_examples import EXAMPLES
from course_charts import CHARTS
from course_storage import CourseStorage
from telegram_bot import chart_image, forecast_image, send_json


class ConcreteBotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = train_model()

    def get_model(self):
        return self.model

    def test_commands(self):
        for command in ("/start", "/help@ConcreteBot"):
            self.assertIn("кг/м^3", answer(command, self.get_model))
        self.assertEqual(answer("/example", self.get_model), EXAMPLE)
        self.assertIn("неизвестна", answer("/unknown", self.get_model))

    def test_prediction_with_and_without_command(self):
        forecast = answer(EXAMPLE, self.get_model)
        self.assertRegex(forecast, r"^Прогноз прочности \d+,\d{2} МПа$")
        self.assertEqual(answer(f"/predict {EXAMPLE}", self.get_model), forecast)
        self.assertEqual(answer(EXAMPLE.replace("326", "326,0"), self.get_model), forecast)

    def test_number_of_values(self):
        for text in ("", "326 90", "/predict"):
            with self.subTest(text=text):
                self.assertIn("Введите", answer(text, self.get_model))

    def test_bad_values(self):
        for text in ("-10 90 75 182 6 1000 770 28", "326 90 75 182 6 1000 770 0",
                     "цемент 90 75 182 6 1000 770 28", "326 90 75 nan 6 1000 770 28",
                     "0 0 0 0 0 0 0 28"):
            with self.subTest(text=text):
                self.assertIn("Ошибка ввода", answer(text, self.get_model))

    def test_examples_are_ready_for_prediction(self):
        self.assertEqual(len(EXAMPLES), 3)
        for values in EXAMPLES.values():
            with self.subTest(values=values):
                self.assertEqual(len(values), len(FEATURES))
                recipe = parse_recipe(" ".join(str(value) for value in values))
                self.assertEqual(list(recipe), FEATURES)

    def test_prediction_shows_when_values_are_outside_model_data(self):
        recipe = parse_recipe(EXAMPLE)
        result = prediction_result(
            recipe,
            self.model,
            ranges={name: [0, 1] for name in FEATURES},
        )
        expected = {name for name, value in recipe.items() if value > 1}
        self.assertEqual(set(result["outside_ranges"]), expected)
        self.assertIn("Вне диапазона данных модели", result["text"])
        self.assertEqual(result["forecast"]["strength_mpa"], result["strength"])

    def test_table_search_ignores_letter_case(self):
        table = pd.DataFrame({"Компонент": ["Цемент", "Вода"], "Количество": [300, 180]})
        result = filter_table(table, "ЦЕМ")
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["Компонент"], "Цемент")

    def test_all_application_charts_can_be_sent_as_png(self):
        for title in CHARTS:
            with self.subTest(title=title):
                png = chart_image(title)
                self.assertTrue(png.startswith(b"\x89PNG"))

    def test_forecast_chart_can_be_sent_as_png(self):
        recipe = parse_recipe(EXAMPLE)
        png = forecast_image(self.model, recipe)
        self.assertTrue(png.startswith(b"\x89PNG"))

    def test_telegram_update(self):
        update = {"message": {"chat": {"id": 123}, "text": EXAMPLE}}
        response = handle_update(update, self.get_model)
        self.assertEqual(response["method"], "sendMessage")
        self.assertEqual(response["chat_id"], 123)
        self.assertIn("МПа", response["text"])
        self.assertIsNone(handle_update({"message": {"chat": {"id": 123}}}, self.get_model))


class TelegramExportTests(unittest.IsolatedAsyncioTestCase):
    async def test_bot_sends_full_json_report(self):
        class FakeMessage:
            report = None

            async def answer_document(self, document, caption=None):
                self.report = json.loads(
                    Path(document.path).read_text(encoding="utf-8")
                )

        with TemporaryDirectory() as folder:
            storage = CourseStorage(Path(folder))
            version = storage.train(DEFAULT_MODEL, load_data())
            state = {
                "model": DEFAULT_MODEL,
                "version": version["version"],
                "table": "Чистые данные",
                "forecast": None,
                "chart": CHARTS[0],
            }
            message = FakeMessage()
            user = SimpleNamespace(id=123, username="test_user")

            await send_json(message, user, storage, state)

        self.assertEqual(message.report["model"], DEFAULT_MODEL)
        self.assertIn("MAE, МПа", message.report["metrics"])
        self.assertIn(DEFAULT_MODEL, message.report["feature_importance_by_model"])
        self.assertEqual(message.report["chart"], CHARTS[0])
        self.assertGreater(len(message.report["analysis_table"]["rows"]), 0)


if __name__ == "__main__":
    unittest.main()
