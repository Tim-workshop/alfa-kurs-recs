"""Проверка разметки каталога на любом CSV.

Запуск:
    python -m app.check_tags путь_к_catalog.csv

Печатает только сводку (количества и доли), без строк, названий
и описаний материалов.
"""

import json
import sys
from collections import Counter
from pathlib import Path

from app.catalog import load_catalog, tag_catalog

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "ranking.json"

DEPTH_VALUES = ["quick", "tool", "systematic"]
STAGE_VALUES = ["idea", "launch", "growth", "scale"]


def load_config(path=CONFIG_PATH) -> dict:
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def _print_field_summary(name: str, values: list, known_values: list[str]) -> None:
    """Напечатать, сколько материалов получили каждое значение поля и сколько None."""
    counts = Counter(values)
    total = len(values)

    print(f"{name}:")
    for value in known_values:
        print(f"  {value}: {counts.get(value, 0)}")
    # Значения вне известного списка (если вдруг есть в исходном CSV).
    for value in sorted(v for v in counts if v is not None and v not in known_values):
        print(f"  {value}: {counts[value]}")
    none_count = counts.get(None, 0)
    print(f"  None: {none_count}")
    share = 100 * none_count / total if total else 0.0
    print(f"  доля None: {share:.1f}%")


def _print_topic_summary(catalog: list) -> None:
    """Число разных тем и доля материалов без темы — всего и по каждому формату.

    Печатаем только цифры, без названий тем и материалов.
    """
    topics = {m.topic for m in catalog if m.topic}
    print(f"topic: разных тем: {len(topics)}")

    by_format: dict[str, list] = {}
    for material in catalog:
        by_format.setdefault(material.format, []).append(material)

    print("topic по форматам:")
    for fmt in sorted(by_format):
        materials = by_format[fmt]
        format_topics = {m.topic for m in materials if m.topic}
        without_topic = sum(1 for m in materials if not m.topic)
        share = 100 * without_topic / len(materials)
        name = fmt if fmt else "(без формата)"
        print(
            f"  {name}: материалов {len(materials)}, разных тем {len(format_topics)}, "
            f"без темы {share:.1f}%"
        )


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("Использование: python -m app.check_tags путь_к_catalog.csv")
        return 1

    catalog = load_catalog(argv[0])
    tagged = tag_catalog(catalog, load_config())

    print(f"Всего материалов: {len(tagged)}")
    _print_field_summary("depth", [m.depth for m in tagged], DEPTH_VALUES)
    _print_field_summary("stage", [m.stage for m in tagged], STAGE_VALUES)
    _print_topic_summary(tagged)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
