"""Чтение каталога материалов и профилей из CSV."""

import re

import pandas as pd

from app.schemas import Material, Profile

# Порядок стадий: при равном числе совпадений побеждает более ранняя.
STAGE_ORDER = ["idea", "launch", "growth", "scale"]


def _row_to_dict(row: pd.Series) -> dict:
    """Превратить строку DataFrame в словарь, заменив пустые ячейки на None.

    Пустой считаем ячейку с NaN и строку из одних пробелов.
    """
    result = {}
    for column, value in row.items():
        if pd.isna(value):
            result[column] = None
        elif isinstance(value, str) and not value.strip():
            result[column] = None
        else:
            result[column] = value
    return result


TRUE_VALUES = {"true", "1"}
FALSE_VALUES = {"false", "0"}


def _parse_is_paid(value) -> bool:
    """is_paid из CSV: true/false или 1/0 (регистр не важен)."""
    text = str(value).strip().lower()
    if text in TRUE_VALUES:
        return True
    if text in FALSE_VALUES:
        return False
    raise ValueError(f"is_paid должно быть true/false или 1/0, получено: {value!r}")


def load_catalog(path) -> list[Material]:
    """Прочитать каталог материалов из CSV.

    Пустые ячейки (NaN, пустая строка) становятся None.
    """
    # is_paid читаем строкой, чтобы одинаково разбирать True/False и 1/0.
    df = pd.read_csv(path, dtype={"material_id": str, "is_paid": str})

    materials = []
    for _, row in df.iterrows():
        data = _row_to_dict(row)
        # format в схеме обязательная строка; пустую ячейку храним как "".
        if data.get("format") is None:
            data["format"] = ""
        data["is_paid"] = _parse_is_paid(data.get("is_paid"))
        materials.append(Material(**data))
    return materials


def _depth_by_duration(duration_min, config: dict):
    """Глубина по длительности: до quick_max_min — quick, до tool_max_min — tool."""
    if duration_min is None:
        return None
    limits = config["duration_to_level"]
    if duration_min <= limits["quick_max_min"]:
        return "quick"
    if duration_min <= limits["tool_max_min"]:
        return "tool"
    return "systematic"


def _guess_depth(material: Material, config: dict):
    """Глубина по формату, а если формат неизвестен — по длительности."""
    format_to_level = config["format_to_level"]
    if material.format in format_to_level:
        return format_to_level[material.format]
    return _depth_by_duration(material.duration_min, config)


def _count_keywords(text: str, keywords: list[str]) -> int:
    """Сколько ключевых слов встречается в тексте.

    Ключевое слово — это начало слова (основа), поэтому ищем его только
    с начала слова: "ип" найдётся в "ИП", но не в "типовой".
    """
    count = 0
    for keyword in keywords:
        pattern = r"(?<!\w)" + re.escape(keyword.lower())
        if re.search(pattern, text):
            count += 1
    return count


def _guess_stage(material: Material, config: dict):
    """Стадия с наибольшим числом ключевых слов в названии и описании."""
    text = f"{material.title} {material.description or ''}".lower()
    stage_keywords = config["stage_keywords"]

    best_stage = None
    best_count = 0
    for stage in STAGE_ORDER:
        count = _count_keywords(text, stage_keywords.get(stage, []))
        # Строго больше: при равенстве остаётся стадия, которая раньше по порядку.
        if count > best_count:
            best_stage = stage
            best_count = count
    return best_stage


def _stage_by_topic(material: Material, config: dict):
    """Стадия по теме из topic_to_stage. "any" или тема не из словаря — None."""
    if material.topic is None:
        return None
    stage = config.get("topic_to_stage", {}).get(material.topic)
    if stage in STAGE_ORDER:
        return stage
    return None


def tag_catalog(catalog: list[Material], config: dict) -> list[Material]:
    """Заполнить пустые depth и stage по правилам из config.

    Стадия ищется по ключевым словам; если их нет — берётся по теме
    из topic_to_stage (запасное правило). Уже заполненные поля не трогаем. Исходный список не меняется —
    возвращаем новый список с копиями материалов.
    """
    tagged = []
    for material in catalog:
        updates = {}
        if material.depth is None:
            updates["depth"] = _guess_depth(material, config)
        if material.stage is None:
            stage = _guess_stage(material, config)
            if stage is None:
                stage = _stage_by_topic(material, config)
            updates["stage"] = stage
        tagged.append(material.model_copy(update=updates))
    return tagged


def _split_history(value) -> list[str]:
    """'m01;m02; m03' -> ['m01', 'm02', 'm03']. Пустое значение -> []."""
    if value is None:
        return []
    parts = str(value).split(";")
    return [part.strip() for part in parts if part.strip()]


def load_profiles(path) -> list[Profile]:
    """Прочитать профили из profiles.csv.

    - profile_id кладём в user_id;
    - history разбиваем по ";";
    - depth (если заполнен) кладём в depth_by_topic с ключом "default";
    - колонку split пропускаем.
    """
    df = pd.read_csv(path, dtype=str)

    profiles = []
    for _, row in df.iterrows():
        data = _row_to_dict(row)

        depth_by_topic = {}
        if data.get("depth"):
            depth_by_topic["default"] = data["depth"].strip()

        profile = Profile(
            user_id=data["profile_id"],
            stage=data.get("stage"),
            sphere=data.get("sphere"),
            experience=data.get("experience"),
            task_text=data.get("task_text"),
            depth_by_topic=depth_by_topic,
            history=_split_history(data.get("history")),
        )
        profiles.append(profile)
    return profiles
