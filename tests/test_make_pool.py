import pandas as pd
import pytest

from app import make_pool
from app.baseline import popularity_baseline, topic_baseline
from app.catalog import load_catalog, load_profiles, tag_catalog
from app.ranking import get_config, recommend

ROOT = make_pool.PROJECT_ROOT
SAMPLE_CATALOG = str(ROOT / "data/sample/catalog.csv")
SAMPLE_PROFILES = str(ROOT / "data/sample/profiles.csv")


@pytest.fixture
def relevance(tmp_path):
    # Выдуманная разметка: только p01, один материал уже оценён.
    path = tmp_path / "relevance.csv"
    path.write_text("profile_id,material_id,grade\np01,m01,2\n", encoding="utf-8")
    return path


def run(tmp_path, relevance, name="pool.csv"):
    output = tmp_path / name
    make_pool.main([SAMPLE_CATALOG, str(output), "--profiles", SAMPLE_PROFILES,
                    "--relevance", str(relevance)])
    return output


def test_pool_contains_union_without_rated_and_source(tmp_path, relevance):
    output = run(tmp_path, relevance)
    assert output.read_bytes().startswith(b"\xef\xbb\xbf")
    pool = pd.read_csv(output, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    assert list(pool.columns) == make_pool.COLUMNS
    assert set(pool.profile_id) == {"p01"}
    assert (pool.grade == "").all()
    assert not pool.material_id.duplicated().any()

    profile = next(p for p in load_profiles(SAMPLE_PROFILES) if p.user_id == "p01")
    catalog = tag_catalog(load_catalog(SAMPLE_CATALOG), get_config())
    expected = set()
    for rank in (recommend, topic_baseline, popularity_baseline):
        expected |= {r.material_id for r in rank(profile.model_copy(deep=True), catalog, k=5)}
    assert set(pool.material_id) == expected - {"m01"}
    assert pool.task_text.iloc[0] == profile.task_text
    assert pool.stage.iloc[0] == "idea"
    assert pool.depth.iloc[0] == "quick"


def test_pool_order_is_fixed_and_shuffled(tmp_path, relevance):
    first = run(tmp_path, relevance, "a.csv").read_bytes()
    second = run(tmp_path, relevance, "b.csv").read_bytes()
    assert first == second


def test_output_inside_project_is_rejected(relevance):
    output = ROOT / "results" / "pool_should_not_exist.csv"
    with pytest.raises(SystemExit):
        make_pool.main([SAMPLE_CATALOG, str(output), "--profiles", SAMPLE_PROFILES,
                        "--relevance", str(relevance)])
    assert not output.exists()
    with pytest.raises(ValueError, match="внутри папки проекта"):
        make_pool.check_output_path("pool.csv")
