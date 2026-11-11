"""Минимальный интерфейс подбора материалов."""

import os
from pathlib import Path

import streamlit as st

from app.baseline import topic_baseline
from app.catalog import load_catalog
from app.schemas import Profile


def main():
    st.title("Подбор материалов")
    task_text = st.text_input("Что хотите решить?")
    if st.button("Подобрать"):
        data_dir = Path(os.environ.get("DATA_DIR", "data/sample"))
        try:
            catalog = load_catalog(data_dir / "catalog.csv")
        except (OSError, ValueError) as error:
            st.error(f"Не удалось загрузить каталог: {error}")
            return
        profile = Profile(user_id="local", task_text=task_text)
        st.session_state["recommendations"] = topic_baseline(profile, catalog, k=5)

    recommendations = st.session_state.get("recommendations", [])
    for recommendation in recommendations:
        with st.container(border=True):
            st.subheader(recommendation.title)
            price = "Платно" if recommendation.is_paid else "Бесплатно"
            st.caption(f"{recommendation.format} · {price}")
            st.write(recommendation.explanation)
            st.link_button("Открыть материал", recommendation.url)


if __name__ == "__main__":
    main()
