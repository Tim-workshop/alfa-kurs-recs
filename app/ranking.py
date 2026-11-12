"""Ранжирование материалов для профиля (скоринг v1).

score материала — взвешенное среднее компонент (каждая от 0 до 1):
task_relevance, stage_match, depth_match, popularity. Компонента, для которой
не хватает данных, выключается, и её вес делится между остальными.
Пятёрку набираем по очереди со штрафом за повтор темы.

Дополнительные правила:
- глубина из текста задачи, если пользователь не выбрал её явно;
- платный материал попадает в кандидаты, только если пользователь уже
  посмотрел бесплатные материалы этой темы или хочет системного обучения;
- если на задачу нет похожих материалов (сходство ниже min_raw_relevance),
  показываем популярное по близкой теме; если сходство ниже даже
  min_topic_relevance — популярное по всему каталогу. Для выбора режима
  сходство считаем по тексту задачи без служебных слов (match_stopwords),
  а ранжирование — по полному тексту.
"""

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.catalog import _count_keywords, tag_catalog
from app.explain import (
    explain,
    is_cold_start,
    next_step,
    no_match_explanation,
    no_match_popular_explanation,
)
from app.schemas import Material, Profile, Recommendation

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "ranking.json"

DEPTH_ORDER = ["quick", "tool", "systematic"]

COMPONENTS = ["task_relevance", "stage_match", "depth_match", "popularity"]

# Режимы выдачи в зависимости от максимального сырого сходства с задачей.
MODE_NORMAL = "обычный"
MODE_CLOSE_TOPIC = "близкая тема"
MODE_POPULAR = "популярное"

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


def _raw_similarities(
    profile: Profile, catalog: list[Material], candidates: list[Material]
) -> dict[str, float]:
    """Сырое косинусное сходство task_text с каждым кандидатом (не меньше 0)."""
    vectorizer, matrix, row_by_id = _get_text_index(catalog)
    task_vector = vectorizer.transform([profile.task_text])
    similarities = cosine_similarity(task_vector, matrix)[0]

    raw = {}
    for material in candidates:
        raw[material.material_id] = max(float(similarities[row_by_id[material.material_id]]), 0.0)
    return raw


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

    raw = _raw_similarities(profile, catalog, candidates)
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


def depth_from_text(task_text: Optional[str], config: dict) -> Optional[str]:
    """Глубина по словам в тексте задачи: уровень с наибольшим числом совпадений.

    При равенстве побеждает уровень, который раньше в DEPTH_ORDER
    (quick, tool, systematic). Нет совпадений — None.
    """
    if not task_text:
        return None
    text = task_text.lower()
    query_keywords = config.get("query_keywords", {})

    best_depth = None
    best_count = 0
    for depth in DEPTH_ORDER:
        count = _count_keywords(text, query_keywords.get(depth, []))
        # Строго больше: при равенстве остаётся уровень, который раньше по порядку.
        if count > best_count:
            best_depth = depth
            best_count = count
    return best_depth


def _profile_depth(
    profile: Profile, material: Material, cold_start: bool, text_depth: Optional[str] = None
) -> Optional[str]:
    """Глубина профиля для темы материала.

    Явный выбор (depth_by_topic) важнее глубины из текста задачи:
    text_depth используем, только когда depth_by_topic пуст.
    """
    if cold_start:
        return "quick"
    if not profile.depth_by_topic:
        return text_depth
    depth = profile.depth_by_topic.get(material.topic)
    if depth is None:
        depth = profile.depth_by_topic.get("default")
    return depth


def _paid_allowed(
    material: Material,
    profile: Profile,
    catalog_by_id: dict[str, Material],
    profile_depth: Optional[str],
    min_free_viewed: int,
) -> bool:
    """Можно ли показать платный материал.

    Да, если глубина профиля для темы — systematic, или если пользователь
    посмотрел в этой теме не меньше min_free_viewed бесплатных материалов.
    Платный материал без темы — только при systematic.
    """
    if profile_depth == "systematic":
        return True
    if not material.topic:
        return False

    free_viewed = 0
    for material_id in set(profile.history):
        viewed = catalog_by_id.get(material_id)
        if viewed is not None and viewed.topic == material.topic and not viewed.is_paid:
            free_viewed += 1
    return free_viewed >= min_free_viewed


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
    text_depth: Optional[str] = None,
) -> dict[str, Optional[float]]:
    """Значения компонент от 0 до 1; None — компонента выключена."""
    values: dict[str, Optional[float]] = {}

    values["task_relevance"] = relevance[material.material_id] if relevance is not None else None

    if profile.stage and material.stage:
        values["stage_match"] = 1.0 if profile.stage == material.stage else 0.0
    else:
        values["stage_match"] = None

    profile_depth = _profile_depth(profile, material, cold_start, text_depth)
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


def _popularity_value(material: Material) -> float:
    return material.popularity if material.popularity is not None else 0.0


def _no_match_recommendations(
    profile: Profile,
    catalog: list[Material],
    candidates: list[Material],
    k: int,
    use_topic: bool,
) -> list[Recommendation]:
    """Выдача, когда на задачу нет похожих материалов.

    use_topic=True (режим «близкая тема»): сначала самые популярные кандидаты
    темы query_topic, затем — если их не хватает или темы нет — самые
    популярные остальные кандидаты.
    use_topic=False (режим «популярное»): самые популярные кандидаты всего
    каталога (просмотренных среди кандидатов нет).
    """
    topic = query_topic(profile, catalog) if use_topic else None
    # sorted устойчив: при равной популярности остаётся порядок каталога.
    by_popularity = sorted(candidates, key=_popularity_value, reverse=True)
    in_topic = [m for m in by_popularity if topic and m.topic == topic]
    others = [m for m in by_popularity if not (topic and m.topic == topic)]
    chosen = (in_topic + others)[:k]

    max_popularity = max((_popularity_value(m) for m in candidates), default=0.0)

    recommendations = []
    for index, material in enumerate(chosen):
        score = _popularity_value(material) / max_popularity if max_popularity > 0 else 0.0
        if index == 0 and use_topic:
            explanation = no_match_explanation(topic)
        elif index == 0:
            explanation = no_match_popular_explanation()
        else:
            explanation = explain({"popularity": score}, material, profile)
        recommendations.append(
            Recommendation(
                material_id=material.material_id,
                title=material.title,
                format=material.format,
                is_paid=material.is_paid,
                url=material.url,
                score=round(score, 3),
                explanation=explanation,
                next_step=next_step(material, catalog, profile),
            )
        )
    return recommendations


