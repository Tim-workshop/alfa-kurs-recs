import pytest
from streamlit.testing.v1 import AppTest

from app import ui
from app.catalog import load_catalog
from app.schemas import Profile, Recommendation


@pytest.mark.parametrize("empty", [None, "", "   ", "Не выбрано"])
def test_empty_onboarding(empty):
    profile = ui.build_profile("new", empty, empty, empty, [])
    assert profile.user_id == "new"
    assert profile.task_text is None
    assert profile.stage is None
    assert profile.depth_by_topic == {}
    assert profile.history == []


def test_build_profile_maps_labels_and_preserves_history():
    history = ["m03", "m01", "m03"]
    profile = ui.build_profile("new", "  Задача  ", "Запуск", "Инструмент", history)
    assert profile.task_text == "Задача"
    assert profile.stage == "launch"
    assert profile.depth_by_topic == {"default": "tool"}
    assert profile.history == history


def test_build_profile_accepts_codes():
    profile = ui.build_profile("new", None, "growth", "systematic", [])
    assert profile.stage == "growth"
    assert profile.depth_by_topic == {"default": "systematic"}


@pytest.mark.parametrize("path", ["../catalog.csv", "data/raw/catalog.csv"])
def test_paths_outside_project_or_raw_are_rejected(path):
    with pytest.raises(ValueError):
        ui._project_path(path)


def run_ui():
    from app.ui import main
    main()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "data/sample")
    monkeypatch.setenv("RANKING_CONFIG", "config/ranking.json")
    # Разработка использует только sample, тестовые профили не читаем с диска.
    monkeypatch.setattr(ui, "_load_profiles", lambda: [
        Profile(user_id="first", task_text="Налоги", stage="launch",
                depth_by_topic={"default": "tool"}, history=["m01"]),
        Profile(user_id="second", history=["m02"]),
    ])
    return AppTest.from_function(run_ui, default_timeout=20)


def test_ui_view_reset_switch_profile_and_solution(app):
    app.run()
    assert not app.exception
    assert "m01" not in [r.material_id for r in app.session_state["recommendations"]]
    viewed = app.session_state["recommendations"][0].material_id
    app.button(key=f"view_{viewed}").click().run()
    assert app.session_state["viewed"] == [viewed]
    assert viewed not in [r.material_id for r in app.session_state["recommendations"]]
    app.radio(key="solution").set_value("Бейзлайн по теме").run()
    assert app.session_state["viewed"] == [viewed]
    assert all(r.next_step == "" for r in app.session_state["recommendations"])
    app.selectbox(key="test_user_id").set_value("second").run()
    assert app.session_state["viewed"] == []
    assert "m02" not in [r.material_id for r in app.session_state["recommendations"]]
    viewed = app.session_state["recommendations"][0].material_id
    app.button(key=f"view_{viewed}").click().run()
    next(button for button in app.button if button.label == "Сбросить историю").click().run()
    assert app.session_state["viewed"] == []
    app.radio(key="user_mode").set_value("Новый пользователь").run()
    assert not app.exception
    app.selectbox(key="stage").set_value("Запуск").run()
    app.selectbox(key="depth").set_value("Инструмент").run()
    assert not app.exception


def test_cards_use_result_text_and_hide_missing_fields(app, monkeypatch):
    catalog = load_catalog(ui.PROJECT_ROOT / "data/sample/catalog.csv")
    material = catalog[0].model_copy(update={"topic": None, "description": None, "url": None})
    monkeypatch.setattr(ui, "_load_catalog", lambda *args: [material])
    recommendation = Recommendation(
        material_id=material.material_id, title=material.title, format=material.format,
        is_paid=True, url=None, score=0.1234567,
        explanation="Объяснение из результата", next_step="Шаг из результата",
    )
    monkeypatch.setattr(ui, "recommend", lambda *args, **kwargs: [recommendation])
    app.run()
    assert not app.exception
    text = "\n".join(element.value for element in app.markdown)
    assert recommendation.explanation in text
    assert recommendation.next_step in text
    assert "None" not in text
    assert str(recommendation.score) not in text
    assert app.caption[0].value == f"{material.format} · Платный"
    assert len(app.get("link_button")) == 0


@pytest.mark.parametrize("variable", ["DATA_DIR", "RANKING_CONFIG"])
def test_ui_rejects_external_environment_paths_before_reading(app, monkeypatch, variable):
    monkeypatch.setenv(variable, str(ui.PROJECT_ROOT.parent / "outside"))
    def forbidden(*args):
        pytest.fail("Чтение данных при недопустимом пути")
    monkeypatch.setattr(ui, "_load_catalog", forbidden)
    app.run()
    assert not app.exception
    assert "внутри папки проекта" in app.error[0].value


def test_cached_catalog_is_tagged(monkeypatch):
    monkeypatch.setenv("RANKING_CONFIG", "config/ranking.json")
    catalog = ui._load_catalog(
        str(ui.PROJECT_ROOT / "data/sample/catalog.csv"),
        str(ui.PROJECT_ROOT / "config/ranking.json"),
    )
    assert catalog
    assert all(material.depth is not None for material in catalog)
    assert catalog[0].format == "Articles"


@pytest.mark.parametrize("mode", ["Тестовый пользователь", "Новый пользователь"])
@pytest.mark.parametrize("solution", ["Наше решение", "Бейзлайн по теме"])
def test_five_cards_and_viewed_removal_in_each_mode(app, mode, solution):
    app.run()
    app.radio(key="user_mode").set_value(mode).run()
    app.radio(key="solution").set_value(solution).run()
    assert not app.exception
    assert not app.error
    assert len(app.subheader) == 5
    viewed = app.session_state["recommendations"][0].material_id
    app.button(key=f"view_{viewed}").click().run()
    assert not app.exception
    assert len(app.subheader) == 5
    assert viewed not in [r.material_id for r in app.session_state["recommendations"]]


def test_unit_economics_first_card_and_different_baseline(app):
    app.run()
    app.radio(key="user_mode").set_value("Новый пользователь").run()
    app.text_input(key="task_text").set_value("Юнит-экономика").run()
    assert app.selectbox(key="stage").value == "Не выбрано"
    assert app.selectbox(key="depth").value == "Не выбрано"
    ours = app.session_state["recommendations"]
    assert not app.exception
    assert len(app.subheader) == 5
    assert app.subheader[0].value == "Юнит-экономика за 15 минут"
    assert "Похоже на вашу задачу" in ours[0].explanation
    assert ours[0].explanation in "\n".join(element.value for element in app.markdown)
    app.radio(key="solution").set_value("Бейзлайн по теме").run()
    assert not app.exception
    assert len(app.subheader) == 5
    assert [r.material_id for r in ours] != [
        r.material_id for r in app.session_state["recommendations"]
    ]


def test_unrelated_task_displays_no_exact_match(app):
    app.run()
    app.radio(key="user_mode").set_value("Новый пользователь").run()
    app.text_input(key="task_text").set_value("рецепт борща").run()
    assert not app.exception
    assert len(app.subheader) == 5
    first = app.session_state["recommendations"][0]
    assert first.explanation.startswith("Точного совпадения нет")
    assert first.explanation in "\n".join(element.value for element in app.markdown)
