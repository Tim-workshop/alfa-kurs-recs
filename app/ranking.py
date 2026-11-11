"""Ранжирование материалов для профиля (скоринг v1).

score материала — взвешенное среднее компонент (каждая от 0 до 1):
task_relevance, stage_match, depth_match, popularity. Компонента, для которой
не хватает данных, выключается, и её вес делится между остальными.
Пятёрку набираем по очереди со штрафом за повтор темы.
"""

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.catalog import tag_catalog
from app.explain import explain, is_cold_start, next_step
from app.schemas import Material, Profile, Recommendation

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "ranking.json"

DEPTH_ORDER = ["quick", "tool", "systematic"]

COMPONENTS = ["task_relevance", "stage_match", "depth_match", "popularity"]

# Обученные векторизаторы: ключ — набор material_id каталога.
_VECTORIZER_CACHE: dict = {}


@lru_cache(maxsize=None)
def _load_config_file(path: str) -> dict:
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def get_config() -> dict:
    """Конфиг ранжирования: путь из RANKING_CONFIG, иначе config/ranking.json."""
    path = os.environ.get("RANKING_CONFIG") or str(DEFAULT_CONFIG_PATH)
    return _load_config_file(path)


def _material_text(material: Material) -> str:
    """Текст для TF-IDF: название и описание; без описания — только название."""
    if material.description:
        return f"{material.title} {material.description}"
    return material.title


def _get_text_index(catalog: list[Material]):
    """Векторизатор и векторы материалов; обучаем один раз на набор каталога."""
    key = frozenset(material.material_id for material in catalog)
    if key not in _VECTORIZER_CACHE:
        # Сортируем по id, чтобы результат не зависел от порядка каталога.
        materials = sorted(catalog, key=lambda m: m.material_id)
        texts = [_material_text(material) for material in materials]
        vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
        matrix = vectorizer.fit_transform(texts)
        row_by_id = {material.material_id: row for row, material in enumerate(materials)}
        _VECTORIZER_CACHE[key] = (vectorizer, matrix, row_by_id)
    return _VECTORIZER_CACHE[key]


def task_relevance(
    profile: Profile, catalog: list[Material], candidates: list[Material]
) -> Optional[dict[str, float]]:
    """task_relevance кандидатов: {material_id: 0..1} или None, если выключена.

    Косинусное сходство task_text с материалом делим на максимальное сходство
    среди кандидатов: самый похожий кандидат получает 1. Если задачи нет
    или максимум равен 0, компонента выключается для всех.
    """
    if not profile.task_text or not candidates:
        return None

    vectorizer, matrix, row_by_id = _get_text_index(catalog)
    task_vector = vectorizer.transform([profile.task_text])
    similarities = cosine_similarity(task_vector, matrix)[0]

    raw = {}
    for material in candidates:
        raw[material.material_id] = max(float(similarities[row_by_id[material.material_id]]), 0.0)

    max_similarity = max(raw.values())
    if max_similarity <= 0:
        return None

    result = {}
    for material_id, similarity in raw.items():
        result[material_id] = similarity / max_similarity
    return result


def query_topic(profile: Profile, catalog: list[Material]) -> Optional[str]:
    """Тема материала, самого похожего на task_text (среди материалов с темой).

    Используется тот же TF-IDF, что и в recommend. Если задачи нет,
    материалов с темой нет или сходство нулевое — None.
    """
    if not profile.task_text:
        return None
    with_topic = [material for material in catalog if material.topic]
    if not with_topic:
        return None

    vectorizer, matrix, row_by_id = _get_text_index(catalog)
    task_vector = vectorizer.transform([profile.task_text])
    similarities = cosine_similarity(task_vector, matrix)[0]

    best_topic = None
    best_similarity = 0.0
    for material in with_topic:
        similarity = float(similarities[row_by_id[material.material_id]])
        # Строго больше: при равенстве остаётся тот, что раньше в каталоге.
        if similarity > best_similarity:
            best_topic = material.topic
            best_similarity = similarity
    return best_topic


def _profile_depth(profile: Profile, material: Material, cold_start: bool) -> Optional[str]:
    if cold_start:
        return "quick"
    depth = profile.depth_by_topic.get(material.topic)
    if depth is None:
        depth = profile.depth_by_topic.get("default")
    return depth


def _depth_match(profile_depth: Optional[str], material_depth: Optional[str]) -> Optional[float]:
    """1 — совпадение, 0.5 — соседние уровни, 0 — quick и systematic."""
    if profile_depth not in DEPTH_ORDER or material_depth not in DEPTH_ORDER:
        return None
    distance = abs(DEPTH_ORDER.index(profile_depth) - DEPTH_ORDER.index(material_depth))
    if distance == 0:
        return 1.0
    if distance == 1:
        return 0.5
    return 0.0


