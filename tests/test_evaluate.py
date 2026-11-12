import json
from math import log2

import pandas as pd
import pytest

from app.schemas import Material, Profile, Recommendation
from evaluate import evaluate, input_path, main, ranking_metrics


def labels(rows):
    return pd.DataFrame(rows, columns=["profile_id", "material_id", "grade"])


def test_metrics_use_grades_and_rank_and_penalize_short_lists():
    result = ranking_metrics(["other", "a"], {"a": 2, "b": 1}, k=5)
    assert result["precision"] == 0.2
    assert result["recall"] == 0.5
    assert result["mrr"] == 0.5
    assert result["ndcg"] == pytest.approx((3 / log2(3)) / (3 + 1 / log2(3)))
    assert ranking_metrics([], {"a": 0}) == dict.fromkeys(result, 0.0)
    assert ranking_metrics(["a", "b"], {"a": 2, "b": 1}, k=2)["ndcg"] == 1
    assert ranking_metrics(["other", "a"], {"a": 2}, k=1)["mrr"] == 0


@pytest.fixture
def inputs():
    profiles = [Profile(user_id=pid) for pid in ("labeled", "unlabeled", "zero")]
    catalog = [Material(material_id="a", title="A", format="Articles", is_paid=False)]
    relevance = labels([("labeled", "a", 2), ("zero", "a", 0)])
    splits = {"labeled": "fit", "unlabeled": "test", "zero": "fit"}
    return profiles, catalog, relevance, splits


def test_unlabeled_excluded_but_zero_grade_included(inputs):
    calls = []

    def rank(profile, catalog, k):
        calls.append(profile.user_id)
        return [Recommendation(material_id="a", title="A", format="Articles",
                               is_paid=False, score=1, explanation="", next_step="")]

    report = evaluate(*inputs, rankers={"stub": rank})
    assert calls == ["labeled", "zero"]
    assert report["unlabeled_profiles"] == [{"profile_id": "unlabeled", "split": "test"}]
    assert report["n_evaluated"] == 2
    summary = {r["split"]: r for r in report["summary"]}
    assert summary["all"]["precision"] == 0.1
    assert summary["fit"]["ndcg"] == 0.5
    assert summary["test"]["n_profiles"] == 0
    assert summary["test"]["ndcg"] is None


def test_empty_labels_produce_no_averages(inputs):
    profiles, catalog, _, _ = inputs
    report = evaluate(profiles, catalog, labels([]))
    assert report["n_evaluated"] == 0
    assert len(report["unlabeled_profiles"]) == 3
    assert all(row["precision"] is None for row in report["summary"])


@pytest.mark.parametrize("rows, message", [
    ([("labeled", "missing", 2)], "отсутствуют"),
    ([("unknown", "a", 2)], "Неизвестные профили"),
    ([("labeled", "a", 2), ("labeled", "a", 1)], "Повторяющиеся пары"),
    ([("labeled", "a", 3)], "grade"),
    ([("labeled", "a", None)], "Пустые значения"),
])
def test_invalid_judgments_fail(inputs, rows, message):
    profiles, catalog, _, _ = inputs
    with pytest.raises(ValueError, match=message):
        evaluate(profiles, catalog, labels(rows))


def test_invalid_k_and_duplicate_results():
    with pytest.raises(ValueError):
        ranking_metrics([], {}, k=0)
    with pytest.raises(ValueError, match="Повторяющиеся"):
        ranking_metrics(["a", "a"], {"a": 1})
    with pytest.raises(ValueError, match="data/raw"):
        input_path("data/raw/catalog.csv")


