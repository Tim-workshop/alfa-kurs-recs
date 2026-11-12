# Правила для агентов

## Стек
- Python 3.11, pandas, scikit-learn, pydantic v2, Streamlit, pytest.
- Версии зафиксированы в `requirements.txt`.

## Архитектура
- Один сервис Streamlit, порт 8501. Состояние — в `st.session_state`.
- Без FastAPI, без баз данных, без GPU и API-ключей.

## Контракт
- `app/schemas.py` и сигнатуры функций из контракта не менять:
  - `app/ranking.py`: `recommend(profile, catalog, k=5) -> list[Recommendation]`
  - `app/catalog.py`: `load_catalog(path) -> list[Material]`, `load_profiles(path) -> list[Profile]`
  - `app/baseline.py`: `topic_baseline(profile, catalog, k=5)`, `popularity_baseline(profile, catalog, k=5)` -> `list[Recommendation]`

## Данные
- Не читать и не коммитить `data/raw/`; для разработки — только `data/sample/`.

## Работа
- Трогать только файлы своей задачи.
- Перед запуском тестов: `pip install -r requirements.txt`. Пакеты вне `requirements.txt` не ставить.
- После изменений прогонять `pytest`; новый код — с тестами.
- Писать просто: понятный код важнее короткого.
- Оценка качества: `python evaluate.py --catalog <путь> --table`.