def _select_candidates(
    profile: Profile,
    catalog: list[Material],
    cold_start: bool,
    text_depth: Optional[str],
    min_free_viewed: int,
) -> list[Material]:
    """Непросмотренные материалы; платные — только если их можно показать.

    На холодном старте платные не отсекаем: они остаются запасом.
    """
    catalog_by_id = {m.material_id: m for m in catalog}
    seen = set(profile.history)
    unseen = [m for m in catalog if m.material_id not in seen]
    if cold_start:
        return unseen

    candidates = []
    for material in unseen:
        if material.is_paid:
            depth = _profile_depth(profile, material, cold_start, text_depth)
            if not _paid_allowed(material, profile, catalog_by_id, depth, min_free_viewed):
                continue
        candidates.append(material)
    return candidates


def _mode_for_similarity(max_similarity: Optional[float], config: dict) -> str:
    """Режим выдачи по максимальному сырому сходству (None — задачи нет)."""
    no_match = config.get("no_match", {})
    min_raw_relevance = no_match.get("min_raw_relevance", 0.0)
    min_topic_relevance = no_match.get("min_topic_relevance", 0.0)
    if max_similarity is None or max_similarity >= min_raw_relevance:
        return MODE_NORMAL
    if max_similarity >= min_topic_relevance:
        return MODE_CLOSE_TOPIC
    return MODE_POPULAR


# Слово: буквы и цифры, допускаем дефис внутри («что-то», «бизнес-план»).
_WORD_PATTERN = re.compile(r"\w+(?:-\w+)*")


def match_text(task_text: Optional[str], config: dict) -> Optional[str]:
    """Текст задачи без служебных слов (match_stopwords) — для выбора режима.

    Слова сравниваются целиком, без учёта регистра; знаки препинания
    остаются в тексте. Если смысловых слов не осталось — исходный текст.
    """
    if not task_text:
        return task_text
    stopwords = {word.lower() for word in config.get("match_stopwords", [])}

    def drop_stopword(match: re.Match) -> str:
        return "" if match.group().lower() in stopwords else match.group()

    cleaned = _WORD_PATTERN.sub(drop_stopword, task_text)
    if not _WORD_PATTERN.search(cleaned):
        return task_text
    # Убираем лишние пробелы, оставшиеся на месте удалённых слов.
    return " ".join(cleaned.split())


def _max_similarity(
    profile: Profile, catalog: list[Material], candidates: list[Material], config: dict
) -> Optional[float]:
    """Максимальное сырое сходство задачи с кандидатами; None — сравнивать не с чем.

    Сходство считаем по тексту задачи без служебных слов (match_text).
    """
    if not profile.task_text or not candidates:
        return None
    match_profile = profile.model_copy(
        update={"task_text": match_text(profile.task_text, config)}
    )
    return max(_raw_similarities(match_profile, catalog, candidates).values())


def match_mode(profile: Profile, catalog: list[Material]) -> tuple[Optional[float], str]:
    """Максимальное сырое сходство и режим выдачи — так же, как считает recommend.

    Сходство — то, по которому выбирается режим: по тексту без служебных слов.
    """
    config = get_config()
    min_free_viewed = config.get("paid_offer", {}).get("min_free_viewed_in_topic", 0)
    catalog = tag_catalog(catalog, config)
    text_depth = depth_from_text(profile.task_text, config)
    candidates = _select_candidates(
        profile, catalog, is_cold_start(profile), text_depth, min_free_viewed
    )
    max_similarity = _max_similarity(profile, catalog, candidates, config)
    return max_similarity, _mode_for_similarity(max_similarity, config)


def recommend(profile: Profile, catalog: list[Material], k: int = 5) -> list[Recommendation]:
    """Вернуть до k рекомендаций для профиля (ровно k, если в каталоге хватает)."""
    if k <= 0:
        return []

    config = get_config()
    weights = config["weights"]
    penalty = config["penalties"]["same_topic_repeat"]
    min_free_viewed = config.get("paid_offer", {}).get("min_free_viewed_in_topic", 0)

    catalog = tag_catalog(catalog, config)
    cold_start = is_cold_start(profile)
    text_depth = depth_from_text(profile.task_text, config)
    candidates = _select_candidates(profile, catalog, cold_start, text_depth, min_free_viewed)

    mode = _mode_for_similarity(_max_similarity(profile, catalog, candidates, config), config)
    if mode == MODE_CLOSE_TOPIC:
        return _no_match_recommendations(profile, catalog, candidates, k, use_topic=True)
    if mode == MODE_POPULAR:
        return _no_match_recommendations(profile, catalog, candidates, k, use_topic=False)

    relevance = task_relevance(profile, catalog, candidates)

    popularities = [m.popularity for m in catalog if m.popularity is not None]
    max_popularity = max(popularities) if popularities else 0.0

    scored = []
    for material in candidates:
        values = _component_values(
            material, profile, relevance, max_popularity, cold_start, text_depth
        )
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
