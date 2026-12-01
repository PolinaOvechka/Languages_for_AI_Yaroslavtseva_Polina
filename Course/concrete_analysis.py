import pandas as pd
from matplotlib import colormaps
from sklearn.inspection import permutation_importance
from sklearn.metrics import (
    mean_absolute_error,
    mean_absolute_percentage_error,
    mean_squared_error,
    r2_score,
    root_mean_squared_error,
)
from sklearn.model_selection import GroupShuffleSplit

from concrete_model import FEATURES, LABELS, TARGET, UNITS, make_model, predict_strength, train_model


COLUMN_TITLES = {name: f"{label}, {UNITS[name]}" for name, label in LABELS.items()}
METRIC_TITLES = {
    "mae": "MAE, МПа", "mse": "MSE, МПа^2", "rmse": "RMSE, МПа",
    "mape": "MAPE, %", "r2": "R^2",
}
MEAN_TITLE = "Средняя прочность, МПа"
COUNT_TITLE = "Количество, образцы"
AGE_GROUP = COLUMN_TITLES["age"]
CEMENT_GROUP = COLUMN_TITLES["cement"]
WATER_GROUP = COLUMN_TITLES["water"]
AGE_BINS = [0, 7, 28, 90, 365]
AGE_LABELS = ["1-7", "8-28", "29-90", "91-365"]
CEMENT_BINS = [0, 200, 300, 400, 600]
CEMENT_LABELS = ["до 200", "200-300", "300-400", "400-600"]
CHARTS = [
    "Средняя прочность по возрасту", "Средняя прочность по цементу",
    "Корреляции с прочностью", "Измеренная и прогнозная прочность",
    "Важность признаков", "Распределение прочности",
    "Карта прочности по возрасту и цементу", "Ошибки прогноза",
]
CHART_NOTES = dict(zip(CHARTS, [
    "Точка показывает среднюю измеренную прочность для образцов одного возраста",
    "Точка показывает среднюю измеренную прочность при одной дозировке цемента",
    "Знак показывает направление линейной связи, длина столбца показывает её силу",
    "Чем ближе точка к пунктирной линии, тем меньше ошибка на этом образце",
    "Столбцы сравнивают рост ошибки после перемешивания каждого признака у всех сохранённых моделей",
    "Высота столбца показывает число образцов в диапазоне, пунктир отмечает медиану",
    "Цвет показывает среднюю прочность в группе, пустая ячейка означает отсутствие образцов",
    "Точка выше нуля означает завышенный прогноз, ниже нуля означает заниженный",
]))
TEAL = "#107970"
INK = "#203d3b"
MUTED = "#496663"
AMBER = "#a9672e"


def importance_scores(model, X_test, y_test):
    scores = permutation_importance(
        model, X_test, y_test, scoring="neg_mean_absolute_error",
        n_repeats=5, random_state=42,
    )
    return dict(zip(FEATURES, scores.importances_mean.tolist()))


def evaluate_model(name, data):
    # Один состав может встречаться в нескольких возрастах
    groups = data.groupby(FEATURES[:-1]).ngroup()
    if groups.nunique() < 3:
        raise ValueError("Для обучения и проверки нужны хотя бы три разные рецептуры")
    splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42)
    train, test = next(splitter.split(data, groups=groups))
    X_train, X_test = data[FEATURES].iloc[train], data[FEATURES].iloc[test]
    y_train, y_test = data[TARGET].iloc[train], data[TARGET].iloc[test]
    if y_test.size < 2:
        raise ValueError("В тестовой выборке должно быть не меньше двух образцов")

    evaluator = make_model(name).fit(X_train, y_train)
    predicted = evaluator.predict(X_test)
    metrics = {
        "mae": mean_absolute_error(y_test, predicted),
        "mse": mean_squared_error(y_test, predicted),
        "rmse": root_mean_squared_error(y_test, predicted),
        "mape": mean_absolute_percentage_error(y_test, predicted) * 100,
        "r2": r2_score(y_test, predicted),
    }
    return {
        "metrics": {key: float(value) for key, value in metrics.items()},
        "importance": importance_scores(evaluator, X_test, y_test),
        "measured_mpa": y_test.tolist(),
        "predicted_mpa": predicted.tolist(),
        "train_rows": len(train),
        "test_rows": len(test),
        "rows": len(data),
        "ranges": {key: [float(data[key].min()), float(data[key].max())] for key in FEATURES},
        "model": train_model(data, name),
    }


def group_stat(data, column):
    return (
        data.groupby(column)[TARGET].agg(["mean", "size"])
        .rename(columns={"mean": MEAN_TITLE, "size": COUNT_TITLE})
        .rename_axis(COLUMN_TITLES[column]).reset_index()
    )


