"""Простые рекомендации по теме и популярности."""

from app.ranking import query_topic
from app.schemas import Material, Profile, Recommendation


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
        next_step="",
    )


def popularity_baseline(profile, catalog, k=5) -> list[Recommendation]:
    """Вернуть до k самых популярных непросмотренных материалов."""
    if k <= 0:
        return []
    history = set(profile.history)
    unseen = [material for material in catalog if material.material_id not in history]
    ranked = sorted(unseen, key=_popularity, reverse=True)
    return [
        _recommendation(material, "Популярно у предпринимателей")
        for material in ranked[:k]
    ]


def topic_baseline(profile, catalog, k=5) -> list[Recommendation]:
    """Популярное в теме query_topic с добором из всего каталога."""
    if k <= 0:
        return []
    topic = query_topic(profile, catalog)
    history = set(profile.history)
    unseen = sorted(
        (material for material in catalog if material.material_id not in history),
        key=_popularity,
        reverse=True,
    )
    matches = []
    others = []
    for material in unseen:
        if topic is not None and material.topic == topic:
            matches.append(_recommendation(material, f"Популярно в теме «{topic}»"))
        else:
            others.append(
                _recommendation(material, "Популярно у предпринимателей")
            )
    return (matches + others)[:k]
