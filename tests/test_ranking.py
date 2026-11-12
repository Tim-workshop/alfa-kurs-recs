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


# ---------------------------------------------------------------------------
# Материалы без темы, описания и ссылки
# ---------------------------------------------------------------------------

from app.ranking import query_topic

CSV_HEADER = (
    "material_id,title,description,topic,format,is_paid,url,"
    "duration_min,stage,level,depth,popularity\n"
)


def test_load_catalog_reads_empty_topic_description_url(tmp_path):
    path = tmp_path / "catalog.csv"
    path.write_text(
        CSV_HEADER
        + "x1,Без темы,,,Articles,1,,10,,,,0.5\n"
        + "x2,С темой,Описание,taxes,Articles,0,https://example.com,,,,,\n"
        + "x3,Пробелы,  ,  ,Articles,true,  ,,,,,\n",
        encoding="utf-8",
    )
    catalog = load_catalog(path)
    by_id = {m.material_id: m for m in catalog}

    assert by_id["x1"].topic is None
    assert by_id["x1"].description is None
    assert by_id["x1"].url is None
    assert by_id["x1"].is_paid is True
    assert by_id["x2"].is_paid is False
    assert by_id["x2"].topic == "taxes"
    assert by_id["x3"].topic is None
    assert by_id["x3"].description is None
    assert by_id["x3"].url is None
    assert by_id["x3"].is_paid is True


def test_sample_has_materials_without_topic():
    without_topic = [m for m in SAMPLE_CATALOG if m.topic is None]
    assert len(without_topic) >= 2
    assert all(m.description is None for m in without_topic)


def test_recommend_works_with_materials_without_topic():
    profiles = [
        Profile(user_id="empty"),
        Profile(user_id="task", task_text="Как открыть расчётный счёт"),
        Profile(user_id="stage", stage="launch", depth_by_topic={"default": "tool"}),
    ]
    for profile in profiles:
        result = recommend(profile, SAMPLE_CATALOG, k=5)
        assert len(result) == 5


def test_no_topic_is_not_a_repeat():
    # Три материала без темы чуть популярнее материалов с темой:
    # штраф к ним не применяется, поэтому они все попадают в выдачу.
    catalog = [make_material(material_id=f"n{i}", topic=None, popularity=1.0) for i in range(3)]
    catalog += [make_material(material_id=f"a{i}", topic="a", popularity=0.95) for i in range(3)]
    profile = Profile(user_id="u", stage="launch")

    result = recommend(profile, catalog, k=4)
    ids = [item.material_id for item in result]
    assert ids[:3] == ["n0", "n1", "n2"]
    assert len(ids) == 4


def test_next_step_for_material_without_topic():
    catalog = tag_catalog(SAMPLE_CATALOG, CONFIG)
    by_id = {m.material_id: m for m in catalog}
    assert next_step(by_id["m21"], catalog, Profile(user_id="u")) == (
        "Дальше: другие материалы по вашей задаче"
    )


def test_material_without_description_is_found_by_title():
    profile = Profile(user_id="u", task_text="Чек-лист проверки контрагента")
    result = recommend(profile, SAMPLE_CATALOG, k=1)
    assert result[0].material_id == "m22"


def test_query_topic_returns_topic_of_most_similar_material():
    profile = Profile(user_id="u", task_text="Калькулятор налога на УСН")
    assert query_topic(profile, SAMPLE_CATALOG) == "taxes"


def test_query_topic_skips_materials_without_topic():
    # Самый похожий материал без темы — берём тему следующего по сходству.
    catalog = [
        make_material(material_id="none", title="Расчётный счёт", description=None, topic=None),
        make_material(material_id="bank", title="Открыть счёт в банке", topic="banking"),
        make_material(material_id="hr", title="Найм сотрудников", topic="hr"),
    ]
    profile = Profile(user_id="u", task_text="Расчётный счёт")
    assert query_topic(profile, catalog) == "banking"


def test_query_topic_none_for_empty_task():
    assert query_topic(Profile(user_id="u"), SAMPLE_CATALOG) is None
    assert query_topic(Profile(user_id="u", task_text=""), SAMPLE_CATALOG) is None


