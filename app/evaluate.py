"""Оценка трёх способов рекомендаций: python -m app.evaluate."""

import argparse
import math
import os
from pathlib import Path

import pandas as pd

from app.baseline import popularity_baseline, topic_baseline
from app.catalog import load_catalog, load_profiles
from app.ranking import recommend


def ranking_metrics(material_ids, grades):
    """Precision@5 и nDCG@5; недостающие позиции имеют grade 0."""
    actual = [grades.get(material_id, 0) for material_id in material_ids[:5]]
    ideal = sorted(grades.values(), reverse=True)[:5]

    def dcg(values):
        return sum((2 ** grade - 1) / math.log2(position + 1)
                   for position, grade in enumerate(values, start=1))

    idcg = dcg(ideal)
    return {
        "Precision@5": sum(grade >= 1 for grade in actual) / 5,
        "nDCG@5": dcg(actual) / idcg if idcg else 0.0,
    }


def evaluate(profiles, catalog, relevance, splits, split="all"):
    """Вернуть средние, показатели по профилям и id без разметки."""
    methods = {
        "recommend": recommend,
        "topic_baseline": topic_baseline,
        "popularity_baseline": popularity_baseline,
    }
    judgments = {
        profile_id: dict(zip(rows.material_id, rows.grade))
        for profile_id, rows in relevance.groupby("profile_id")
    }
    scores = {method: [] for method in methods}
    per_profile = []
    unlabeled = []
    for profile in profiles:
        profile_split = splits[profile.user_id]
        if split != "all" and profile_split != split:
            continue
        if profile.user_id not in judgments:
            unlabeled.append(profile.user_id)
            continue
        row = {"profile_id": profile.user_id, "split": profile_split}
        for name, ranker in methods.items():
            recommendations = ranker(profile, catalog, k=5)
            metrics = ranking_metrics(
                [item.material_id for item in recommendations],
                judgments[profile.user_id],
            )
            scores[name].append(metrics)
            row[name] = metrics["nDCG@5"]
        per_profile.append(row)

    summary = []
    for name, values in scores.items():
        row = {"method": name}
        for metric in ("Precision@5", "nDCG@5"):
            # При отсутствии размеченных профилей среднее не определено.
            row[metric] = (sum(value[metric] for value in values) / len(values)
                           if values else float("nan"))
        summary.append(row)
    return summary, per_profile, unlabeled


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("fit", "test", "all"), default="all")
    parser.add_argument("--per-profile", action="store_true")
    args = parser.parse_args(argv)

    catalog = load_catalog(os.path.join(os.environ.get("DATA_DIR", "data/sample"),
                                        "catalog.csv"))
    profile_path = "data/profiles/profiles.csv"
    profiles = load_profiles(profile_path)
    profile_rows = pd.read_csv(profile_path, dtype=str, keep_default_na=False)
    splits = dict(zip(profile_rows.profile_id, profile_rows.split))
    relevance = pd.read_csv("data/profiles/relevance.csv",
                            dtype={"profile_id": str, "material_id": str})
    summary, details, unlabeled = evaluate(
        profiles, catalog, relevance, splits, args.split,
    )
    print("способ | Precision@5 | nDCG@5")
    for row in summary:
        print(f"{row['method']} | {row['Precision@5']:.6f} | {row['nDCG@5']:.6f}")
    print(f"Профилей в оценке: {len(details)}")
    print(f"Профили без разметки ({len(unlabeled)}): {';'.join(unlabeled)}")

    output = pd.DataFrame(summary)
    output["split"] = args.split
    output["n_profiles"] = len(details)
    output["unlabeled_profiles"] = ";".join(unlabeled)
    Path("results").mkdir(exist_ok=True)
    output.to_csv("results/metrics.csv", index=False)

    if args.per_profile:
        print("profile_id | split | " + " | ".join(
            f"{row['method']} nDCG@5" for row in summary))
        for row in details:
            values = " | ".join(f"{row[item['method']]:.6f}" for item in summary)
            print(f"{row['profile_id']} | {row['split']} | {values}")


if __name__ == "__main__":
    main()
