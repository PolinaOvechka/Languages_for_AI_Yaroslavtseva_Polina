import sys
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSortFilterProxyModel, Qt, QThread, Signal, Slot
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import QApplication, QBoxLayout, QFileDialog, QMessageBox

from concrete_analysis import METRIC_TITLES, data_tables, draw_forecast_chart
from concrete_model import DEFAULT_MODEL, FEATURES, LABELS, MODEL_IDS, TARGET, load_data, predict_strength
from course_examples import EXAMPLES
from course_charts import CHARTS, CHART_FILES, CHART_NOTES, chart_path
from course_storage import CourseStorage, export_analysis, forecast_details, load_version
from course_view import CourseView


ROOT = Path(__file__).resolve().parent
HELP = """# Как пользоваться приложением

**Модель** выбирается в верхнем списке, после выбора загружается последняя сохранённая версия

## Прогноз

Введите состав вручную или выберите один из трёх примеров из очищенных данных

После расчёта появится результат в МПа и график оценок прочности того же состава в разные дни, оранжевая точка отмечает выбранный возраст

Наведите мышь на поле, чтобы увидеть диапазон значений в данных модели

## Данные

Выберите исходные очищенные данные, статистику или сводную таблицу

Поиск показывает строки, где встречается введённый текст, единицы измерения указаны в заголовках

## Графики

Здесь показаны PNG графики, сохранённые из ноутбука `concrete_strength_variant19.ipynb`

Кнопки сохраняют выбранную картинку или весь набор PNG

## Модели

Выберите сохранённую версию или нажмите «Переобучить выбранную модель», чтобы перечитать CSV и создать новую версию

Метрики над таблицей относятся к выбранной версии

## Экспорт и журнал

Кнопка «Сохранить JSON» сохраняет выбранную модель, метрики, важность признаков всех моделей, прогнозы на тесте, таблицу и последний расчёт для смеси

**Журнал** записывает в SQLite переключения разделов, моделей, версий, таблиц и графиков, изменение полей, расчёты, обучение и экспорт

Файл лежит в папке `.course_runtime` и называется `actions.sqlite3`
"""


class TableModel(QAbstractTableModel):
    def __init__(self, table, parent):
        super().__init__(parent)
        self.table = table

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.table)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.table.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if pd.api.types.is_numeric_dtype(self.table.dtypes.iloc[index.column()]):
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return None
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        value = self.table.iat[index.row(), index.column()]
        if pd.isna(value):
            return "-"
        if isinstance(value, float):
            return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", ",")
        return str(value)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return str(self.table.columns[section])
        return str(section + 1)


class TrainingThread(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, names, storage, parent):
        super().__init__(parent)
        self.names = names
        self.storage = storage

    def run(self):
        try:
            data = load_data()
            for name in self.names:
                version = self.storage.train(name, data)
                self.storage.log("training_saved", model=name, version=version["version"])
        except Exception as error:
            self.failed.emit(str(error))
        else:
            self.succeeded.emit(data)


