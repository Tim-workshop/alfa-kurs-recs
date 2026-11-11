"""Тесты разметки каталога правилами (tag_catalog)."""

from app.catalog import tag_catalog
from app.check_tags import load_config
from app.schemas import Material

CONFIG = load_config()


def make_material(**fields) -> Material:
    data = {
        "material_id": "m",
        "title": "Материал",
        "description": "Описание",
        "topic": "other",
        "format": "",
        "is_paid": False,
        "url": "https://example.com",
    }
    data.update(fields)
    return Material(**data)


def tag_one(material: Material) -> Material:
    return tag_catalog([material], CONFIG)[0]


def test_format_gives_depth():
    assert tag_one(make_material(format="Glossary")).depth == "quick"
    assert tag_one(make_material(format="Articles")).depth == "quick"
    assert tag_one(make_material(format="Calculators")).depth == "tool"
    assert tag_one(make_material(format="Documents")).depth == "tool"
    assert tag_one(make_material(format="Courses")).depth == "systematic"
    assert tag_one(make_material(format="Webinars")).depth == "systematic"


def test_format_wins_over_duration():
    material = make_material(format="Articles", duration_min=500)
    assert tag_one(material).depth == "quick"


def test_unknown_format_uses_duration_thresholds():
    cases = {
        1: "quick",
        15: "quick",
        16: "tool",
        90: "tool",
        91: "systematic",
    }
    for duration, expected in cases.items():
        for fmt in ["", "Videos"]:
            material = make_material(format=fmt, duration_min=duration)
            assert tag_one(material).depth == expected, (fmt, duration)


def test_no_format_and_no_duration_gives_none():
    assert tag_one(make_material(format="")).depth is None
    assert tag_one(make_material(format="Unknown")).depth is None


def test_filled_fields_are_not_overwritten():
    material = make_material(
        format="Courses",
        description="Как зарегистрировать ИП",
        depth="quick",
        stage="scale",
    )
    tagged = tag_one(material)
    assert tagged.depth == "quick"
    assert tagged.stage == "scale"


def test_original_list_is_not_changed():
    material = make_material(format="Courses", description="Франшиза")
    catalog = [material]
    tagged = tag_catalog(catalog, CONFIG)

    assert tagged is not catalog
    assert catalog[0].depth is None
    assert catalog[0].stage is None
    assert tagged[0].depth == "systematic"
    assert tagged[0].stage == "scale"


def test_keyword_in_description_gives_stage():
    cases = {
        "Как проверить спрос на свою идею": "idea",
        "Регистрация ИП и открытие расчётного счёта": "launch",
        "Реклама и маркетинг для роста продаж": "growth",
        "Как открыть филиал или продать франшизу": "scale",
    }
    for description, expected in cases.items():
        material = make_material(title="Материал", description=description)
        assert tag_one(material).stage == expected, description


def test_keyword_search_ignores_case_and_uses_title():
    material = make_material(title="ЭКСПОРТ ТОВАРОВ", description="Описание")
    assert tag_one(material).stage == "scale"


def test_stage_with_most_matches_wins():
    # одно слово idea, два слова growth
    material = make_material(description="Идея: найм сотрудников")
    assert tag_one(material).stage == "growth"


def test_stage_tie_goes_to_earlier_stage():
    # по одному совпадению у launch и growth -> launch
    material = make_material(description="Регистрация и реклама")
    assert tag_one(material).stage == "launch"


def test_no_keywords_gives_no_stage():
    material = make_material(title="Погода", description="Что надеть завтра")
    assert tag_one(material).stage is None


def test_short_keyword_matches_only_word_start():
    # "ип" не должно находиться внутри слова "типовой"
    material = make_material(title="Типовой", description="Пример")
    assert tag_one(material).stage is None


# ---------------------------------------------------------------------------
# Скоринг v1: recommend, explain, next_step
# ---------------------------------------------------------------------------

from pathlib import Path

from app.catalog import load_catalog
from app.explain import explain, next_step
from app.ranking import recommend
from app.schemas import Profile

SAMPLE_CATALOG = load_catalog(
    Path(__file__).resolve().parent.parent / "data" / "sample" / "catalog.csv"
)


def test_empty_profile_gets_five_free_materials():
    result = recommend(Profile(user_id="u_empty"), SAMPLE_CATALOG, k=5)

    free_in_sample = [m for m in SAMPLE_CATALOG if not m.is_paid]
    assert len(free_in_sample) >= 5
    assert len(result) == 5
    assert all(not item.is_paid for item in result)


def test_cold_start_adds_paid_when_free_is_not_enough():
    catalog = [
        make_material(material_id="free", is_paid=False, popularity=0.1),
        make_material(material_id="paid1", is_paid=True, popularity=0.9),
        make_material(material_id="paid2", is_paid=True, popularity=0.8),
    ]
    result = recommend(Profile(user_id="u"), catalog, k=3)
    assert [item.material_id for item in result] == ["free", "paid1", "paid2"]


def test_missing_stage_does_not_zero_the_score():
    # У материала нет стадии (и нет ключевых слов, чтобы её угадать),
    # у профиля стадия есть. Вес stage_match должен уйти на popularity.
    material = make_material(
        material_id="no_stage", title="Погода", description="Что надеть завтра",
        popularity=0.8,
    )
    profile = Profile(user_id="u", stage="launch")
    result = recommend(profile, [material], k=1)

    assert result[0].score == 1.0