def _component_values(
    material: Material,
    profile: Profile,
    relevance: Optional[dict[str, float]],
    max_popularity: float,
    cold_start: bool,
) -> dict[str, Optional[float]]:
    """Значения компонент от 0 до 1; None — компонента выключена."""
    values: dict[str, Optional[float]] = {}

    values["task_relevance"] = relevance[material.material_id] if relevance is not None else None

    if profile.stage and material.stage:
        values["stage_match"] = 1.0 if profile.stage == material.stage else 0.0
    else:
        values["stage_match"] = None

    profile_depth = _profile_depth(profile, material, cold_start)
    values["depth_match"] = _depth_match(profile_depth, material.depth)

    if material.popularity is None:
        values["popularity"] = None
    elif max_popularity > 0:
        values["popularity"] = material.popularity / max_popularity
    else:
        values["popularity"] = 0.0

    return values


def _score(values: dict[str, Optional[float]], weights: dict[str, float]):
    """Взвешенное среднее по включённым компонентам и вклад каждой из них.

    Вклад = вес × значение / сумма весов включённых, так что сумма вкладов = score.
    """
    enabled_weight = 0.0
    for name in COMPONENTS:
        if values[name] is not None:
            enabled_weight += weights.get(name, 0.0)

    contributions: dict[str, Optional[float]] = {}
    if enabled_weight <= 0:
        for name in COMPONENTS:
            contributions[name] = None
        return 0.0, contributions

    score = 0.0
    for name in COMPONENTS:
        if values[name] is None:
            contributions[name] = None
            continue
        contribution = weights.get(name, 0.0) * values[name] / enabled_weight
        contributions[name] = contribution
        score += contribution
    return score, contributions


def _select_with_topic_penalty(scored: list, k: int, penalty: float) -> list:
    """Набрать k материалов по очереди: score − penalty × (уже выбрано этой темы).

    Материалы без темы штраф не получают и в счётчик тем не попадают.
    """
    remaining = list(scored)
    chosen = []
    topic_counts: dict[str, int] = {}
    while remaining and len(chosen) < k:
        best_index = 0
        best_value = None
        for index, item in enumerate(remaining):
            material = item[0]
            repeats = topic_counts.get(material.topic, 0) if material.topic else 0
            value = item[1] - penalty * repeats
            # Строго больше: при равенстве остаётся тот, что раньше в каталоге.
            if best_value is None or value > best_value:
                best_index = index
                best_value = value
        item = remaining.pop(best_index)
        chosen.append(item)
        topic = item[0].topic
        if topic:
            topic_counts[topic] = topic_counts.get(topic, 0) + 1
    return chosen


def recommend(profile: Profile, catalog: list[Material], k: int = 5) -> list[Recommendation]:
    """Вернуть до k рекомендаций для профиля (ровно k, если в каталоге хватает)."""
    if k <= 0:
        return []

    config = get_config()
    weights = config["weights"]
    penalty = config["penalties"]["same_topic_repeat"]

    catalog = tag_catalog(catalog, config)
    cold_start = is_cold_start(profile)

    seen = set(profile.history)
    candidates = [m for m in catalog if m.material_id not in seen]

    relevance = task_relevance(profile, catalog, candidates)

    popularities = [m.popularity for m in catalog if m.popularity is not None]
    max_popularity = max(popularities) if popularities else 0.0

    scored = []
    for material in candidates:
        values = _component_values(material, profile, relevance, max_popularity, cold_start)
        score, contributions = _score(values, weights)
        scored.append((material, score, contributions))

    if cold_start:
        free = [item for item in scored if not item[0].is_paid]
        paid = [item for item in scored if item[0].is_paid]
        chosen = _select_with_topic_penalty(free, k, penalty)
        if len(chosen) < k:
            chosen += _select_with_topic_penalty(paid, k - len(chosen), penalty)
    else:
        chosen = _select_with_topic_penalty(scored, k, penalty)

    recommendations = []
    for material, score, contributions in chosen:
        recommendations.append(
            Recommendation(
                material_id=material.material_id,
                title=material.title,
                format=material.format,
                is_paid=material.is_paid,
                url=material.url,
                score=round(score, 3),
                explanation=explain(contributions, material, profile),
                next_step=next_step(material, catalog, profile),
            )
        )
    return recommendations
