"""Простые рекомендации по теме и популярности."""

import re

from app.schemas import Material, Profile, Recommendation


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def _popularity(material: Material) -> float:
    return material.popularity if material.popularity is not None else 0.0


def _recommendation(material: Material, explanation: str) -> Recommendation:
    return Recommendation(
        material_id=material.material_id,
        title=material.title,
        format=material.format,
        is_paid=material.is_paid,
        url=material.url,
        score=_popularity(material),
        explanation=explanation,
        next_step="Откройте материал и изучите его.",
    )


def popularity_baseline(profile, catalog, k=5) -> list[Recommendation]:
    """Вернуть до k самых популярных непросмотренных материалов."""
    if k <= 0:
        return []
    history = set(profile.history)
    unseen = [material for material in catalog if material.material_id not in history]
    ranked = sorted(unseen, key=_popularity, reverse=True)
    return [
        _recommendation(material, "Популярный материал, который вы ещё не смотрели.")
        for material in ranked[:k]
    ]


def topic_baseline(profile, catalog, k=5) -> list[Recommendation]:
    """Сначала предложить совпадения по словам темы, затем добрать популярными."""
    if k <= 0:
        return []
    task_words = _words(profile.task_text or "")
    history = set(profile.history)
    unseen = sorted(
        (material for material in catalog if material.material_id not in history),
        key=_popularity,
        reverse=True,
    )
    matches = []
    others = []
    for material in unseen:
        if task_words & _words(material.topic or ""):
            matches.append(_recommendation(material, f"Совпадение с темой: {material.topic}."))
        else:
            others.append(
                _recommendation(material, "Популярный материал, который вы ещё не смотрели.")
            )
    return (matches + others)[:k]
