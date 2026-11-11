"""Проверка запросов на любом CSV: какой режим выдачи сработает.

Запуск:
    python -m app.check_query путь_к_catalog.csv "запрос 1" "запрос 2" ...

Для каждого запроса печатает только сам запрос, максимальное сырое сходство
(3 знака) и режим: обычный / близкая тема / популярное. Названий материалов
не печатает.
"""

import sys

from app.catalog import load_catalog
from app.ranking import match_mode
from app.schemas import Profile


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print('Использование: python -m app.check_query путь_к_catalog.csv "запрос 1" ...')
        return 1

    catalog = load_catalog(argv[0])
    for query in argv[1:]:
        # Профиль только с текстом задачи: без истории, стадии и глубины.
        profile = Profile(user_id="check_query", task_text=query)
        max_similarity, mode = match_mode(profile, catalog)
        similarity_text = "—" if max_similarity is None else f"{max_similarity:.3f}"
        print(f"{query}\t{similarity_text}\t{mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