def test_disabled_components_share_weight():
    # Материал со стадией, совпадающей с профилем, и popularity = максимум.
    material = make_material(
        material_id="m", stage="launch", popularity=0.5, title="Погода", description="Пример",
    )
    profile = Profile(user_id="u", stage="launch")
    # Включены только stage_match (1.0) и popularity (1.0) -> score 1.0.
    assert recommend(profile, [material], k=1)[0].score == 1.0

    other = make_material(material_id="m", stage="growth", popularity=0.5,
                          title="Погода", description="Пример")
    # stage_match = 0: score = 0.10 / (0.15 + 0.10) = 0.4.
    assert recommend(profile, [other], k=1)[0].score == 0.4


def _format_levels(recommendations) -> list:
    format_to_level = CONFIG["format_to_level"]
    return [format_to_level.get(item.format) for item in recommendations]


def test_profile_depth_changes_formats():
    task = "Налоги и финансы для ИП"
    quick = Profile(user_id="q", task_text=task, depth_by_topic={"default": "quick"})
    systematic = Profile(user_id="s", task_text=task, depth_by_topic={"default": "systematic"})

    quick_levels = _format_levels(recommend(quick, SAMPLE_CATALOG, k=5))
    systematic_levels = _format_levels(recommend(systematic, SAMPLE_CATALOG, k=5))

    assert quick_levels.count("quick") > systematic_levels.count("quick")
    assert systematic_levels.count("systematic") > quick_levels.count("systematic")


def test_topic_penalty_mixes_topics():
    # Шесть материалов темы "a" чуть популярнее трёх материалов темы "b".
    catalog = [make_material(material_id=f"a{i}", topic="a", popularity=1.0) for i in range(6)]
    catalog += [make_material(material_id=f"b{i}", topic="b", popularity=0.85) for i in range(3)]
    profile = Profile(user_id="u", stage="launch")

    result = recommend(profile, catalog, k=5)
    topics = {item.material_id[0] for item in result}
    assert topics == {"a", "b"}


def test_topic_penalty_on_sample():
    profile = Profile(user_id="u", task_text="Налоги, УСН и взносы для ИП")
    result = recommend(profile, SAMPLE_CATALOG, k=5)
    topic_by_id = {m.material_id: m.topic for m in SAMPLE_CATALOG}
    assert len({topic_by_id[item.material_id] for item in result}) > 1


def test_history_is_excluded():
    history = ["m10", "m04", "m07", "m17", "m01"]
    profile = Profile(user_id="u", history=history)
    result = recommend(profile, SAMPLE_CATALOG, k=5)
    assert len(result) == 5
    assert {item.material_id for item in result}.isdisjoint(history)


def test_explanation_and_next_step_are_filled():
    profiles = [
        Profile(user_id="empty"),
        Profile(user_id="task", task_text="Хочу разобраться с налогами для ИП"),
        Profile(user_id="full", stage="growth", task_text="Маркетплейсы и учёт",
                depth_by_topic={"default": "systematic"}, history=["m17"]),
    ]
    for profile in profiles:
        for item in recommend(profile, SAMPLE_CATALOG, k=5):
            for text in [item.explanation, item.next_step]:
                assert text.strip()
                assert text != "заглушка"


def test_explain_takes_two_largest_contributions():
    material = make_material(stage="launch", depth="tool")
    profile = Profile(user_id="u", stage="launch")
    components = {"task_relevance": 0.05, "stage_match": 0.3,
                  "depth_match": 0.2, "popularity": None}
    assert explain(components, material, profile) == (
        "Подходит для стадии: Запуск · Готовый инструмент, чтобы применить сразу"
    )
    nothing = {"task_relevance": 0.0, "stage_match": None, "depth_match": 0.0, "popularity": None}
    assert explain(nothing, material, profile) == "Материал по вашей теме"


def test_next_step_goes_to_next_depth():
    catalog = tag_catalog(SAMPLE_CATALOG, CONFIG)
    by_id = {m.material_id: m for m in catalog}
    profile = Profile(user_id="u")

    # m01 (taxes, quick) -> m02 (taxes, tool)
    assert next_step(by_id["m01"], catalog, profile) == (
        "Дальше: Калькулятор налога на УСН (Calculators)"
    )
    # Если m02 уже просмотрен, подходящего tool в taxes нет.
    seen = Profile(user_id="u", history=["m02"])
    assert next_step(by_id["m01"], catalog, seen) == "Дальше: другие материалы по теме «taxes»"
    # После systematic уровня нет.
    assert next_step(by_id["m03"], catalog, profile) == "Дальше: другие материалы по теме «taxes»"


def test_pricing_principles_is_not_launch():
    material = make_material(
        title="Принципы ценообразования",
        description="Как назначить цену на товар или услугу",
    )
    assert tag_one(material).stage != "launch"

    result = recommend(Profile(user_id="u", stage="launch"), [material], k=1)
    assert result[0].explanation != "Подходит для стадии: Запуск"
    assert "Запуск" not in result[0].explanation


def test_most_similar_candidate_gets_task_relevance_one():
    from app.ranking import task_relevance

    catalog = tag_catalog(SAMPLE_CATALOG, CONFIG)
    profile = Profile(user_id="u", task_text="Калькулятор налога на УСН", history=["m01"])
    candidates = [m for m in catalog if m.material_id not in profile.history]

    relevance = task_relevance(profile, catalog, candidates)

    assert set(relevance) == {m.material_id for m in candidates}
    best_id = max(relevance, key=relevance.get)
    assert best_id == "m02"
    assert relevance["m02"] == 1.0
    assert all(0.0 <= value <= 1.0 for value in relevance.values())


def test_task_relevance_is_off_when_nothing_is_similar():
    from app.ranking import task_relevance

    catalog = [make_material(material_id="a", title="ааа", description="ббб")]
    profile = Profile(user_id="u", task_text="zzz qqq")
    assert task_relevance(profile, catalog, catalog) is None
