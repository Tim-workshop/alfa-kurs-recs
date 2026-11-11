"""Чтение каталога материалов и профилей из CSV."""

import pandas as pd

from app.schemas import Material, Profile


def _row_to_dict(row: pd.Series) -> dict:
    """Превратить строку DataFrame в словарь, заменив пустые ячейки на None."""
    result = {}
    for column, value in row.items():
        if pd.isna(value):
            result[column] = None
        else:
            result[column] = value
    return result


def load_catalog(path) -> list[Material]:
    """Прочитать каталог материалов из CSV."""
    df = pd.read_csv(path, dtype={"material_id": str})

    materials = []
    for _, row in df.iterrows():
        data = _row_to_dict(row)
        materials.append(Material(**data))
    return materials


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