def test_query_topic_none_when_nothing_is_similar():
    catalog = [make_material(material_id="a", title="ааа", description="ббб", topic="t")]
    assert query_topic(Profile(user_id="u", task_text="zzz qqq"), catalog) is None


# ---------------------------------------------------------------------------
# Глубина из текста задачи, платные материалы, нет совпадения
# ---------------------------------------------------------------------------

from app.ranking import depth_from_text
from app.explain import NO_MATCH_TEXT


def test_depth_from_text_template_gives_tool():
    assert depth_from_text("Нужен шаблон договора", CONFIG) == "tool"
    assert depth_from_text("Что такое УСН, кратко", CONFIG) == "quick"
    assert depth_from_text("Хочу системно изучить финансы с нуля", CONFIG) == "systematic"
    assert depth_from_text("Открыть кофейню", CONFIG) is None
    assert depth_from_text(None, CONFIG) is None


def test_depth_from_text_tie_goes_to_quick():
    # по одному совпадению у quick ("кратко") и tool ("шаблон")
    assert depth_from_text("Кратко про шаблон", CONFIG) == "quick"


def _depth_explanation_material():
    # Одинаковые тексты и популярность: различается только формат (глубина).
    return [
        make_material(material_id="quick", title="Нужен шаблон", format="Articles",
                      popularity=0.5, topic="a"),
        make_material(material_id="tool", title="Нужен шаблон", format="Documents",
                      popularity=0.5, topic="b"),
    ]


def test_text_depth_is_used_without_explicit_depth():
    # Задача со словом "шаблон": глубина tool, материал формата Documents выше.
    profile = Profile(user_id="u", task_text="Нужен шаблон")
    result = recommend(profile, _depth_explanation_material(), k=2)
    assert result[0].material_id == "tool"


def test_explicit_depth_wins_over_text():
    profile = Profile(user_id="u", task_text="Нужен шаблон", depth_by_topic={"default": "quick"})
    result = recommend(profile, _depth_explanation_material(), k=2)
    assert result[0].material_id == "quick"


def _paid_catalog():
    return [
        make_material(material_id="free1", topic="taxes", popularity=0.5),
        make_material(material_id="free2", topic="taxes", popularity=0.5),
        make_material(material_id="free3", topic="taxes", popularity=0.4),
        make_material(material_id="other", topic="hr", popularity=0.5),
        make_material(material_id="paid", topic="taxes", is_paid=True, popularity=1.0),
        make_material(material_id="paid_none", topic=None, is_paid=True, popularity=1.0),
    ]


def _ids(profile, catalog, k=10):
    return [item.material_id for item in recommend(profile, catalog, k=k)]


def test_paid_is_hidden_without_history():
    ids = _ids(Profile(user_id="u", stage="launch"), _paid_catalog())
    assert "paid" not in ids
    assert "paid_none" not in ids


def test_paid_is_hidden_after_one_free_or_other_topic():
    one = Profile(user_id="u", stage="launch", history=["free1", "other"])
    assert "paid" not in _ids(one, _paid_catalog())


def test_paid_is_shown_after_two_free_in_topic():
    profile = Profile(user_id="u", stage="launch", history=["free1", "free2"])
    ids = _ids(profile, _paid_catalog())
    assert "paid" in ids
    # без темы — только при systematic
    assert "paid_none" not in ids


def test_paid_is_shown_for_systematic_depth():
    explicit = Profile(user_id="u", depth_by_topic={"taxes": "systematic"})
    ids = _ids(explicit, _paid_catalog())
    assert "paid" in ids
    # глубина задана только для taxes, для материала без темы её нет
    assert "paid_none" not in ids

    from_text = Profile(user_id="u", task_text="Хочу системно изучить налоги с нуля")
    assert "paid" in _ids(from_text, _paid_catalog())