def data_tables(data):
    age = group_stat(data, "age")
    cement = group_stat(data, "cement")

    # Границы интервалов взяты из ноутбука
    grouped = data.assign(**{
        AGE_GROUP: pd.cut(data["age"], AGE_BINS, labels=AGE_LABELS),
        CEMENT_GROUP: pd.cut(data["cement"], CEMENT_BINS, labels=CEMENT_LABELS, right=False),
        WATER_GROUP: pd.cut(data["water"], [0, 160, 190, 220, 260], right=False,
                            labels=["до 160", "160-190", "190-220", "220-260"]),
    })
    dimensions = [AGE_GROUP, CEMENT_GROUP, WATER_GROUP]
    measures = {MEAN_TITLE: (TARGET, "mean"), COUNT_TITLE: (TARGET, "size")}
    cube = grouped.groupby(dimensions, observed=True).agg(**measures).reset_index()
    water_slice = cube[cube[WATER_GROUP] == "160-190"].reset_index(drop=True)
    dice = cube[
        cube[AGE_GROUP].isin(["8-28", "29-90"])
        & cube[CEMENT_GROUP].isin(["200-300", "300-400"])
        & cube[WATER_GROUP].isin(["160-190", "190-220"])
    ].reset_index(drop=True)
    rollup = grouped.dropna(subset=dimensions).groupby(AGE_GROUP, observed=True).agg(**measures)
    drilldown = (
        grouped[grouped[AGE_GROUP] == "8-28"].rename(columns={"age": AGE_GROUP + " (точный)"})
        .groupby([AGE_GROUP + " (точный)", CEMENT_GROUP], observed=True).agg(**measures)
    )
    stats = data.describe().rename(index={"count": "Количество, образцы"})
    stats = stats.rename(columns=COLUMN_TITLES).rename_axis("Показатель").reset_index()
    return {
        "Чистые данные": data.rename(columns=COLUMN_TITLES),
        "Статистика столбцов": stats,
        "Средняя прочность по возрасту": age,
        "Средняя прочность по цементу": cement,
        "Куб по возрасту, цементу и воде": cube,
        "Срез по воде 160-190 кг/м^3": water_slice,
        "Выборка по трём диапазонам": dice,
        "Обобщение куба по возрасту": rollup.reset_index(),
        "Детализация в диапазоне 8-28 дней": drilldown.reset_index(),
    }


def chart_axes(figure, background="white"):
    figure.clear()
    figure.set_facecolor(background)
    ax = figure.add_subplot()
    ax.set_facecolor(background)
    ax.spines[["top", "right"]].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bdcfca")
    ax.tick_params(colors=MUTED, labelsize=10, length=3)
    ax.xaxis.label.set_color(INK)
    ax.yaxis.label.set_color(INK)
    ax.set_axisbelow(True)
    return ax


def bars(ax, values):
    colors = [TEAL if value >= 0 else AMBER for value in values]
    ax.barh(values.index, values, height=0.59, color=colors)
    ax.axvline(0, color="#a6bcb5", linewidth=1)
    ax.margins(x=0.1)
    ax.grid(axis="x", color="#e1ebe6")


def draw_chart(figure, title, data, version, versions=None):
    if title == CHARTS[4]:
        draw_importance_chart(figure, versions or {})
        return
    ax = chart_axes(figure)
    ax.set_title(title, loc="left", fontsize=15, color=INK, fontweight="bold", pad=15)
    ax.grid(axis="y", color="#e1ebe6")

    if title == CHARTS[0]:
        age = group_stat(data, "age")
        ax.plot(age[AGE_GROUP], age[MEAN_TITLE], marker="o", color=TEAL,
                markersize=5, linewidth=2)
        ax.fill_between(age[AGE_GROUP], age[MEAN_TITLE], alpha=0.09, color=TEAL)
        ax.set_ylim(bottom=0)
        ax.set(xlabel=AGE_GROUP, ylabel=MEAN_TITLE)
    elif title == CHARTS[1]:
        cement = group_stat(data, "cement")
        ax.scatter(cement[CEMENT_GROUP], cement[MEAN_TITLE], color=TEAL,
                   s=24, alpha=0.55, edgecolors="none")
        ax.set(xlabel=CEMENT_GROUP, ylabel=MEAN_TITLE)
    elif title == CHARTS[2]:
        corr = data.corr()[TARGET].drop(TARGET).rename(index=LABELS).sort_values()
        bars(ax, corr)
        ax.set_xlim(-1, 1)
        ax.set_xlabel("Коэффициент корреляции")
    elif title == CHARTS[5]:
        strength = data[TARGET]
        ax.hist(strength, bins=20, color=TEAL, edgecolor="white", linewidth=1)
        median = strength.median()
        ax.axvline(median, color=AMBER, linestyle="--", linewidth=2,
                   label=f"Медиана {median:.1f} МПа".replace(".", ","))
        ax.set(xlabel=COLUMN_TITLES[TARGET], ylabel="Количество образцов")
        ax.legend(frameon=False)
    elif title == CHARTS[6]:
        ages = pd.cut(data["age"], AGE_BINS, labels=AGE_LABELS)
        cement = pd.cut(data["cement"], CEMENT_BINS, labels=CEMENT_LABELS, right=False)
        grid = data[TARGET].groupby([ages, cement], observed=False).mean().unstack()
        heatmap(ax, grid)
    elif version is None:
        ax.text(0.5, 0.5, "Сначала обучите выбранную модель", ha="center",
                va="center", color=MUTED, transform=ax.transAxes)
        ax.set_axis_off()
    elif title == CHARTS[3]:
        observed, predicted = version["measured_mpa"], version["predicted_mpa"]
        limits = [min(observed + predicted), max(observed + predicted)]
        ax.scatter(observed, predicted, s=24, color=TEAL, alpha=0.5, edgecolors="none")
        ax.plot(limits, limits, "--", color=AMBER, label="Точное совпадение")
        ax.set(xlabel="Измеренная прочность, МПа", ylabel="Прогноз прочности, МПа")
        ax.legend(frameon=False, loc="upper left")
    else:
        observed, predicted = version["measured_mpa"], version["predicted_mpa"]
        errors = [estimate - actual for actual, estimate in zip(observed, predicted)]
        colors = [TEAL if error >= 0 else AMBER for error in errors]
        ax.scatter(observed, errors, color=colors, s=24, alpha=0.55, edgecolors="none")
        ax.axhline(0, color="#849d96", linestyle="--", linewidth=1)
        ax.set(xlabel="Измеренная прочность, МПа", ylabel="Прогноз минус факт, МПа")

    if version is not None and title in (CHARTS[3], CHARTS[4], CHARTS[7]):
        ax.set_title(version["name"], loc="right", fontsize=10, color=MUTED, pad=15)


