import json
import shutil
from math import log2

import pandas as pd
import pytest

from app.schemas import Material, Profile, Recommendation
from evaluate import ROOT, evaluate, format_table, main, ranking_metrics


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


def test_cli_reads_catalog_from_raw_folder(tmp_path, capsys):
    # Копия sample-каталога во временной папке data/raw — реальные данные не читаем.
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    catalog = raw / "catalog.csv"
    shutil.copy(ROOT / "data/sample/catalog.csv", catalog)
    profiles = tmp_path / "profiles.csv"
    relevance = tmp_path / "relevance.csv"
    profiles.write_text("profile_id,split\nlabeled,fit\n", encoding="utf-8")
    relevance.write_text("profile_id,material_id,grade\nlabeled,m02,1\n", encoding="utf-8")
    main(["--catalog", str(catalog), "--profiles", str(profiles),
          "--relevance", str(relevance)])
    report = json.loads(capsys.readouterr().out)
    assert report["n_evaluated"] == 1



def test_cli_table_prints_summary_and_saves_json(tmp_path, capsys):
    profiles = tmp_path / "profiles.csv"
    relevance = tmp_path / "relevance.csv"
    output = tmp_path / "report.json"
    profiles.write_text("profile_id,split\nlabeled,fit\nunlabeled,test\n", encoding="utf-8")
    relevance.write_text("profile_id,material_id,grade\nlabeled,m01,2\n", encoding="utf-8")
    main(["--catalog", "data/sample/catalog.csv", "--profiles", str(profiles),
          "--relevance", str(relevance), "--output", str(output), "--table"])
    lines = capsys.readouterr().out.strip().splitlines()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert lines[0].split() == ["split", "method", "n_profiles",
                                "precision", "recall", "ndcg", "mrr"]
    assert len(lines) == 1 + len(report["summary"])
    for line, row in zip(lines[1:], report["summary"]):
        cells = line.split()
        assert cells[:3] == [row["split"], row["method"], str(row["n_profiles"])]
        assert cells[3:] == ["—" if row[m] is None else f"{row[m]:.3f}"
                             for m in ("precision", "recall", "ndcg", "mrr")]


def test_format_table_rounds_to_three_digits():
    table = format_table([{"split": "all", "method": "recommend", "n_profiles": 2,
                           "precision": 0.12345, "recall": 1, "ndcg": None, "mrr": 0.5}])
    assert table.splitlines()[1].split() == ["all", "recommend", "2",
                                             "0.123", "1.000", "—", "0.500"]