def test_paid_without_topic_only_for_systematic():
    for depth in ["quick", "tool"]:
        profile = Profile(user_id="u", depth_by_topic={"default": depth},
                          history=["free1", "free2"])
        assert "paid_none" not in _ids(profile, _paid_catalog()), depth

    systematic = Profile(user_id="u", depth_by_topic={"default": "systematic"})
    assert "paid_none" in _ids(systematic, _paid_catalog())


def test_paid_explanation_has_no_sales_words():
    profile = Profile(user_id="u", depth_by_topic={"default": "systematic"})
    for item in recommend(profile, SAMPLE_CATALOG, k=10):
        if item.is_paid:
            text = item.explanation.lower()
            assert "куп" not in text and "скидк" not in text


def test_paid_rule_on_sample():
    # без истории и без systematic платных в выдаче нет
    profile = Profile(user_id="u", task_text="Налоги для ИП, нужен калькулятор")
    assert all(not item.is_paid for item in recommend(profile, SAMPLE_CATALOG, k=5))


import pytest

# Пороги «нет совпадения» для тестов. Рабочие значения в config/ranking.json
# подбираются на реальном каталоге и от тестов не зависят.
TEST_MIN_RAW_RELEVANCE = 0.1
TEST_MIN_TOPIC_RELEVANCE = 0.05


def _set_no_match_config(tmp_path, monkeypatch, min_raw, min_topic):
    """Временный конфиг с заданными порогами; подключается через RANKING_CONFIG."""
    import json

    from app.ranking import DEFAULT_CONFIG_PATH

    config = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    config["no_match"] = {"min_raw_relevance": min_raw, "min_topic_relevance": min_topic}
    # Конфиг кэшируется по пути, поэтому у каждого набора порогов свой файл.
    path = tmp_path / f"ranking_{min_raw}_{min_topic}.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("RANKING_CONFIG", str(path))


@pytest.fixture
def no_match_config(tmp_path, monkeypatch):
    """Тестовые пороги «нет совпадения» вместо рабочих."""
    _set_no_match_config(
        tmp_path, monkeypatch, TEST_MIN_RAW_RELEVANCE, TEST_MIN_TOPIC_RELEVANCE
    )


def test_no_match_starts_with_close_topic(no_match_config):
    profile = Profile(user_id="u", task_text="Рыбалка", stage="launch")
    result = recommend(profile, SAMPLE_CATALOG, k=5)

    assert len(result) == 5
    assert result[0].explanation.startswith("Точного совпадения нет")
    assert result[0].explanation.startswith(NO_MATCH_TEXT)
    for item in result[1:]:
        assert not item.explanation.startswith("Точного совпадения нет")


def test_no_match_gives_popular_materials_of_query_topic(tmp_path, monkeypatch):
    from app.ranking import _raw_similarities

    catalog = [
        make_material(material_id="a_low", title="Найм сотрудников", topic="a", popularity=0.2),
        make_material(material_id="a_high", title="Найм персонала", topic="a", popularity=0.6),
        make_material(material_id="a_seen", title="Найм", topic="a", popularity=1.0),
        make_material(material_id="b", title="Погода", topic="b", popularity=0.9),
    ]
    profile = Profile(user_id="u", task_text="Наём", history=["a_seen"])
    raw = _raw_similarities(profile, catalog, catalog)
    assert 0.1 < max(raw.values()) < 0.5
    assert query_topic(profile, catalog) == "a"

    # С тестовым порогом 0.1 сходства хватает — обычная выдача.
    _set_no_match_config(
        tmp_path, monkeypatch, TEST_MIN_RAW_RELEVANCE, TEST_MIN_TOPIC_RELEVANCE
    )
    assert not recommend(profile, catalog, k=3)[0].explanation.startswith(NO_MATCH_TEXT)

    # Порог берётся из config: поднимаем его, и правило срабатывает.
    _set_no_match_config(tmp_path, monkeypatch, 0.5, TEST_MIN_TOPIC_RELEVANCE)

    result = recommend(profile, catalog, k=3)
    # Сначала популярные непросмотренные материалы темы "a", потом добор.
    assert [item.material_id for item in result] == ["a_high", "a_low", "b"]
    assert result[0].explanation == f"{NO_MATCH_TEXT} «a»"


