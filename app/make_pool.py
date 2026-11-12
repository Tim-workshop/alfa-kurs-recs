"""Файл для дополнительной ручной разметки (пул кандидатов).

Запуск:
    python -m app.make_pool путь_к_catalog.csv путь_к_выходному.csv

Для каждого профиля, у которого уже есть строки в relevance.csv, берутся
топ-5 от recommend, topic_baseline и popularity_baseline. Кандидаты
объединяются без повторов, уже оценённые материалы убираются, порядок
перемешивается с фиксированным seed. Источник (какой метод предложил
материал) в файл не пишется, чтобы не влиять на оценку.

Выходной файл — CSV в UTF-8 с BOM (открывается в Excel), колонка grade пустая.
Выходной путь внутри папки проекта запрещён: в файле реальные материалы.
"""

import argparse
import random
from pathlib import Path

import pandas as pd

from app.baseline import popularity_baseline, topic_baseline
from app.catalog import load_catalog, load_profiles, tag_catalog
from app.ranking import get_config, recommend

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILES = PROJECT_ROOT / "data/profiles/profiles.csv"
DEFAULT_RELEVANCE = PROJECT_ROOT / "data/profiles/relevance.csv"
COLUMNS = [
    "profile_id", "task_text", "stage", "depth", "material_id",
    "title", "format", "url", "grade",
]
RANKERS = [recommend, topic_baseline, popularity_baseline]
K = 5
SEED = 42


def check_output_path(path) -> Path:
    """Вернуть абсолютный путь; путь внутри папки проекта — ошибка."""
    path = Path(path).resolve()
    if path.is_relative_to(PROJECT_ROOT):
        raise ValueError(
            "Выходной файл нельзя сохранять внутри папки проекта: "
            "в нём материалы реального каталога"
        )
    return path


def build_pool(profiles, catalog, relevance, k=K, seed=SEED) -> list[dict]:
    """Собрать строки пула для профилей, у которых есть разметка."""
    rated = {}
    for row in relevance.itertuples(index=False):
        rated.setdefault(str(row.profile_id), set()).add(str(row.material_id))
    by_id = {material.material_id: material for material in catalog}
    rng = random.Random(seed)

    rows = []
    for profile in profiles:
        if profile.user_id not in rated:
            continue
        candidates = []
        for rank in RANKERS:
            for item in rank(profile.model_copy(deep=True), catalog, k=k):
                if item.material_id not in candidates:
                    candidates.append(item.material_id)
        candidates = [mid for mid in candidates if mid not in rated[profile.user_id]]
        rng.shuffle(candidates)
        for material_id in candidates:
            material = by_id[material_id]
            rows.append({
                "profile_id": profile.user_id,
                "task_text": profile.task_text or "",
                "stage": profile.stage or "",
                "depth": profile.depth_by_topic.get("default", ""),
                "material_id": material_id,
                "title": material.title,
                "format": material.format,
                "url": material.url or "",
                "grade": "",
            })
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Пул кандидатов для ручной разметки")
    parser.add_argument("catalog", help="Каталог материалов (CSV)")
    parser.add_argument("output", help="Куда сохранить пул (вне папки проекта)")
    parser.add_argument("--profiles", default=str(DEFAULT_PROFILES))
    parser.add_argument("--relevance", default=str(DEFAULT_RELEVANCE))
    args = parser.parse_args(argv)
    try:
        # Путь проверяем до чтения данных и расчётов.
        output = check_output_path(args.output)
        profiles = load_profiles(args.profiles)
        relevance = pd.read_csv(args.relevance, dtype=str)
        catalog = tag_catalog(load_catalog(args.catalog), get_config())
        rows = build_pool(profiles, catalog, relevance)
        output.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(rows, columns=COLUMNS).to_csv(
            output, index=False, encoding="utf-8-sig",
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Сохранено строк: {len(rows)} → {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
