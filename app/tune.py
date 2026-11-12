"""Подбор весов скоринга по сетке на профилях split=fit.

Запуск: python -m app.tune путь_к_catalog.csv

Каждый вариант весов записывается во временный конфиг (свой файл на вариант)
и подключается через RANKING_CONFIG. Остальные настройки берутся из
config/ranking.json, сам файл не меняется. Профили других split
(в том числе test) не оцениваются и в ранжирование не попадают.
"""

import argparse
import copy
import itertools
import json
import os
import tempfile
from pathlib import Path

import pandas as pd

from app.catalog import load_catalog, load_profiles, tag_catalog
from app.ranking import DEFAULT_CONFIG_PATH, recommend
from evaluate import ROOT, evaluate

GRID = {
    "task_relevance": [0.35, 0.5, 0.65],
    "stage_match": [0.1, 0.15],
    "depth_match": [0.15, 0.25],
    "popularity": [0, 0.05, 0.1],
}
WEIGHT_NAMES = list(GRID)
FIT_SPLIT = "fit"
K = 5


def weight_grid():
    """Все сочетания весов из GRID в виде словарей."""
    values = [GRID[name] for name in WEIGHT_NAMES]
    return [dict(zip(WEIGHT_NAMES, combo)) for combo in itertools.product(*values)]


def read_base_config(path=DEFAULT_CONFIG_PATH):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def read_fit_data(profiles_path, relevance_path):
    """Профили split=fit и разметка только для них."""
    frame = pd.read_csv(profiles_path, dtype=str).fillna("")
    if "split" not in frame.columns:
        raise ValueError("В файле профилей нет колонки split")
    fit_ids = set(frame.loc[frame["split"] == FIT_SPLIT, "profile_id"])
    profiles = [p for p in load_profiles(profiles_path) if p.user_id in fit_ids]
    relevance = pd.read_csv(relevance_path,
                            dtype={"profile_id": str, "material_id": str})
    relevance = relevance[relevance["profile_id"].isin(fit_ids)]
    return profiles, relevance


def labeled_share(per_profile, relevance):
    """Доля материалов топ-K, для которых есть строка в разметке."""
    labeled_pairs = set(zip(relevance["profile_id"], relevance["material_id"]))
    total = 0
    labeled = 0
    for row in per_profile:
        for material_id in row["recommendations"]:
            total += 1
            labeled += (row["profile_id"], material_id) in labeled_pairs
    return labeled / total if total else None


def evaluate_config(config, config_path, profiles, catalog, relevance):
    """Оценить recommend с конфигом, записанным в config_path."""
    with open(config_path, "w", encoding="utf-8") as file:
        json.dump(config, file, ensure_ascii=False, indent=2)
    previous = os.environ.get("RANKING_CONFIG")
    os.environ["RANKING_CONFIG"] = str(config_path)
    try:
        splits = {p.user_id: FIT_SPLIT for p in profiles}
        report = evaluate(profiles, catalog, relevance, splits, k=K,
                          rankers={"recommend": recommend})
    finally:
        if previous is None:
            os.environ.pop("RANKING_CONFIG", None)
        else:
            os.environ["RANKING_CONFIG"] = previous
    summary = next(row for row in report["summary"] if row["split"] == "all")
    return {
        "weights": dict(config["weights"]),
        "n_profiles": summary["n_profiles"],
        "ndcg": summary["ndcg"],
        "precision": summary["precision"],
        "mrr": summary["mrr"],
        "labeled_share": labeled_share(report["per_profile"], relevance),
    }


def sort_key(row):
    """По убыванию nDCG@5; пустые значения — в конец."""
    return -(row["ndcg"] if row["ndcg"] is not None else -1)


def tune(catalog_path, profiles_path, relevance_path, base_config_path=DEFAULT_CONFIG_PATH):
    """Вернуть (текущий конфиг, отсортированные варианты сетки)."""
    base_config = read_base_config(base_config_path)
    profiles, relevance = read_fit_data(profiles_path, relevance_path)
    catalog = tag_catalog(load_catalog(catalog_path), base_config)
    with tempfile.TemporaryDirectory(prefix="tune_") as folder:
        current = evaluate_config(base_config, Path(folder) / "current.json",
                                  profiles, catalog, relevance)
        results = []
        for number, weights in enumerate(weight_grid()):
            config = copy.deepcopy(base_config)
            config["weights"] = {**config["weights"], **weights}
            path = Path(folder) / f"variant_{number:03d}.json"
            results.append(evaluate_config(config, path, profiles, catalog, relevance))
    results.sort(key=sort_key)
    return current, results


TABLE_COLUMNS = [*WEIGHT_NAMES, "ndcg@5", "precision", "mrr", "labeled_share"]


def _format_number(value):
    return "—" if value is None else f"{value:.3f}"


def _table_row(label, row):
    weights = [f"{row['weights'][name]:g}" for name in WEIGHT_NAMES]
    metrics = [_format_number(row[name])
               for name in ("ndcg", "precision", "mrr", "labeled_share")]
    return [label, *weights, *metrics]


def format_table(current, results):
    """Текстовая таблица: варианты по убыванию nDCG@5, затем текущий конфиг."""
    lines = [["#", *TABLE_COLUMNS]]
    lines += [_table_row(str(i), row) for i, row in enumerate(results, start=1)]
    current_line = _table_row("current", current)
    widths = [max(len(line[i]) for line in [*lines, current_line])
              for i in range(len(lines[0]))]

    def render(line):
        return "  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip()

    rendered = [render(line) for line in lines]
    separator = "-" * len(rendered[0])
    return "\n".join([*rendered, separator, render(current_line)])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", help="Каталог, соответствующий разметке")
    parser.add_argument("--profiles", default=str(ROOT / "data/profiles/profiles.csv"))
    parser.add_argument("--relevance", default=str(ROOT / "data/profiles/relevance.csv"))
    args = parser.parse_args(argv)
    try:
        current, results = tune(Path(args.catalog).resolve(),
                                Path(args.profiles).resolve(),
                                Path(args.relevance).resolve())
    except (OSError, ValueError) as error:
        parser.error(str(error))
    n_profiles = current["n_profiles"]
    print(f"Профилей split={FIT_SPLIT} с разметкой: {n_profiles}")
    print(format_table(current, results))


if __name__ == "__main__":
    main()
