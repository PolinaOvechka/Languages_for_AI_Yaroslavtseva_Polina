import unittest

from bot import EXAMPLE, answer, handle_update
from concrete_model import train_model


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

    def test_telegram_update(self):
        update = {"message": {"chat": {"id": 123}, "text": EXAMPLE}}
        response = handle_update(update, self.get_model)
        self.assertEqual(response["method"], "sendMessage")
        self.assertEqual(response["chat_id"], 123)
        self.assertIn("МПа", response["text"])
        self.assertIsNone(handle_update({"message": {"chat": {"id": 123}}}, self.get_model))


if __name__ == "__main__":
    unittest.main()
