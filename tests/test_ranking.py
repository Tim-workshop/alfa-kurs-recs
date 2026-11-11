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
