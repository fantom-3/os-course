"""Вычисляет статистику и строит графики по measurements.csv из Intro Exp."""

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, stdev

import matplotlib
import numpy as np
from scipy.stats import t

matplotlib.use("Agg")
from matplotlib import pyplot as plt


SERIES = ("read-seq", "read-rand", "mmap-seq", "mmap-rand")


@dataclass(frozen=True)
class Estimate:
    n: int
    mean_s: float
    sd_s: float
    halfwidth_s: float

    @property
    def low_s(self):
        return self.mean_s - self.halfwidth_s

    @property
    def high_s(self):
        return self.mean_s + self.halfwidth_s


def read_measurements(path):
    data = {series: {} for series in SERIES}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        required = {"round", "series", "wall_s", "exit_code", "success"}
        missing = required.difference(reader.fieldnames or ())
        if missing:
            raise ValueError(f"В CSV отсутствуют столбцы {', '.join(sorted(missing))}")

        for row in reader:
            line = reader.line_num
            series = row["series"]
            if series not in data:
                raise ValueError(f"Строка {line}: неизвестная серия {series!r}")
            if row["exit_code"] != "0" or row["success"] != "True":
                raise ValueError(f"Строка {line}: обход завершился ошибкой")
            try:
                round_id = int(row["round"])
                elapsed = float(row["wall_s"])
            except (TypeError, ValueError) as error:
                raise ValueError(f"Строка {line}: неверный раунд или время") from error
            if round_id < 1 or not math.isfinite(elapsed) or elapsed <= 0:
                raise ValueError(f"Строка {line}: неверный раунд или время")
            if round_id in data[series]:
                raise ValueError(f"Строка {line}: повторный замер {series}, раунд {round_id}")
            data[series][round_id] = elapsed

    rounds = data["read-seq"].keys()
    if len(rounds) < 2 or any(series.keys() != rounds for series in data.values()):
        raise ValueError("Нужны хотя бы два раунда с одним замером каждой серии в раунде")
    return data


def estimate(values):
    n = len(values)
    average = mean(values)
    sd = stdev(values)
    halfwidth = t.ppf(0.975, df=n - 1) * sd / math.sqrt(n)
    return Estimate(n, average, sd, halfwidth)


def write_summary(path, estimates):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(
            ["series", "n", "mean_s", "sd_s", "ci95_low_s", "ci95_high_s", "halfwidth_pct"]
        )
        for series, result in estimates.items():
            halfwidth_pct = 100 * result.halfwidth_s / result.mean_s
            writer.writerow([
                series,
                result.n,
                f"{result.mean_s:.9f}",
                f"{result.sd_s:.9f}",
                f"{result.low_s:.9f}",
                f"{result.high_s:.9f}",
                f"{halfwidth_pct:.6f}",
            ])


def plot_measurements(data, estimates, path):
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 11,
        "text.color": "#182230",
        "axes.labelcolor": "#182230",
        "axes.edgecolor": "#8C98A7",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.axisbelow": True,
        "grid.color": "#DCE1E7",
        "grid.linewidth": 0.8,
    })
    figure, axes = plt.subplots(
        2, 2, figsize=(10.4, 6.2), sharex="col", layout="constrained",
        gridspec_kw={"height_ratios": [1, 1.3]},
    )
    n = estimates["read-seq"].n
    figure.suptitle(
        f"Время обхода графов\nIntro Exp · Read · NoCache · 10 МиБ · {n} замеров на серию",
        fontsize=15,
    )

    panels = (("read", "read/lseek", 1, "с"), ("mmap", "mmap", 1000, "мс"))
    orders = (("seq", "Seq", "#0072B2", "-"), ("rand", "Rand", "#D55E00", "--"))
    for column, (prefix, program, scale, unit) in enumerate(panels):
        mean_axis, hist_axis = axes[:, column]
        mean_axis.set_title(f"{program} · среднее и 95%-й ДИ", pad=8, loc="left")
        mean_axis.set_yticks([1, 0], labels=["Seq", "Rand"])
        mean_axis.set_ylim(-0.5, 1.5)
        mean_axis.grid(axis="x")

        samples = {
            order: np.array(list(data[f"{prefix}-{order}"].values())) * scale
            for order, _, _, _ in orders
        }
        # Общие границы интервалов для Seq и Rand в пределах одной реализации.
        edges = np.histogram_bin_edges(np.concatenate(list(samples.values())), bins="sturges")
        for y, (order, label, color, linestyle) in zip([1, 0], orders):
            result = estimates[f"{prefix}-{order}"]
            mean_axis.errorbar(
                result.mean_s * scale,
                y,
                xerr=result.halfwidth_s * scale,
                fmt="o" if order == "seq" else "D",
                color=color,
                markersize=6,
                capsize=4,
                elinewidth=1.6,
            )
            density, _ = np.histogram(samples[order], bins=edges, density=True)
            hist_axis.stairs(
                density, edges, fill=True, label=label, linestyle=linestyle,
                edgecolor=color, facecolor=color + "25", linewidth=1.7,
            )

        hist_axis.set_title("Распределения замеров", pad=8, loc="left")
        hist_axis.set_xlabel(f"Время обхода, {unit}")
        hist_axis.set_ylabel(f"Плотность, 1/{unit}")
        hist_axis.grid(axis="y")
        hist_axis.legend(frameon=False)

    figure.savefig(path, dpi=220, facecolor="white")
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path, help="CSV с четырьмя сериями")
    parser.add_argument(
        "--output-dir", type=Path, help="По умолчанию папка analysis рядом с CSV"
    )
    args = parser.parse_args()
    try:
        data = read_measurements(args.measurements)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    estimates = {series: estimate(list(data[series].values())) for series in SERIES}
    output = args.output_dir or args.measurements.parent / "analysis"
    output.mkdir(parents=True, exist_ok=True)
    write_summary(output / "summary.csv", estimates)
    plot_measurements(data, estimates, output / "intro-exp-plots.png")

    print("Парная разность Rand − Seq внутри раундов")
    for prefix, program, scale, unit in (("read", "read/lseek", 1, "с"), ("mmap", "mmap", 1000, "мс")):
        seq = data[f"{prefix}-seq"]
        rand = data[f"{prefix}-rand"]
        diff = estimate([rand[run] - seq[run] for run in sorted(seq)])
        print(
            f"  {program}: {diff.mean_s * scale:+.3f} {unit}, "
            f"95% ДИ [{diff.low_s * scale:.3f}, {diff.high_s * scale:.3f}] {unit}"
        )

    print("Отношение средних read/lseek и mmap")
    for order in ("seq", "rand"):
        ratio = estimates[f"read-{order}"].mean_s / estimates[f"mmap-{order}"].mean_s
        print(f"  {order.capitalize()}: {ratio:.1f}")
    print(f"Таблица и графики в {output}")


if __name__ == "__main__":
    main()
