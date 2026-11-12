import os

import pandas as pd
import pytest

import app.tune as tune
from app.ranking import DEFAULT_CONFIG_PATH
from evaluate import ROOT

SAMPLE = ROOT / "data" / "sample"


@pytest.fixture
def relevance_path(tmp_path):
    """Выдуманная разметка для data/sample; p03 — test-профиль."""
    rows = [
        ("p01", "m01", 2), ("p01", "m02", 0), ("p01", "m05", 1),
        ("p02", "m02", 2), ("p02", "m03", 1),
        ("p03", "m07", 2),
    ]
    path = tmp_path / "relevance.csv"
    pd.DataFrame(rows, columns=["profile_id", "material_id", "grade"]).to_csv(path, index=False)
    return path


def test_grid_has_all_combinations():
    grid = tune.weight_grid()
    assert len(grid) == 3 * 2 * 2 * 3
    assert len({tuple(w.values()) for w in grid}) == len(grid)


def test_labeled_share():
    relevance = pd.DataFrame({"profile_id": ["a", "a"], "material_id": ["x", "y"], "grade": [1, 0]})
    rows = [{"profile_id": "a", "recommendations": ["x", "y", "z", "w"]}]
    assert tune.labeled_share(rows, relevance) == 0.5
    assert tune.labeled_share([], relevance) is None


def test_tune_runs_on_sample_without_touching_config_and_test_profiles(
        relevance_path, monkeypatch, capsys):
    before = DEFAULT_CONFIG_PATH.read_bytes()
    env_before = os.environ.get("RANKING_CONFIG")
    seen_profiles, seen_configs = set(), set()
    original = tune.recommend

    def spy(profile, catalog, k=5):
        seen_profiles.add(profile.user_id)
        seen_configs.add(os.environ["RANKING_CONFIG"])
        return original(profile, catalog, k=k)

    monkeypatch.setattr(tune, "recommend", spy)
    tune.main([str(SAMPLE / "catalog.csv"),
               "--profiles", str(SAMPLE / "profiles.csv"),
               "--relevance", str(relevance_path)])

    output = capsys.readouterr().out
    assert DEFAULT_CONFIG_PATH.read_bytes() == before
    assert os.environ.get("RANKING_CONFIG") == env_before
    assert seen_profiles == {"p01", "p02"}
    assert len(seen_configs) == len(tune.weight_grid()) + 1
    assert all(str(DEFAULT_CONFIG_PATH) != path for path in seen_configs)
    assert all(not os.path.exists(path) for path in seen_configs)
    assert "current" in output and "ndcg@5" in output


def test_results_sorted_by_ndcg(relevance_path):
    current, results = tune.tune(SAMPLE / "catalog.csv", SAMPLE / "profiles.csv", relevance_path)
    assert len(results) == len(tune.weight_grid())
    ndcgs = [row["ndcg"] for row in results]
    assert ndcgs == sorted(ndcgs, reverse=True)
    assert current["weights"] == tune.read_base_config()["weights"]
    assert current["n_profiles"] == 2
    for row in [current, *results]:
        assert 0 <= row["labeled_share"] <= 1
