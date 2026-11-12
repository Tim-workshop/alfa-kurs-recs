"""Интерфейс подбора материалов с необязательным онбордингом."""

import json
import os
from pathlib import Path

import streamlit as st

from app.baseline import topic_baseline
from app.catalog import load_catalog, load_profiles, tag_catalog
from app.ranking import recommend
from app.schemas import Profile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STAGES = {
    "Не выбрано": None, "Идея": "idea", "Запуск": "launch",
    "Рост": "growth", "Масштабирование": "scale",
}
DEPTHS = {
    "Не выбрано": None, "Быстрый ответ": "quick", "Инструмент": "tool",
    "Разобраться системно": "systematic",
}


def _optional(value):
    if value is None:
        return None
    value = value.strip()
    return None if value in ("", "Не выбрано") else value


def build_profile(user_id, task_text, stage, depth, history) -> Profile:
    """Собрать профиль независимо от Streamlit; принять подписи и коды выбора."""
    stage = _optional(stage)
    depth = _optional(depth)
    depth = DEPTHS.get(depth, depth)
    return Profile(
        user_id=user_id,
        task_text=_optional(task_text),
        stage=STAGES.get(stage, stage),
        depth_by_topic={"default": depth} if depth else {},
        history=history,
    )


def _project_path(path) -> Path:
    """Отклонить выход из проекта и data/raw, в том числе через симлинки."""
    path = Path(path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    resolved = path.resolve()
    if not resolved.is_relative_to(PROJECT_ROOT):
        raise ValueError("Путь должен находиться внутри папки проекта")
    raw = PROJECT_ROOT / "data" / "raw"
    if resolved.is_relative_to(raw) or path.absolute().is_relative_to(raw):
        raise ValueError("Использование data/raw запрещено")
    return resolved


@st.cache_data
def _load_catalog(catalog_path: str, config_path: str):
    catalog_path = _project_path(catalog_path)
    config_path = _project_path(config_path)
    with config_path.open(encoding="utf-8") as file:
        config = json.load(file)
    return tag_catalog(load_catalog(catalog_path), config)


@st.cache_data
def _load_profiles():
    return load_profiles(_project_path("data/profiles/profiles.csv"))


def _mark_viewed(material_id):
    if material_id not in st.session_state["viewed"]:
        st.session_state["viewed"].append(material_id)


def _reset_history():
    # Сбрасываются отметки сессии, исходная история тестового профиля сохраняется.
    st.session_state["viewed"] = []


def _sidebar_profile():
    mode = st.sidebar.radio(
        "Пользователь", ["Тестовый пользователь", "Новый пользователь"], key="user_mode",
    )
    selected = None
    if mode == "Тестовый пользователь":
        profiles = _load_profiles()
        if not profiles:
            st.sidebar.warning("Нет тестовых профилей")
            return None
        by_id = {profile.user_id: profile for profile in profiles}
        user_id = st.sidebar.selectbox("Профиль", list(by_id), key="test_user_id")
        selected = by_id[user_id]
        st.sidebar.write("Задача:", selected.task_text or "Не выбрано")
        stage_labels = {value: label for label, value in STAGES.items()}
        depth_labels = {value: label for label, value in DEPTHS.items()}
        st.sidebar.write("Стадия:", stage_labels.get(selected.stage, selected.stage))
        st.sidebar.write("Глубина:", {
            topic: depth_labels.get(depth, depth)
            for topic, depth in selected.depth_by_topic.items()
        } or "Не выбрано")
    else:
        user_id = "local"
        task_text = st.sidebar.text_input("Ваша задача", key="task_text")
        stage = st.sidebar.selectbox("Стадия", list(STAGES), key="stage")
        depth = st.sidebar.selectbox("Глубина", list(DEPTHS), key="depth")

    identity = (mode, user_id)
    if st.session_state.get("active_profile") != identity:
        st.session_state["active_profile"] = identity
        st.session_state["viewed"] = []
    st.sidebar.button("Сбросить историю", on_click=_reset_history)
    viewed = st.session_state["viewed"]
    if selected is not None:
        history = list(dict.fromkeys(selected.history + viewed))
        return selected.model_copy(update={"history": history})
    return build_profile(user_id, task_text, stage, depth, viewed)


def main():
    st.title("Подбор материалов")
    try:
        catalog_path = _project_path(os.path.join(
            os.environ.get("DATA_DIR", "data/sample"), "catalog.csv",
        ))
        # Проверяем до recommend: ranking самостоятельно читает этот же конфиг.
        config_path = _project_path(os.environ.get("RANKING_CONFIG", "config/ranking.json"))
        catalog = _load_catalog(str(catalog_path), str(config_path))
        profile = _sidebar_profile()
    except (OSError, ValueError) as error:
        st.error(f"Не удалось загрузить данные: {error}")
        return
    if profile is None:
        return

    solution = st.radio(
        "Рекомендации", ["Наше решение", "Бейзлайн по теме"], key="solution",
    )
    rank = recommend if solution == "Наше решение" else topic_baseline
    st.session_state["recommendations"] = rank(profile, catalog, k=5)
    by_id = {material.material_id: material for material in catalog}
    for recommendation in st.session_state["recommendations"]:
        with st.container(border=True):
            st.subheader(recommendation.title)
            price = "Платный" if recommendation.is_paid else "Бесплатный"
            st.caption(f"{recommendation.format} · {price}")
            material = by_id[recommendation.material_id]
            if material.topic:
                st.write(material.topic)
            if material.description:
                st.write(material.description)
            st.write(recommendation.explanation)
            if recommendation.next_step:
                st.write(recommendation.next_step)
            if recommendation.url:
                st.link_button("Открыть материал", recommendation.url)
            st.button(
                "Посмотрел", key=f"view_{recommendation.material_id}",
                on_click=_mark_viewed, args=(recommendation.material_id,),
            )


if __name__ == "__main__":
    main()