def test_cli_runs_all_methods_with_sample_catalog(tmp_path, capsys):
    profiles = tmp_path / "profiles.csv"
    relevance = tmp_path / "relevance.csv"
    output = tmp_path / "report.json"
    profiles.write_text("profile_id,split\nlabeled,fit\nunlabeled,test\n", encoding="utf-8")
    relevance.write_text("profile_id,material_id,grade\nlabeled,m01,2\n", encoding="utf-8")
    main(["--catalog", "data/sample/catalog.csv", "--profiles", str(profiles),
          "--relevance", str(relevance), "--output", str(output)])
    report = json.loads(output.read_text(encoding="utf-8"))
    assert json.loads(capsys.readouterr().out) == report
    assert report["n_evaluated"] == 1
    assert {r["method"] for r in report["per_profile"]} == {
        "recommend", "topic_baseline", "popularity_baseline",
    }
    assert len(report["per_profile"]) == 3


# Проверки CLI и метрик нового модуля app.evaluate.
from app import evaluate as app_evaluate


def test_app_ideal_and_missed_recommendations():
    grades = {"a": 3, "b": 2, "c": 1, "d": 1, "e": 1, "f": 1}
    assert app_evaluate.ranking_metrics(list("abcde"), grades) == {
        "Precision@5": 1.0, "nDCG@5": 1.0,
    }
    assert app_evaluate.ranking_metrics(["unknown"], grades) == {
        "Precision@5": 0.0, "nDCG@5": 0.0,
    }
    metrics = app_evaluate.ranking_metrics(["unknown", "a"], {"a": 2, "b": 1})
    assert metrics["Precision@5"] == 0.2
    assert metrics["nDCG@5"] == pytest.approx((3 / log2(3)) / (3 + 1 / log2(3)))
    assert app_evaluate.ranking_metrics([], {"a": 0})["nDCG@5"] == 0
    assert app_evaluate.ranking_metrics(["unknown"] * 5 + ["a"], grades)["nDCG@5"] == 0


@pytest.mark.parametrize("split, count, missing", [
    ("all", 2, ["unlabeled"]), ("fit", 2, []), ("test", 0, ["unlabeled"]),
])
def test_app_averages_and_split(inputs, monkeypatch, split, count, missing):
    calls = []

    def rank(profile, catalog, k):
        assert k == 5
        calls.append(profile.user_id)
        return [Recommendation(material_id="a", title="Hidden title", format="Articles",
                               is_paid=False, score=1, explanation="", next_step="")]

    for name in ("recommend", "topic_baseline", "popularity_baseline"):
        monkeypatch.setattr(app_evaluate, name, rank)
    summary, details, unlabeled = app_evaluate.evaluate(*inputs, split=split)
    assert len(details) == count
    assert unlabeled == missing
    assert "unlabeled" not in calls
    assert len(calls) == count * 3
    for row in summary:
        if count:
            assert row["Precision@5"] == 0.1
            assert row["nDCG@5"] == 0.5
        else:
            assert pd.isna(row["nDCG@5"])


@pytest.mark.parametrize("split", ["all", "fit", "test"])
def test_app_cli_sample(split):
    import os
    from pathlib import Path
    import subprocess
    import sys

    root = Path(__file__).resolve().parent.parent
    command = [sys.executable, "-m", "app.evaluate", "--per-profile"]
    if split != "all":
        command.extend(["--split", split])
    result = subprocess.run(
        command, cwd=root, capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "DATA_DIR": "data/sample", "PYTHONIOENCODING": "utf-8",
             "RANKING_CONFIG": str(root / "config/ranking.json")}, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "способ | Precision@5 | nDCG@5" in result.stdout
    assert "profile_id | split | recommend nDCG@5" in result.stdout
    metrics = pd.read_csv(root / "results/metrics.csv")
    assert set(metrics.method) == {"recommend", "topic_baseline", "popularity_baseline"}
    assert set(metrics.split) == {split}
    profiles = pd.read_csv(root / "data/profiles/profiles.csv")
    relevance = pd.read_csv(root / "data/profiles/relevance.csv")
    selected = profiles if split == "all" else profiles[profiles.split == split]
    count = selected.profile_id.isin(relevance.profile_id).sum()
    assert (metrics.n_profiles == count).all()
    for row in metrics.to_dict("records"):
        assert f"{row['method']} | {row['Precision@5']:.6f} | {row['nDCG@5']:.6f}" in result.stdout
