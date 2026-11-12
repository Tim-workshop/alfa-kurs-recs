"""Офлайн-сравнение ранжирования и бейзлайнов по ручной разметке.

grade > 0 считается релевантным; gain для NDCG = 2**grade - 1.
Неразмеченные материалы получают 0 (разметка неполная).
Профили без строк разметки исключаются из всех средних.
"""

import argparse
import json
from math import log2
from pathlib import Path

import pandas as pd

from app.baseline import popularity_baseline, topic_baseline
from app.catalog import load_catalog, load_profiles, tag_catalog
from app.ranking import get_config, recommend

ROOT = Path(__file__).resolve().parent
METRICS = ("precision", "recall", "ndcg", "mrr")


def ranking_metrics(ids, grades, k=5):
    """Метрики @k; короткая выдача не уменьшает знаменатель precision."""
    if k <= 0:
        raise ValueError("k должно быть положительным")
    if len(ids) != len(set(ids)):
        raise ValueError("Повторяющиеся материалы в выдаче")
    relevant = {mid for mid, grade in grades.items() if grade > 0}
    top = ids[:k]
    hits = sum(mid in relevant for mid in top)
    dcg = sum((2 ** grades.get(mid, 0) - 1) / log2(i + 2)
              for i, mid in enumerate(top))
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2 ** grade - 1) / log2(i + 2) for i, grade in enumerate(ideal))
    return {
        "precision": hits / k,
        "recall": hits / len(relevant) if relevant else 0.0,
        "ndcg": dcg / idcg if idcg else 0.0,
        "mrr": next((1 / (i + 1) for i, mid in enumerate(top)
                     if mid in relevant), 0.0),
    }


def evaluate(profiles, catalog, relevance, splits=None, k=5, rankers=None):
    """Вернуть JSON-совместимый отчёт с макросредними и строками профилей."""
    if k <= 0:
        raise ValueError("k должно быть положительным")
    splits = splits or {}
    rankers = rankers if rankers is not None else {
        "recommend": recommend,
        "topic_baseline": topic_baseline,
        "popularity_baseline": popularity_baseline,
    }
    profile_ids = [p.user_id for p in profiles]
    catalog_ids = [m.material_id for m in catalog]
    if len(profile_ids) != len(set(profile_ids)) or len(catalog_ids) != len(set(catalog_ids)):
        raise ValueError("Повторяющиеся ID профилей или материалов")
    if not {"profile_id", "material_id", "grade"}.issubset(relevance.columns):
        raise ValueError("Нужны колонки profile_id, material_id, grade")
    if relevance[["profile_id", "material_id", "grade"]].isna().any().any():
        raise ValueError("Пустые значения в разметке")
    if relevance.duplicated(["profile_id", "material_id"]).any():
        raise ValueError("Повторяющиеся пары профиль–материал в разметке")
    if not relevance["grade"].isin([0, 1, 2]).all():
        raise ValueError("grade должно быть 0, 1 или 2")
    unknown_profiles = set(relevance["profile_id"]) - set(profile_ids)
    missing_materials = set(relevance["material_id"]) - set(catalog_ids)
    if unknown_profiles:
        raise ValueError(f"Неизвестные профили: {sorted(unknown_profiles)}")
    if missing_materials:
        raise ValueError(
            f"В каталоге отсутствуют {len(missing_materials)} материалов из разметки. "
            "Передайте соответствующий каталог через --catalog."
        )
    judgments = {}
    for row in relevance.itertuples(index=False):
        judgments.setdefault(row.profile_id, {})[row.material_id] = int(row.grade)
    skipped = []
    rows = []
    for profile in profiles:
        split = splits.get(profile.user_id, "unspecified")
        if profile.user_id not in judgments:
            skipped.append({"profile_id": profile.user_id, "split": split})
            continue
        grades = judgments[profile.user_id]
        for name, rank in rankers.items():
            recommendations = rank(profile.model_copy(deep=True), catalog, k=k)
            ids = [item.material_id for item in recommendations]
            rows.append({
                "profile_id": profile.user_id, "split": split, "method": name,
                "recommendations": ids[:k],
                **ranking_metrics(ids, grades, k),
            })
    summary = []
    for group in [None, *sorted({splits.get(pid, "unspecified") for pid in profile_ids})]:
        for name in rankers:
            selected = [r for r in rows if r["method"] == name
                        and (group is None or r["split"] == group)]
            summary.append({
                "split": "all" if group is None else group, "method": name,
                "n_profiles": len(selected),
                **{metric: sum(r[metric] for r in selected) / len(selected)
                   if selected else None for metric in METRICS},
            })
    return {"k": k, "n_profiles": len(profiles), "n_judgments": len(relevance),
            "n_evaluated": len(profiles) - len(skipped),
            "unlabeled_profiles": skipped, "summary": summary, "per_profile": rows}


TABLE_COLUMNS = ("split", "method", "n_profiles", *METRICS)


def format_table(summary):
    """Компактная текстовая таблица summary; метрики — 3 знака, пустые — «—»."""
    lines = [list(TABLE_COLUMNS)]
    for row in summary:
        cells = []
        for column in TABLE_COLUMNS:
            value = row[column]
            if column in METRICS:
                value = "—" if value is None else f"{value:.3f}"
            cells.append(str(value))
        lines.append(cells)
    widths = [max(len(line[i]) for line in lines) for i in range(len(TABLE_COLUMNS))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip()
        for line in lines
    )


def input_path(value):
    """Путь к файлу как есть: каталог принимается из любого места."""
    return Path(value).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, help="Каталог, соответствующий разметке")
    parser.add_argument("--profiles", default=str(ROOT / "data/profiles/profiles.csv"))
    parser.add_argument("--relevance", default=str(ROOT / "data/profiles/relevance.csv"))
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--output", type=Path, help="Сохранить JSON-отчёт")
    parser.add_argument("--table", action="store_true",
                        help="Печатать компактную таблицу summary вместо JSON")
    args = parser.parse_args(argv)
    try:
        catalog_path, profiles_path, relevance_path = map(
            input_path, (args.catalog, args.profiles, args.relevance)
        )
        profiles = load_profiles(profiles_path)
        frame = pd.read_csv(profiles_path, dtype=str).fillna("")
        splits = {row.profile_id: getattr(row, "split", "") or "unspecified"
                  for row in frame.itertuples(index=False)}
        relevance = pd.read_csv(relevance_path, dtype={"profile_id": str, "material_id": str})
        catalog = tag_catalog(load_catalog(catalog_path), get_config())
        report = evaluate(profiles, catalog, relevance, splits, args.k)
        rendered = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
        if args.output:
            output = input_path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        print(format_table(report["summary"]) if args.table else rendered)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
