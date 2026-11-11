"""Ранжирование материалов для профиля."""

from app.schemas import Material, Profile, Recommendation


def recommend(profile: Profile, catalog: list[Material], k: int = 5) -> list[Recommendation]:
    """Вернуть до k рекомендаций для профиля.

    Пока ЗАГЛУШКА: берём первые k материалов, которые пользователь ещё не видел.
    """
    seen = set(profile.history)

    recommendations = []
    for material in catalog:
        if material.material_id in seen:
            continue

        recommendation = Recommendation(
            material_id=material.material_id,
            title=material.title,
            format=material.format,
            is_paid=material.is_paid,
            url=material.url,
            score=0.0,
            explanation="заглушка",
            next_step="заглушка",
        )
        recommendations.append(recommendation)

        if len(recommendations) == k:
            break

    return recommendations
