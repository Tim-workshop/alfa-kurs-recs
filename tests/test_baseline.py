import pytest

from app.baseline import popularity_baseline, topic_baseline
from app.schemas import Material, Profile, Recommendation


def material(material_id, topic="taxes", popularity=0.5):
    return Material(
        material_id=material_id,
        title=f"Материал {material_id}",
        description="Описание",
        topic=topic,
        format="article",
        is_paid=False,
        url=f"https://example.com/{material_id}",
        popularity=popularity,
    )


def ids(recommendations):
    assert all(isinstance(item, Recommendation) for item in recommendations)
    return [item.material_id for item in recommendations]


def test_popularity_excludes_history_and_limits_results():
    catalog = [material("seen", popularity=1), material("low", popularity=0.2),
               material("high", popularity=0.9), material("middle", popularity=0.6)]
    profile = Profile(user_id="u", history=["seen"])
    result = popularity_baseline(profile, catalog, k=2)
    assert ids(result) == ["high", "middle"]
    assert result[0].score == 0.9
    assert result[0].url == catalog[2].url


def test_topic_uses_query_topic_and_sorts_before_fallback(monkeypatch):
    monkeypatch.setattr("app.baseline.query_topic", lambda profile, catalog: "taxes")
    catalog = [material("fallback", "sales", 1), material("low", "taxes", 0.2),
               material("high", "taxes", 0.8), material("seen", "taxes", 0.9),
               material("partial", "tax", 0.7)]
    profile = Profile(user_id="u", task_text="Help with Taxes!", history=["seen"])
    assert ids(topic_baseline(profile, catalog, k=4)) == ["high", "low", "fallback", "partial"]
    assert ids(topic_baseline(profile, catalog, k=1)) == ["high"]
    result = topic_baseline(profile, catalog, k=4)
    assert result[0].explanation == "Популярно в теме «taxes»"
    assert result[2].explanation == "Популярно у предпринимателей"
    assert all(item.next_step == "" for item in result)


@pytest.mark.parametrize("task_text", [None, "", "unknown"])
def test_topic_without_matches_uses_popularity(task_text):
    catalog = [material("low", popularity=0.1), material("high", popularity=0.9)]
    assert ids(topic_baseline(Profile(user_id="u", task_text=task_text), catalog)) == ["high", "low"]


@pytest.mark.parametrize("baseline", [topic_baseline, popularity_baseline])
def test_empty_exhausted_and_nonpositive_limits(baseline):
    profile = Profile(user_id="u", history=["seen"])
    assert baseline(profile, []) == []
    assert baseline(profile, [material("seen")]) == []
    assert baseline(profile, [material("new")], k=0) == []
    assert baseline(profile, [material("new")], k=-1) == []


@pytest.mark.parametrize("baseline", [topic_baseline, popularity_baseline])
def test_missing_popularity_ties_and_inputs_are_preserved(baseline):
    catalog = [material("none", popularity=None), material("zero", popularity=0),
               material("high", popularity=0.8)]
    profile = Profile(user_id="u", task_text="taxes")
    before = [item.model_dump() for item in catalog]
    assert ids(baseline(profile, catalog)) == ["high", "none", "zero"]
    assert [item.model_dump() for item in catalog] == before
    assert profile.history == []


@pytest.mark.parametrize("task_text", [None, "taxes", "Как открыть расчётный счёт"])
def test_topic_baseline_on_sample_with_materials_without_topic(task_text):
    from pathlib import Path

    from app.catalog import load_catalog

    path = Path(__file__).resolve().parent.parent / "data" / "sample" / "catalog.csv"
    catalog = load_catalog(path)
    assert {m.material_id for m in catalog if m.topic is None} >= {"m21", "m22"}

    k = 5
    result = topic_baseline(Profile(user_id="u", task_text=task_text), catalog, k=k)
    assert len(result) == k
    assert len({item.material_id for item in result}) == k


def test_sample_topic_prioritizes_all_unseen_matches_then_fills():
    from pathlib import Path
    from app.catalog import load_catalog
    from app.ranking import query_topic

    catalog = load_catalog(Path(__file__).resolve().parent.parent / "data/sample/catalog.csv")
    profile = Profile(user_id="sample", task_text="Как выбрать систему налогообложения")
    topic = query_topic(profile, catalog)
    assert topic is not None
    matches = sorted([m for m in catalog if m.topic == topic],
                     key=lambda m: m.popularity or 0, reverse=True)
    profile.history = [matches[0].material_id]
    expected_matches = matches[1:]
    for k in (1, len(expected_matches), 5):
        result = topic_baseline(profile, catalog, k=k)
        assert len(result) == k
        assert matches[0].material_id not in ids(result)
        assert ids(result)[:min(k, len(expected_matches))] == [
            m.material_id for m in expected_matches[:k]
        ]


def test_empty_sample_task_returns_popular_unseen():
    from pathlib import Path
    from app.catalog import load_catalog

    catalog = load_catalog(Path(__file__).resolve().parent.parent / "data/sample/catalog.csv")
    profile = Profile(user_id="sample", history=[catalog[0].material_id])
    expected = sorted([m for m in catalog if m.material_id not in profile.history],
                      key=lambda m: m.popularity or 0, reverse=True)[:5]
    result = topic_baseline(profile, catalog)
    assert ids(result) == [m.material_id for m in expected]
    assert all(r.explanation == "Популярно у предпринимателей" for r in result)


def test_all_topics_and_urls_missing():
    catalog = [material("no-topic-1", None, None), material("no-topic-2", None, 0.7)]
    for item in catalog:
        item.url = None
        item.description = None
    result = topic_baseline(Profile(user_id="u", task_text="Налоги"), catalog)
    assert ids(result) == ["no-topic-2", "no-topic-1"]
    assert all(r.url is None and r.next_step == "" for r in result)
