"""Модели данных (контракт). Не менять без согласования с командой."""

from typing import Literal, Optional

from pydantic import BaseModel

# Глубина погружения: быстро разобраться / готовый инструмент / системное обучение.
Depth = Literal["quick", "tool", "systematic"]

# Тип события пользователя с материалом.
EventType = Literal["view", "click", "done"]


class Material(BaseModel):
    """Один материал из каталога (статья, видео, курс и т.п.)."""

    material_id: str
    title: str
    description: str
    topic: str
    format: str
    is_paid: bool
    url: str

    duration_min: Optional[int] = None
    stage: Optional[str] = None
    level: Optional[str] = None
    depth: Optional[Depth] = None
    popularity: Optional[float] = None


class Profile(BaseModel):
    """Профиль пользователя, для которого строим рекомендации."""

    user_id: str

    stage: Optional[str] = None
    sphere: Optional[str] = None
    experience: Optional[str] = None
    task_text: Optional[str] = None
    depth_by_topic: dict[str, Depth] = {}
    history: list[str] = []


class Event(BaseModel):
    """Действие пользователя с материалом."""

    user_id: str
    material_id: str
    type: EventType


class Recommendation(BaseModel):
    """Один пункт выдачи рекомендаций."""

    material_id: str
    title: str
    format: str
    is_paid: bool
    url: str
    score: float
    explanation: str
    next_step: str
