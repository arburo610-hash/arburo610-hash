"""Pinned isolated contours. No working-table write route is provided here.

Migration activation is intentionally not wired into the bot in this commit.
IDs are identifiers, not credentials. The caller must validate configuration
before opening any write target.
"""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class Contour:
    name: str
    pult_id: str
    projects: Mapping[str, str]


PILOT = Contour(
    "pilot",
    "1a5ZQWEG6EB576NO8XYxXZ2zMTvYY8p4XYSbctQayF6M",
    MappingProxyType({
        "ЖК ОСТРОВ": "1aHDxoWqo5jVpSIlPb1KsEwjGfnvH-x2ceUI_e6ftflU",
        "ЖК МОД": "1xPpsq2TLWRPqFMtRza2XraVvUKMZOuZw6VY1u2_YvIw",
    }),
)
MIGRATION = Contour(
    "migration",
    "1zLAzfWdhByrAIwUoEPS61YPMiHp29Yoevgl2gMzX878",
    MappingProxyType({
        "ЖК ОСТРОВ": "1sfJ7SnCvjNhWXdx3wr4o8WwWE7NqcVL8OghS4bCYSkY",
        "ЖК МОД": "1T6ybWn_XTgheZ5yCtsuwOPuGwke59M9yCq-_xuPfMV4",
    }),
)
# Promotion retains the verified destinations, but not the confirmation scope.
WORK = Contour("work", MIGRATION.pult_id, MappingProxyType({
    "ЖК ОСТРОВ": MIGRATION.projects["ЖК ОСТРОВ"],
}))
CONTOURS = MappingProxyType({c.name: c for c in (PILOT, MIGRATION, WORK)})


def validate_contour(name, pult_id, redirects, write_ids):
    """Reject mixed, unknown, partial or overbroad configuration."""
    if name not in CONTOURS:
        raise PermissionError("Неизвестный изолированный контур")
    c = CONTOURS[name]
    if pult_id != c.pult_id or not isinstance(redirects, dict):
        raise PermissionError("Пульт или карта проектов не соответствует контуру")
    if redirects != dict(c.projects) or set(write_ids) != set(c.projects.values()):
        raise PermissionError("Разрешённые проекты не соответствуют контуру")
    return c


def require_project(contour, project_name, linked_id, target_id):
    """Check exact project identity and both link and intended target."""
    if CONTOURS.get(contour.name) is not contour:
        raise PermissionError("Контур не зарегистрирован")
    expected = contour.projects.get(project_name)
    if not expected or linked_id != expected or target_id != expected:
        raise PermissionError("Запись вне закреплённого проекта запрещена")
    return expected
