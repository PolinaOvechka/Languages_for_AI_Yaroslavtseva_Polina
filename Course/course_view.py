from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QBoxLayout, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from concrete_model import FEATURES


THEME = Path(__file__).with_name("course_theme.qss")
ICONS = Path(__file__).with_name("course_icons").as_posix()


def label(text, style=""):
    widget = QLabel(text)
    if style:
        widget.setObjectName(style)
    return widget


def button(text, style="secondary"):
    widget = QPushButton(text)
    widget.setProperty("variant", style)
    return widget


def clear_layout(layout):
    while layout.count():
        layout.takeAt(0)


class ChartImage(QLabel):
    def __init__(self):
        super().__init__()
        self.source_pixmap = QPixmap()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(480, 340)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setWordWrap(True)

    def set_image(self, path):
        image = QPixmap(str(path))
        if image.isNull():
            self.set_message("График не найден. Запусти ячейки с графиками в ноутбуке")
            return False
        self.source_pixmap = image
        self.setText("")
        self.setToolTip(Path(path).name)
        self.update_image_size()
        return True

    def set_message(self, text):
        self.source_pixmap = QPixmap()
        self.clear()
        self.setText(text)
        self.setToolTip("")

    def update_image_size(self):
        if self.source_pixmap.isNull() or self.width() < 1 or self.height() < 1:
            return
        scaled = self.source_pixmap.scaled(
            self.contentsRect().size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_image_size()


def card(name="card", padding=18):
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(padding, padding, padding, padding)
    layout.setSpacing(10)
    return frame, layout


def metric_cards(layout, captions):
    row = QHBoxLayout()
    row.setSpacing(12)
    values = []
    for caption in captions:
        frame, content = card("metricCard", 13)
        content.setSpacing(2)
        value = label("-", "metricValue")
        content.addWidget(label(caption, "muted"))
        content.addWidget(value)
        row.addWidget(frame, 1)
        values.append(value)
    layout.addLayout(row)
    return values


class ForecastColumns(QWidget):
    def __init__(self, recipe, result):
        super().__init__()
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(16)
        self.columns.addWidget(recipe, 5, Qt.AlignmentFlag.AlignTop)
        self.columns.addWidget(result, 4)

    def resizeEvent(self, event):
        direction = (
            QBoxLayout.Direction.LeftToRight if event.size().width() >= 840
            else QBoxLayout.Direction.TopToBottom
        )
        if self.columns.direction() != direction:
            self.columns.setDirection(direction)
        super().resizeEvent(event)


class CourseView:
    def __init__(self, window, form):
        window.setObjectName("workspace")
        window.resize(1150, 690)
        window.setMinimumSize(580, 460)
        window.setStyleSheet(THEME.read_text(encoding="utf-8").replace("@icons", ICONS))
        form.setObjectName("forecastForm")

        self.header(window)
        self.forecast(window, form)
        self.data(window)
        self.charts(window)
        self.models(window)
        window.tab_5.layout().setContentsMargins(0, 8, 0, 0)
        window.textBrowser.document().setDocumentMargin(24)

    @staticmethod
    def header(window):
        root = window.layout()
        clear_layout(root)
        root.setContentsMargins(26, 20, 26, 18)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(label(window.windowTitle(), "appTitle"), 1)
        header.addWidget(label("Модель", "muted"))
        window.comboBox.setMinimumContentsLength(14)
        window.comboBox.setAccessibleName("Модель для расчёта")
        header.addWidget(window.comboBox)
        window.pushButton.setText("Сохранить JSON")
        window.pushButton.setProperty("variant", "secondary")
        header.addWidget(window.pushButton)
        root.addLayout(header)
        root.addWidget(window.tabWidget, 1)

    def forecast(self, window, form):
        window.tab.layout().setContentsMargins(0, 8, 0, 0)
        page = form.layout()
        clear_layout(page)
        page.setContentsMargins(0, 0, 0, 0)

        recipe, recipe_layout = card()
        recipe_layout.setSpacing(14)
        recipe_layout.addWidget(label("Состав смеси", "sectionTitle"))
        input_grid = QGridLayout()
        input_grid.setContentsMargins(0, 0, 0, 0)
        input_grid.setHorizontalSpacing(14)
        input_grid.setVerticalSpacing(12)
        input_grid.setColumnStretch(0, 1)
        input_grid.setColumnStretch(1, 1)
        for index, name in enumerate(FEATURES):
            field = getattr(form, name)
            field_label = getattr(form, name + "Label")
            group = QVBoxLayout()
            group.setSpacing(4)
            group.addWidget(field_label)
            group.addWidget(field)
            input_grid.addLayout(group, index // 2, index % 2)
        form.headingLabel.hide()
        form.formCard.hide()
        form.label.hide()
        recipe_layout.addLayout(input_grid)

        self.example_box = QComboBox()
        self.example_box.setAccessibleName("Тестовый пример состава")
        self.example_box.setToolTip("Выберите один из трёх составов из очищенных данных")
        self.example_box.setMinimumContentsLength(14)
        self.example_button = button("Заполнить пример")
        self.reset_button = button("Сбросить", "quiet")
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.example_box, 1)
        actions.addWidget(self.example_button)
        actions.addWidget(self.reset_button)
        actions.addStretch()
        recipe_layout.addLayout(actions)
        form.calculateButton.setProperty("variant", "primary")
        recipe_layout.addWidget(form.calculateButton)
        recipe_layout.addWidget(label("Наведите на поле, чтобы увидеть диапазон значений", "muted"))

        result, result_layout = card("resultCard")
        result_layout.addWidget(label("Прогноз прочности", "sectionTitle"))
        value_row = QHBoxLayout()
        value_row.setSpacing(8)
        output = form.predictionOutput
        output.setAlignment(Qt.AlignmentFlag.AlignLeft)
        output.setAccessibleName("Прогноз прочности в МПа")
        value_row.addWidget(output)
        value_row.addWidget(label("МПа", "resultUnit"), alignment=Qt.AlignmentFlag.AlignBottom)
        value_row.addStretch()
        result_layout.addLayout(value_row)
        self.forecast_feedback = label("", "forecastFeedback")
        self.forecast_feedback.setWordWrap(True)
        self.forecast_feedback.setMinimumHeight(34)
        result_layout.addWidget(self.forecast_feedback)

        separator = QFrame()
        separator.setObjectName("divider")
        separator.setFixedHeight(1)
        result_layout.addWidget(separator)
        result_layout.addWidget(label("Прогноз для смеси по возрасту", "cardTitle"))
        self.forecast_figure = Figure(figsize=(4, 2.5), layout="constrained")
        self.forecast_canvas = FigureCanvasQTAgg(self.forecast_figure)
        self.forecast_canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.forecast_canvas.setMinimumHeight(180)
        result_layout.addWidget(self.forecast_canvas, 1)

        self.model_hint = label("", "muted")
        self.model_hint.setWordWrap(True)
        result_layout.addWidget(self.model_hint)
        self.forecast_columns = ForecastColumns(recipe, result)
        page.addWidget(self.forecast_columns)

        def resize_output(text):
            output.setFixedWidth(max(34, output.fontMetrics().horizontalAdvance(text or "-") + 12))

        output.ensurePolished()
        output.textChanged.connect(resize_output)
        resize_output(output.text())

    def data(self, window):
        layout = window.tab_2.layout()
        clear_layout(layout)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)
        self.data_values = metric_cards(layout, ["Образцы", "Средняя прочность", "Возраст в данных"])

        frame, content = card()
        tools = QHBoxLayout()
        tools.setSpacing(10)
        window.comboBox_2.setAccessibleName("Таблица анализа")
        tools.addWidget(window.comboBox_2, 2)
        self.table_search = QLineEdit()
        self.table_search.setPlaceholderText("Поиск по таблице")
        self.table_search.setClearButtonEnabled(True)
        tools.addWidget(self.table_search, 1)
        content.addLayout(tools)
        content.addWidget(window.tableView, 1)
        self.table_count = label("", "muted")
        content.addWidget(self.table_count)
        layout.addWidget(frame, 1)

    def charts(self, window):
        layout = window.tab_3.layout()
        clear_layout(layout)
        layout.setContentsMargins(0, 8, 0, 0)
        frame, content = card()
        tools = QHBoxLayout()
        tools.setSpacing(10)
        window.comboBox_3.setAccessibleName("Вид графика")
        tools.addWidget(window.comboBox_3, 1)
        self.save_chart_button = button("Сохранить PNG")
        self.save_all_charts_button = button("Выгрузить все графики", "quiet")
        self.save_chart_button.setEnabled(False)
        self.save_all_charts_button.setEnabled(False)
        tools.addWidget(self.save_chart_button)
        tools.addWidget(self.save_all_charts_button)
        content.addLayout(tools)

        self.chart_image = ChartImage()
        window.scrollArea_2.setWidgetResizable(True)
        window.scrollArea_2.setWidget(self.chart_image)
        content.addWidget(window.scrollArea_2, 1)
        self.chart_note = label("", "muted")
        self.chart_note.setWordWrap(True)
        content.addWidget(self.chart_note)
        layout.addWidget(frame, 1)

    def models(self, window):
        layout = window.tab_4.layout()
        clear_layout(layout)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)
        self.model_values = metric_cards(layout, ["MAE, МПа", "RMSE, МПа", "R^2"])
        frame, content = card()
        content.addWidget(label("История версий", "sectionTitle"))
        tools = QHBoxLayout()
        tools.setSpacing(10)
        window.comboBox_4.setAccessibleName("Версия модели")
        window.pushButton_2.setProperty("variant", "primary")
        tools.addWidget(window.comboBox_4, 1)
        tools.addWidget(window.pushButton_2)
        content.addLayout(tools)
        content.addWidget(window.tableView_2, 1)
        layout.addWidget(frame, 1)

    def feedback(self, text, state="normal", details=""):
        widget = self.forecast_feedback
        widget.setText(text)
        widget.setToolTip(details)
        widget.setProperty("state", state)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