def draw_importance_chart(figure, versions):
    figure.clear()
    figure.set_layout_engine("constrained")
    figure.set_facecolor("white")
    ax = figure.add_subplot()
    ax.set_facecolor("white")
    ax.set_title("Важность признаков по моделям", loc="left", fontsize=15,
                 color=INK, fontweight="bold", pad=15)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color="#e1ebe6")
    ax.axvline(0, color="#a6bcb5", linewidth=1)

    if not versions:
        ax.text(0.5, 0.5, "Сначала обучите модели", ha="center",
                va="center", color=MUTED, transform=ax.transAxes)
        ax.set_axis_off()
        return

    colors = ["#107970", "#4d83b6", "#d18b3b", "#8764a5"]
    y = list(range(len(FEATURES)))
    bar_height = 0.14
    all_values = []

    for model_index, (name, version) in enumerate(versions.items()):
        values = [version["importance"].get(feature, 0) for feature in FEATURES]
        all_values.extend(values)
        offset = (model_index - (len(versions) - 1) / 2) * bar_height
        ax.barh(
            [position + offset for position in y], values,
            height=bar_height * 0.9, label=name,
            color=colors[model_index % len(colors)],
        )

    limit = max(max((abs(value) for value in all_values), default=0) * 1.15, 0.05)
    ax.set_xlim(-limit, limit)
    ax.set_yticks(y, [LABELS[feature] for feature in FEATURES])
    ax.invert_yaxis()
    ax.set_xlabel("Рост MAE после перемешивания, МПа")
    ax.legend(frameon=False, loc="lower right", ncol=2, fontsize=8)
    ax.tick_params(colors=MUTED, labelsize=9, length=3)
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines["left"].set_color("#bdcfca")
    ax.spines["bottom"].set_color("#bdcfca")


def heatmap(ax, grid):
    ax.grid(False)
    colors = colormaps["BuGn"].with_extremes(bad="#edf3ef")
    image = ax.imshow(grid.to_numpy(), cmap=colors, aspect="auto")
    ax.set_xticks(range(len(grid.columns)), grid.columns)
    ax.set_yticks(range(len(grid.index)), grid.index)
    ax.set(xlabel=CEMENT_GROUP, ylabel=AGE_GROUP)
    for row in range(len(grid.index)):
        for column in range(len(grid.columns)):
            value = grid.iat[row, column]
            if pd.notna(value):
                color = "white" if image.norm(value) > 0.65 else INK
                ax.text(column, row, f"{value:.1f}".replace(".", ","), ha="center",
                        va="center", color=color, fontsize=11, fontweight="bold")
    ax.figure.colorbar(image, ax=ax, label=MEAN_TITLE, shrink=0.88)


def draw_forecast_chart(figure, model=None, recipe=None):
    ax = chart_axes(figure, "#f6fbf9")
    if model is None:
        ax.set_axis_off()
        ax.text(0.5, 0.48, "График появится после расчёта", ha="center", va="center",
                color=MUTED, fontsize=10, transform=ax.transAxes)
        return

    chosen_age = int(recipe["age"])
    ages = sorted({7, 14, 28, 56, 90, chosen_age})
    strengths = [predict_strength(model, dict(recipe, age=age)) for age in ages]
    ax.plot(ages, strengths, color=TEAL, linewidth=2, marker="o", markersize=4)
    ax.scatter(chosen_age, strengths[ages.index(chosen_age)], s=55, color=AMBER,
               edgecolors="white", linewidth=1, zorder=3)
    ax.set(xlabel=AGE_GROUP, ylabel="Прогноз, МПа")
    ax.grid(axis="y", color="#dcebe3")
    ax.margins(x=0.08, y=0.18)