def test_no_match_without_topic_gives_popular(no_match_config):
    profile = Profile(user_id="u", task_text="zzz qqq")
    result = recommend(profile, SAMPLE_CATALOG, k=5)
    assert len(result) == 5
    assert result[0].explanation == NO_MATCH_POPULAR_TEXT
    assert all(not item.is_paid for item in result)


# ---------------------------------------------------------------------------
# «Нет совпадения»: режимы «близкая тема» и «популярное»
# ---------------------------------------------------------------------------

from app.explain import NO_MATCH_POPULAR_TEXT
from app.ranking import MODE_CLOSE_TOPIC, MODE_NORMAL, MODE_POPULAR, match_mode


def _no_match_catalog():
    return [
        make_material(material_id="a_low", title="Найм сотрудников", topic="a", popularity=0.2),
        make_material(material_id="a_high", title="Найм персонала", topic="a", popularity=0.6),
        make_material(material_id="seen", title="Погода летом", topic="b", popularity=1.0),
        make_material(material_id="b", title="Погода", topic="b", popularity=0.9),
    ]


def test_no_match_config_has_both_thresholds():
    from app.ranking import get_config

    # Значения подбираются на реальном каталоге, поэтому проверяем только
    # наличие порогов и их порядок.
    no_match = get_config()["no_match"]
    assert "min_raw_relevance" in no_match
    assert "min_topic_relevance" in no_match
    assert no_match["min_topic_relevance"] <= no_match["min_raw_relevance"]


def test_no_match_close_topic_mode(tmp_path, monkeypatch):
    catalog = _no_match_catalog()
    profile = Profile(user_id="u", task_text="Наём", history=["seen"])
    max_similarity, _ = match_mode(profile, catalog)
    assert 0.1 < max_similarity < 0.5

    # Сходство между порогами — популярное по близкой теме "a".
    _set_no_match_config(tmp_path, monkeypatch, min_raw=0.5, min_topic=0.05)
    assert match_mode(profile, catalog)[1] == MODE_CLOSE_TOPIC
    result = recommend(profile, catalog, k=3)
    assert [item.material_id for item in result] == ["a_high", "a_low", "b"]
    assert result[0].explanation == f"{NO_MATCH_TEXT} «a»"


def test_no_match_popular_mode(tmp_path, monkeypatch):
    catalog = _no_match_catalog()
    profile = Profile(user_id="u", task_text="Наём", history=["seen"])

    # Сходство ниже обоих порогов — популярное по всему каталогу, тема не важна.
    _set_no_match_config(tmp_path, monkeypatch, min_raw=0.9, min_topic=0.5)
    assert match_mode(profile, catalog)[1] == MODE_POPULAR
    result = recommend(profile, catalog, k=3)
    # Самый популярный "seen" уже просмотрен — его нет.
    assert [item.material_id for item in result] == ["b", "a_high", "a_low"]
    assert result[0].explanation == NO_MATCH_POPULAR_TEXT
    assert "«" not in result[0].explanation
    for item in result[1:]:
        assert not item.explanation.startswith("Точного совпадения нет")


def test_no_match_popular_mode_on_sample(no_match_config):
    # "zzz qqq" ни на что не похоже: сходство 0 < min_topic_relevance.
    profile = Profile(user_id="u", task_text="zzz qqq")
    max_similarity, mode = match_mode(profile, SAMPLE_CATALOG)
    assert max_similarity == 0.0
    assert mode == MODE_POPULAR


def test_match_mode_normal_and_without_task(no_match_config):
    profile = Profile(user_id="u", task_text="Налоги для ИП, нужен калькулятор")
    assert match_mode(profile, SAMPLE_CATALOG)[1] == MODE_NORMAL
    assert match_mode(Profile(user_id="u"), SAMPLE_CATALOG) == (None, MODE_NORMAL)


