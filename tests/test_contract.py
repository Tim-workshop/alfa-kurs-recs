"""Проверки контракта: recommend и загрузчики данных не ломаются."""

from pathlib import Path

import pytest

from app.catalog import load_catalog, load_profiles
from app.ranking import recommend
from app.schemas import Profile, Recommendation

ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = ROOT / "data" / "sample" / "catalog.csv"
PROFILES_PATH = ROOT / "data" / "profiles" / "profiles.csv"

K = 5


@pytest.fixture
def catalog():
    return load_catalog(CATALOG_PATH)


EMPTY_PROFILE = Profile(user_id="u_empty")
TASK_PROFILE = Profile(user_id="u_task", task_text="Хочу разобраться с налогами для ИП")
HISTORY_PROFILE = Profile(user_id="u_history", history=["m01", "m02", "m03", "m04"])


@pytest.mark.parametrize(
    "profile",
    [EMPTY_PROFILE, TASK_PROFILE, HISTORY_PROFILE],
    ids=["empty", "one_task", "with_history"],
)
def test_recommend_contract(profile, catalog):
    result = recommend(profile, catalog, k=K)

    assert len(result) == K
    for item in result:
        assert isinstance(item, Recommendation)

    recommended_ids = {item.material_id for item in result}
    assert recommended_ids.isdisjoint(profile.history)


def test_load_catalog_reads_sample():
    catalog = load_catalog(CATALOG_PATH)
    assert len(catalog) == 20


def test_load_profiles_reads_file():
    profiles = load_profiles(PROFILES_PATH)

    assert len(profiles) == 3
    for profile in profiles:
        assert isinstance(profile, Profile)

    by_id = {profile.user_id: profile for profile in profiles}
    assert by_id["p01"].history == []
    assert by_id["p02"].history == ["m04", "m01"]
    assert by_id["p03"].depth_by_topic == {"default": "systematic"}