class CourseWindow(QObject):
    def __init__(self, storage=None):
        super().__init__()
        self.storage = CourseStorage() if storage is None else storage
        self.data = load_data()
        self.tables = data_tables(self.data)
        self.version = None
        self.forecast = None
        self.worker = None
        self.ranges = {}

        # Обе формы сохранены в Qt Designer
        loader = QUiLoader()
        self.window = loader.load(str(ROOT / "course_window.ui"))
        self.form = loader.load(str(ROOT / "concrete_window.ui"))
        self.window.scrollArea.setWidget(self.form)
        self.fields = {name: getattr(self.form, name) for name in FEATURES}
        self.output = self.form.predictionOutput
        self.locale = self.form.locale()

        self.tabs = self.window.tabWidget
        self.model_box = self.window.comboBox
        self.table_box = self.window.comboBox_2
        self.chart_box = self.window.comboBox_3
        self.version_box = self.window.comboBox_4
        self.train_button = self.window.pushButton_2
        self.export_button = self.window.pushButton
        self.train_text = self.train_button.text()
        self.window.textBrowser.setMarkdown(HELP)

        self.view = CourseView(self.window, self.form)
        self.latest_versions = {}
        for title, values in EXAMPLES.items():
            self.view.example_box.addItem(title, values)
        draw_forecast_chart(self.view.forecast_figure)
        self.output.setPlaceholderText("-")

        self.model_box.addItems(list(MODEL_IDS))
        self.model_box.setToolTip("Выбранная модель для прогноза и анализа")
        self.model_box.setCurrentText(DEFAULT_MODEL)
        self.table_box.addItems(list(self.tables))
        self.chart_box.addItems(CHARTS)
        self.chart_box.setCurrentText(CHARTS[5])
        self.model_box.currentTextChanged.connect(self.change_model)
        self.version_box.currentIndexChanged.connect(self.change_version)
        self.tabs.currentChanged.connect(self.change_tab)
        self.table_box.currentTextChanged.connect(self.change_table)
        self.chart_box.currentTextChanged.connect(self.change_chart)
        self.window.tableView.clicked.connect(self.data_row_clicked)
        self.window.tableView_2.clicked.connect(self.version_row_clicked)
        self.train_button.clicked.connect(self.retrain)
        self.export_button.clicked.connect(self.save_report)
        self.form.calculateButton.clicked.connect(self.calculate)
        self.view.example_button.clicked.connect(self.fill_example)
        self.view.reset_button.clicked.connect(self.reset_recipe)
        self.view.table_search.textChanged.connect(self.filter_table)
        self.view.table_search.editingFinished.connect(self.log_search)
        self.view.save_chart_button.clicked.connect(self.save_chart)
        self.view.save_all_charts_button.clicked.connect(self.save_all_charts)
        for name, field in self.fields.items():
            field.valueChanged.connect(self.clear_forecast)
            field.editingFinished.connect(lambda name=name: self.log_input(name))
        self.last_input = self.recipe()

        self.log("open")
        self.refresh_versions()
        self.refresh_data()

    def start_missing_models(self):
        missing = [name for name in MODEL_IDS if not self.storage.versions(name)]
        if missing:
            self.start_training(missing)

    def log(self, action, **details):
        self.storage.log(action, **details)

    def recipe(self):
        return {name: field.value() for name, field in self.fields.items()}

    def log_input(self, name):
        value = self.fields[name].value()
        if self.last_input[name] != value:
            self.last_input[name] = value
            self.log("input_changed", field=name, value=value)

    @Slot()
    def clear_forecast(self):
        had_forecast = self.forecast is not None
        self.forecast = None
        self.output.clear()
        self.view.feedback("Введите состав или заполните пример")
        if had_forecast:
            draw_forecast_chart(self.view.forecast_figure)
            self.view.forecast_canvas.draw_idle()

    @Slot()
    def fill_example(self):
        values = self.view.example_box.currentData()
        if values is None:
            return
        for name, value in zip(FEATURES, values):
            self.fields[name].setValue(value)
        self.last_input = self.recipe()
        self.log("example_filled", example=self.view.example_box.currentText())

    @Slot()
    def reset_recipe(self):
        for name, field in self.fields.items():
            field.setValue(28 if name == "age" else 0)
        self.last_input = self.recipe()
        self.log("recipe_reset")

    @Slot(int)
    def change_tab(self, index):
        self.log("tab_selected", section=self.tabs.tabText(index))
        self.refresh_chart()

    @Slot(str)
    def change_table(self, title):
        self.log("table_selected", table=title)
        self.refresh_data()

    def refresh_data(self):
        low, high = map(int, (self.data["age"].min(), self.data["age"].max()))
        summary = [
            self.locale.toString(len(self.data)),
            f"{self.locale.toString(self.data[TARGET].mean(), 'f', 1)} МПа",
            f"{low} дн" if low == high else f"{low}-{high} дн",
        ]
        for field, value in zip(self.view.data_values, summary):
            field.setText(value)

        view = self.window.tableView
        table = self.tables[self.table_box.currentText()]
        proxy = QSortFilterProxyModel(view)
        proxy.setSourceModel(TableModel(table, proxy))
        proxy.setFilterKeyColumn(-1)
        proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.show_table(view, proxy)
        self.filter_table(self.view.table_search.text())

    @Slot(str)
    def filter_table(self, text):
        model = self.window.tableView.model()
        model.setFilterFixedString(text.strip())
        visible = self.locale.toString(model.rowCount())
        total = self.locale.toString(model.sourceModel().rowCount())
        self.view.table_count.setText(f"Строк в таблице  {visible} из {total}")

    @Slot()
    def log_search(self):
        text = self.view.table_search.text().strip()
        self.log("table_search", table=self.table_box.currentText(), query=text)

    @Slot(str)
    def change_chart(self, title):
        self.log("chart_selected", chart=title)
        self.refresh_chart()

    @Slot(QModelIndex)
    def data_row_clicked(self, index):
        self.log("data_cell_selected", table=self.table_box.currentText(),
                 row=index.row() + 1, column=index.column() + 1)

    @Slot(QModelIndex)
    def version_row_clicked(self, index):
        self.log("version_table_selected", model=self.model_box.currentText(),
                 row=index.row() + 1, column=index.column() + 1)

    def refresh_chart(self):
        if self.tabs.currentWidget() == self.window.tab_3:
            title = self.chart_box.currentText()
            image_exists = self.view.chart_image.set_image(chart_path(title))
            self.view.chart_note.setText(CHART_NOTES[title])
            self.view.save_chart_button.setEnabled(image_exists)
            self.view.save_all_charts_button.setEnabled(
                all(chart_path(name).is_file() for name in CHARTS)
            )

    @staticmethod
    def show_table(view, model):
        previous = view.model()
        view.setModel(model)
        view.setAlternatingRowColors(True)
        view.resizeColumnsToContents()
        if previous is not None:
            previous.deleteLater()

    @Slot(str)
    def change_model(self, name):
        self.log("model_selected", model=name)
        self.refresh_versions()

    def refresh_versions(self):
        self.latest_versions = {}
        for model_name in MODEL_IDS:
            paths = self.storage.versions(model_name)
            if paths:
                try:
                    self.latest_versions[model_name] = load_version(paths[0])
                except Exception as error:
                    self.log("version_load_failed", file=paths[0].name, error=str(error))
        name = self.model_box.currentText()
        paths = self.storage.versions(name)
        versions = []
        self.version_box.blockSignals(True)
        self.version_box.clear()
        for path in paths:
            try:
                version = load_version(path)
            except Exception as error:
                self.log("version_load_failed", file=path.name, error=str(error))
                continue
            date = datetime.fromisoformat(version["trained_at"]).strftime("%d.%m.%Y %H:%M:%S.%f")[:-3]
            self.version_box.addItem(f"Версия от {date}", version)
            versions.append({
                "Модель": name,
                "Дата и время": date,
                "Образцы в тесте": version["test_rows"],
                **{METRIC_TITLES[key]: value for key, value in version["metrics"].items()},
            })
        if not versions:
            self.version_box.addItem("Сохранённых версий пока нет")
        self.version_box.blockSignals(False)
        headers = ["Модель", "Дата и время", "Образцы в тесте", *METRIC_TITLES.values()]
        table = pd.DataFrame(versions, columns=headers)
        self.show_table(self.window.tableView_2, TableModel(table, self.window.tableView_2))
        self.apply_version()

    @Slot(int)
    def change_version(self, index):
        version = self.version_box.itemData(index)
        if version:
            self.log("version_selected", model=version["name"], version=version["version"])
        self.apply_version()

    def apply_version(self):
        self.version = self.version_box.currentData()
        self.clear_forecast()
        self.ranges = self.version["ranges"] if self.version is not None else {}
        for name, field in self.fields.items():
            hint = ""
            if name in self.ranges:
                low, high = self.ranges[name]
                decimals = 0 if name == "age" else 2
                low_text = self.locale.toString(low, "f", decimals)
                high_text = self.locale.toString(high, "f", decimals)
                unit = " дн" if name == "age" else field.suffix()
                hint = f"{LABELS[name]}, от {low_text} до {high_text}{unit} в данных модели"
            field.setToolTip(hint)
            field.lineEdit().setToolTip(hint)
            getattr(self.form, name + "Label").setToolTip(hint)
        if self.version is None:
            self.view.model_hint.setText("Модель ещё не обучена")
        else:
            mae = self.locale.toString(self.version["metrics"]["mae"], "f", 2)
            self.view.model_hint.setText(f"Средняя ошибка модели на тесте  {mae} МПа")
        metrics = self.version["metrics"] if self.version else {}
        for metric, field in zip(["mae", "rmse", "r2"], self.view.model_values):
            value = self.locale.toString(metrics[metric], "f", 3 if metric == "r2" else 2) if metrics else "-"
            field.setText(value)
        self.set_training_state()
        self.refresh_chart()

    @Slot()
    def calculate(self):
        if self.version is None:
            return
        recipe = self.recipe()
        try:
            if not any(recipe[name] for name in FEATURES[:-1]):
                raise ValueError("Введите дозировки компонентов смеси")
            strength = predict_strength(self.version["model"], recipe)
        except ValueError as error:
            self.clear_forecast()
            self.log("prediction_failed", error=str(error))
            self.view.feedback(str(error), "error")
            return
        self.output.setText(self.locale.toString(strength, "f", 2))
        self.forecast = forecast_details(recipe, strength)
        outside = [name for name, (low, high) in self.ranges.items()
                   if not low <= recipe[name] <= high]
        self.log("prediction", version=self.version["version"], outside_ranges=bool(outside), **self.forecast)
        draw_forecast_chart(self.view.forecast_figure, self.version["model"], recipe)
        self.view.forecast_canvas.draw_idle()
        if outside:
            labels = ", ".join(LABELS[name].lower() for name in outside)
            details = "\n".join(self.fields[name].toolTip() for name in outside)
            self.view.feedback(f"Вне диапазона данных  ·  {labels}", "warning", details)
        else:
            self.view.feedback(f"Отмечен выбранный возраст  {recipe['age']} дн")
        if self.view.forecast_columns.layout().direction() == QBoxLayout.Direction.TopToBottom:
            self.window.scrollArea.ensureWidgetVisible(self.output, 0, 40)

    @Slot()
    def retrain(self):
        self.start_training([self.model_box.currentText()])

    def start_training(self, names):
        if self.worker is not None:
            return
        self.log("training_started", models=names)
        self.worker = TrainingThread(names, self.storage, self)
        self.worker.succeeded.connect(self.training_completed)
        self.worker.failed.connect(self.training_failed)
        self.worker.finished.connect(self.training_finished)
        self.set_training_state()
        self.worker.start()

    def set_training_state(self):
        busy = self.worker is not None
        self.train_button.setEnabled(not busy)
        self.train_button.setText("Модель обучается…" if busy else self.train_text)
        self.model_box.setEnabled(not busy)
        self.version_box.setEnabled(not busy and self.version is not None)
        self.form.calculateButton.setEnabled(not busy and self.version is not None)
        self.export_button.setEnabled(not busy and self.version is not None)
        self.output.setPlaceholderText("-")
        if busy:
            self.view.feedback("Модель обучается…")
        elif self.version is None:
            self.view.feedback("Обучите модель в разделе «Модели»")

    @Slot(object)
    def training_completed(self, data):
        self.data = data
        self.tables = data_tables(data)
        self.refresh_data()

    @Slot(str)
    def training_failed(self, error):
        self.log("training_failed", error=error)
        QMessageBox.warning(self.window, "Ошибка обучения", error)

    @Slot()
    def training_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.refresh_versions()

    @Slot()
    def save_report(self):
        path, _ = QFileDialog.getSaveFileName(
            self.window, "Сохранить анализ", "анализ_бетона.json", "JSON (*.json)"
        )
        if not path:
            self.log("export_cancelled")
            return
        if Path(path).suffix.lower() != ".json":
            path += ".json"
        title = self.table_box.currentText()
        try:
            export_analysis(path, self.version, title, self.tables[title], self.forecast,
                            self.chart_box.currentText(), self.latest_versions)
        except (OSError, ValueError) as error:
            self.log("export_failed", error=str(error))
            QMessageBox.warning(self.window, "Ошибка сохранения", str(error))
        else:
            self.log("export_saved", file=Path(path).name, version=self.version["version"], table=title)
            QMessageBox.information(self.window, "Анализ сохранён", str(path))

    @Slot()
    def save_chart(self):
        path, _ = QFileDialog.getSaveFileName(
            self.window, "Сохранить график", "график_бетона.png", "PNG (*.png)"
        )
        if not path:
            self.log("chart_export_cancelled")
            return
        if Path(path).suffix.lower() != ".png":
            path += ".png"
        title = self.chart_box.currentText()
        try:
            shutil.copyfile(chart_path(title), path)
        except (OSError, ValueError) as error:
            self.log("chart_export_failed", chart=title, error=str(error))
            QMessageBox.warning(self.window, "Ошибка сохранения графика", str(error))
        else:
            self.log("chart_export_saved", chart=title, file=Path(path).name)
            QMessageBox.information(self.window, "График сохранён", str(path))

    @Slot()
    def save_all_charts(self):
        folder = QFileDialog.getExistingDirectory(self.window, "Выберите папку для графиков")
        if not folder:
            self.log("charts_export_cancelled")
            return

        saved = []
        try:
            for title in CHARTS:
                source = chart_path(title)
                if not source.is_file():
                    raise FileNotFoundError(
                        "Не найдены PNG графики. Запусти ячейки с графиками в ноутбуке"
                    )
                path = Path(folder) / CHART_FILES[title]
                shutil.copyfile(source, path)
                saved.append(path.name)
                self.log("chart_export_saved", chart=title, file=path.name)
        except (OSError, ValueError) as error:
            self.log("charts_export_failed", chart=title, error=str(error))
            QMessageBox.warning(
                self.window, "Ошибка сохранения графиков",
                f"Сохранено файлов: {len(saved)}\nОшибка: {error}",
            )
            return

        self.log("charts_export_saved", folder=str(folder), count=len(saved))
        QMessageBox.information(
            self.window, "Графики сохранены",
            f"Сохранено файлов: {len(saved)}\nПапка: {folder}",
        )

    def close(self):
        if self.worker is not None:
            self.worker.wait()
        self.log("close")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    try:
        course = CourseWindow()
    except (OSError, RuntimeError, ValueError) as error:
        QMessageBox.critical(None, "Ошибка запуска", str(error))
        return 1
    course.window.show()
    course.start_missing_models()
    try:
        return app.exec()
    finally:
        course.close()


if __name__ == "__main__":
    sys.exit(main())