def test_check_query_prints_only_query_similarity_and_mode(capsys, no_match_config):
    from app.check_query import main

    path = Path(__file__).resolve().parent.parent / "data" / "sample" / "catalog.csv"
    assert main([str(path), "zzz qqq", "Рыбалка"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0] == f"zzz qqq\t0.000\t{MODE_POPULAR}"
    assert lines[1].startswith("Рыбалка\t")
    assert lines[1].endswith(f"\t{MODE_CLOSE_TOPIC}")
    # Никаких названий материалов.
    output = "\n".join(lines)
    for material in SAMPLE_CATALOG:
        assert material.title not in output


def test_check_query_without_queries_prints_usage(capsys):
    from app.check_query import main

    assert main(["catalog.csv"]) == 1
    assert "Использование" in capsys.readouterr().out


# --- Стадия по теме (topic_to_stage) как запасное правило ---


@pytest.fixture
def topic_stage_config(tmp_path, monkeypatch):
    """Тестовый topic_to_stage; рабочий словарь в config/ranking.json заполняет команда."""
    import json

    from app.ranking import DEFAULT_CONFIG_PATH, get_config

    config = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    config["topic_to_stage"] = {
        "Налоги": "launch",
        "Маркетинг": "growth",
        "Разное": "any",
    }
    path = tmp_path / "ranking_topic_to_stage.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("RANKING_CONFIG", str(path))
    return get_config()


def test_keyword_stage_wins_over_topic(topic_stage_config):
    material = make_material(title="Как масштабировать бизнес", topic="Налоги")
    assert tag_catalog([material], topic_stage_config)[0].stage == "scale"


def test_stage_from_topic_without_keywords(topic_stage_config):
    material = make_material(topic="Маркетинг")
    assert tag_catalog([material], topic_stage_config)[0].stage == "growth"


def test_any_or_unknown_topic_gives_no_stage(topic_stage_config):
    any_topic = make_material(topic="Разное")
    unknown_topic = make_material(topic="Неизвестная тема")
    tagged = tag_catalog([any_topic, unknown_topic], topic_stage_config)
    assert [item.stage for item in tagged] == [None, None]


def test_material_without_topic_gives_no_stage(topic_stage_config):
    material = make_material(topic=None)
    assert tag_catalog([material], topic_stage_config)[0].stage is None


def test_explicit_stage_is_not_replaced_by_topic(topic_stage_config):
    material = make_material(topic="Маркетинг", stage="idea")
    assert tag_catalog([material], topic_stage_config)[0].stage == "idea"


# --- «Нет совпадения»: режим по смысловым словам (match_stopwords) ---

# Свой список служебных слов: рабочий в config/ranking.json правит команда.
TEST_MATCH_STOPWORDS = ["как", "выбрать", "что", "и", "для", "мне"]


def _set_match_config(tmp_path, monkeypatch, stopwords, min_raw, min_topic):
    """Временный конфиг со своими служебными словами и порогами."""
    import json

    from app.ranking import DEFAULT_CONFIG_PATH

    config = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    config["match_stopwords"] = stopwords
    config["no_match"] = {"min_raw_relevance": min_raw, "min_topic_relevance": min_topic}
    # Конфиг кэшируется по пути, поэтому у каждого варианта свой файл.
    path = tmp_path / f"ranking_match_{len(stopwords)}_{min_raw}_{min_topic}.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("RANKING_CONFIG", str(path))


def test_match_text_drops_whole_stopwords_ignoring_case():
    from app.ranking import match_text

    config = {"match_stopwords": TEST_MATCH_STOPWORDS}
    assert match_text("Как выбрать налоговый режим", config) == "налоговый режим"
    assert match_text("КАК выбрать: налоговый режим!", config) == ": налоговый режим!"
    # Целые слова: «как» и «что» не вырезаются из «какой» и «чтобы».
    assert match_text("какой режим, чтобы платить", config) == "какой режим, чтобы платить"
    # Слово с дефисом — одно слово, «что-то» не удаляется.
    assert match_text("что-то для ИП", config) == "что-то ИП"
    # Только служебные слова — исходный текст.
    assert match_text("Как и что?", config) == "Как и что?"
    assert match_text(None, config) is None
    assert match_text("налоги", {}) == "налоги"


def test_how_to_choose_prefix_does_not_change_mode(tmp_path, monkeypatch):
    full = Profile(user_id="u", task_text="Как выбрать налоговый режим")
    short = Profile(user_id="u", task_text="налоговый режим")

    # Без служебных слов сходство с префиксом другое.
    _set_match_config(tmp_path, monkeypatch, [], 0.1, 0.05)
    full_similarity = match_mode(full, SAMPLE_CATALOG)[0]
    short_similarity = match_mode(short, SAMPLE_CATALOG)[0]
    assert full_similarity != short_similarity

    # Порог между двумя значениями: без очистки режимы бы разошлись.
    threshold = (full_similarity + short_similarity) / 2
    _set_match_config(tmp_path, monkeypatch, [], threshold, 0.0)
    assert match_mode(full, SAMPLE_CATALOG)[1] != match_mode(short, SAMPLE_CATALOG)[1]

    # Со служебными словами «как выбрать» на режим не влияет.
    _set_match_config(tmp_path, monkeypatch, TEST_MATCH_STOPWORDS, threshold, 0.0)
    assert match_mode(full, SAMPLE_CATALOG) == match_mode(short, SAMPLE_CATALOG)
    assert match_mode(full, SAMPLE_CATALOG)[0] == pytest.approx(short_similarity)


def test_only_stopwords_query_does_not_fail(tmp_path, monkeypatch):
    _set_match_config(tmp_path, monkeypatch, TEST_MATCH_STOPWORDS, 0.1, 0.05)
    profile = Profile(user_id="u", task_text="Как и что мне?")
    max_similarity, mode = match_mode(profile, SAMPLE_CATALOG)

    # Смысловых слов нет — сходство по исходному тексту.
    _set_match_config(tmp_path, monkeypatch, [], 0.1, 0.05)
    assert match_mode(profile, SAMPLE_CATALOG) == (max_similarity, mode)

    _set_match_config(tmp_path, monkeypatch, TEST_MATCH_STOPWORDS, 0.1, 0.05)
    assert len(recommend(profile, SAMPLE_CATALOG, k=5)) == 5


def test_stopwords_do_not_change_ranking(tmp_path, monkeypatch):
    from app.ranking import task_relevance

    profile = Profile(user_id="u", task_text="Как выбрать налоговый режим для ИП")

    # Низкие пороги: в обоих случаях обычный режим, сравниваем само ранжирование.
    _set_match_config(tmp_path, monkeypatch, [], 0.01, 0.0)
    assert match_mode(profile, SAMPLE_CATALOG)[1] == MODE_NORMAL
    without_stopwords = recommend(profile, SAMPLE_CATALOG, k=5)
    relevance_before = task_relevance(profile, SAMPLE_CATALOG, SAMPLE_CATALOG)

    _set_match_config(tmp_path, monkeypatch, TEST_MATCH_STOPWORDS, 0.01, 0.0)
    assert match_mode(profile, SAMPLE_CATALOG)[1] == MODE_NORMAL
    with_stopwords = recommend(profile, SAMPLE_CATALOG, k=5)

    assert with_stopwords == without_stopwords
    assert task_relevance(profile, SAMPLE_CATALOG, SAMPLE_CATALOG) == relevance_before


def test_check_query_prints_cleaned_similarity(capsys, tmp_path, monkeypatch):
    from app.check_query import main

    _set_match_config(tmp_path, monkeypatch, TEST_MATCH_STOPWORDS, 0.1, 0.05)
    expected = match_mode(Profile(user_id="u", task_text="налоговый режим"), SAMPLE_CATALOG)[0]

    path = Path(__file__).resolve().parent.parent / "data" / "sample" / "catalog.csv"
    assert main([str(path), "Как выбрать налоговый режим"]) == 0
    line = capsys.readouterr().out.strip()
    assert line.startswith(f"Как выбрать налоговый режим\t{expected:.3f}\t")


def test_match_stopwords_in_config():
    from app.ranking import get_config

    stopwords = get_config()["match_stopwords"]
    assert "как" in stopwords and "выбрать" in stopwords
    assert all(word == word.lower() for word in stopwords)
