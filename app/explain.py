"""Тексты объяснений и следующего шага для рекомендаций."""

from typing import Optional

from app.schemas import Material, Profile

STAGE_NAMES = {
    "idea": "Идея",
    "launch": "Запуск",
    "growth": "Рост",
    "scale": "Масштабирование",
}

DEPTH_TEXTS = {
    "quick": "Короткий формат под точечный вопрос",
    "tool": "Готовый инструмент, чтобы применить сразу",
    "systematic": "Чтобы разобраться в теме системно",
}

# Цепочка уровней: после quick идёт tool, после tool — systematic.
NEXT_DEPTH = {"quick": "tool", "tool": "systematic"}

COLD_START_TEXT = "Хорошее начало: короткий бесплатный материал"
FALLBACK_TEXT = "Материал по вашей теме"
NO_TOPIC_NEXT_STEP = "Дальше: другие материалы по вашей задаче"
NO_MATCH_TEXT = "Точного совпадения нет, вот близкое по теме"
NO_MATCH_POPULAR_TEXT = "Точного совпадения нет. Вот что чаще всего полезно предпринимателям"


def is_cold_start(profile: Profile) -> bool:
    """Холодный старт: о пользователе не знаем ни задачи, ни стадии, ни глубины."""
    return not profile.task_text and not profile.stage and not profile.depth_by_topic


def _component_text(name: str, material: Material) -> Optional[str]:
    if name == "task_relevance":
        return "Похоже на вашу задачу"
    if name == "stage_match":
        stage_name = STAGE_NAMES.get(material.stage)
        return f"Подходит для стадии: {stage_name}" if stage_name else None
    if name == "depth_match":
        return DEPTH_TEXTS.get(material.depth)
    if name == "popularity":
        return "Популярно у предпринимателей"
    return None


def explain(components: dict, material: Material, profile: Profile) -> str:
    """Короткое объяснение, почему материал попал в выдачу.

    components — вклад каждой компоненты в score: {имя: вес × значение}.
    Выключенная компонента — None или отсутствует в словаре.
    Берём две компоненты с наибольшим положительным вкладом.
    """
    if is_cold_start(profile) and not material.is_paid and material.depth == "quick":
        return COLD_START_TEXT

    positive = []
    for name, contribution in components.items():
        if contribution is not None and contribution > 0:
            positive.append((contribution, name))
    # Сортируем по вкладу, при равенстве — по порядку в словаре (sorted устойчив).
    positive.sort(key=lambda item: item[0], reverse=True)

    texts = []
    for _, name in positive:
        text = _component_text(name, material)
        if text:
            texts.append(text)
        if len(texts) == 2:
            break

    if not texts:
        return FALLBACK_TEXT
    return " · ".join(texts)


def no_match_explanation(topic: Optional[str]) -> str:
    """Объяснение первого материала, когда на задачу нет похожих материалов."""
    if topic:
        return f"{NO_MATCH_TEXT} «{topic}»"
    return NO_MATCH_TEXT


def no_match_popular_explanation() -> str:
    """Объяснение первого материала, когда задача не похожа даже на тему каталога."""
    return NO_MATCH_POPULAR_TEXT


def next_step(material: Material, catalog: list[Material], profile: Profile) -> str:
    """Подсказать материал следующего уровня глубины в той же теме."""
    # Без темы не из чего строить цепочку уровней.
    if not material.topic:
        return NO_TOPIC_NEXT_STEP

    next_depth = NEXT_DEPTH.get(material.depth)
    seen = set(profile.history)

    best = None
    if next_depth is not None:
        for candidate in catalog:
            if candidate.topic != material.topic or candidate.depth != next_depth:
                continue
            if candidate.material_id in seen or candidate.material_id == material.material_id:
                continue
            if best is None:
                best = candidate
                continue
            # Берём самый популярный; материалы без popularity не вытесняют найденный.
            if candidate.popularity is not None and (
                best.popularity is None or candidate.popularity > best.popularity
            ):
                best = candidate

    if best is None:
        return f"Дальше: другие материалы по теме «{material.topic}»"
    if best.format:
        return f"Дальше: {best.title} ({best.format})"
    return f"Дальше: {best.title}"
